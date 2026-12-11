"""A thin layer over OR-Tools' linear solver wrapper (FR-F-4).

Every constraint is registered with a group and a name, so that when a model is infeasible we can say
which constraints conflict:

1. elastic pass: every constraint gets non-negative slack, and the solver minimises total slack. The
   constraints that need slack, with the amount, show where the model breaks.
2. group deletion filter: drop one constraint group at a time and keep it dropped if the model stays
   infeasible. The groups left are an irreducible conflicting set at group level (removing any one of
   them makes the model feasible).

A solution is only returned when the status is OPTIMAL or FEASIBLE.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ortools.linear_solver import pywraplp

OK_STATUSES = ("OPTIMAL", "FEASIBLE")
STATUS = {pywraplp.Solver.OPTIMAL: "OPTIMAL", pywraplp.Solver.FEASIBLE: "FEASIBLE",
          pywraplp.Solver.INFEASIBLE: "INFEASIBLE", pywraplp.Solver.UNBOUNDED: "UNBOUNDED",
          pywraplp.Solver.ABNORMAL: "ABNORMAL", pywraplp.Solver.NOT_SOLVED: "NOT_SOLVED"}


@dataclass
class Var:
    name: str
    lb: float = 0.0
    ub: float = float("inf")
    integer: bool = False
    cost: float = 0.0


@dataclass
class Con:
    group: str
    name: str
    coefs: dict[str, float]
    lb: float = -float("inf")
    ub: float = float("inf")


@dataclass
class Model:
    """Solver-independent description of a linear (mixed-integer) model, minimised."""
    name: str
    vars: dict[str, Var] = field(default_factory=dict)
    cons: list[Con] = field(default_factory=list)
    constant: float = 0.0

    def var(self, name: str, lb: float = 0.0, ub: float = float("inf"), integer: bool = False, cost: float = 0.0) -> str:
        if name in self.vars:
            raise ValueError(f"duplicate variable {name}")
        self.vars[name] = Var(name, lb, ub, integer, cost)
        return name

    def add(self, group: str, name: str, coefs: dict[str, float], lb: float = -float("inf"), ub: float = float("inf")):
        coefs = {k: v for k, v in coefs.items() if v != 0}
        self.cons.append(Con(group, name, coefs, lb, ub))

    @property
    def is_mip(self) -> bool:
        return any(v.integer for v in self.vars.values())

    def groups(self) -> list[str]:
        return sorted({c.group for c in self.cons})


@dataclass
class Result:
    status: str
    objective: float | None = None
    values: dict[str, float] = field(default_factory=dict)
    gap: float | None = None
    wall_s: float | None = None
    solver: str = ""
    diagnosis: dict | None = None

    @property
    def ok(self) -> bool:
        return self.status in OK_STATUSES


def _solve(m: Model, cfg: dict, drop_groups=(), elastic: bool = False) -> Result:
    kind = cfg["milp"] if m.is_mip else cfg["lp"]   # the elastic pass keeps integers (MOQ logic needs them)
    s =pywraplp.Solver.CreateSolver(kind)
    if s is None:
        raise RuntimeError(f"solver {kind} is not available in this OR-Tools build")
    limit = cfg.get("diagnosis_time_limit_s", cfg["time_limit_s"]) if elastic else cfg["time_limit_s"]
    s.SetTimeLimit(int(limit * 1000))
    x = {n: (s.IntVar if v.integer else s.NumVar)(v.lb, v.ub, n) for n, v in m.vars.items()}
    obj = s.Objective()
    slack: dict[int, tuple] = {}
    for i, c in enumerate(m.cons):
        if c.group in drop_groups:
            continue
        ct = s.Constraint(c.lb, c.ub, f"{c.group}:{c.name}")
        for k, a in c.coefs.items():
            ct.SetCoefficient(x[k], a)
        if elastic:
            pos = neg = None
            if c.ub < float("inf"):      # slack that lets the row exceed its upper bound
                neg = s.NumVar(0, s.infinity(), f"sl_up_{i}"); ct.SetCoefficient(neg, -1.0); obj.SetCoefficient(neg, 1.0)
            if c.lb > -float("inf"):     # slack that lets the row fall below its lower bound
                pos = s.NumVar(0, s.infinity(), f"sl_lo_{i}"); ct.SetCoefficient(pos, 1.0); obj.SetCoefficient(pos, 1.0)
            slack[i] = (pos, neg)
    if not elastic:
        for n, v in m.vars.items():
            if v.cost:
                obj.SetCoefficient(x[n], v.cost)
        obj.SetOffset(m.constant)
    obj.SetMinimization()
    params = pywraplp.MPSolverParameters()
    if m.is_mip:
        params.SetDoubleParam(pywraplp.MPSolverParameters.RELATIVE_MIP_GAP, cfg["relative_gap"])
    code = s.Solve(params)
    status = STATUS.get(code, f"CODE_{code}")
    res = Result(status=status, solver=kind, wall_s=s.wall_time() / 1000)
    if status in OK_STATUSES:
        res.objective = obj.Value()
        res.values = {n: v.solution_value() for n, v in x.items()}
        if m.is_mip:
            bound = obj.BestBound()
            res.gap = abs(res.objective - bound) / max(1e-9, abs(res.objective)) if res.objective else 0.0
        if elastic:
            res.diagnosis = {"slack": [{"group": m.cons[i].group, "name": m.cons[i].name,
                                        "below_lower_by": round(p.solution_value(), 4) if p is not None else 0.0,
                                        "above_upper_by": round(q.solution_value(), 4) if q is not None else 0.0}
                                       for i, (p, q) in slack.items()
                                       if (p is not None and p.solution_value() > 1e-6)
                                       or (q is not None and q.solution_value() > 1e-6)]}
    return res


def diagnose(m: Model, cfg: dict) -> dict:
    """Explain an infeasible model: the constraints that need slack and a minimal set of conflicting groups."""
    el = _solve(m, cfg, elastic=True)
    out = {"elastic_status": el.status, "total_slack": round(el.objective, 4) if el.ok and el.objective is not None else None,
           "slack_is_minimal": el.status == "OPTIMAL",
           "constraints_needing_slack": (el.diagnosis or {}).get("slack", [])}
    groups = m.groups()
    dropped: list[str] = []
    for g in groups:                       # deletion filter at group level
        trial = _solve(m, cfg, drop_groups=dropped + [g])
        if not trial.ok:
            dropped.append(g)              # still infeasible without g: g is not needed for the conflict
    out["conflicting_groups"] = [g for g in groups if g not in dropped]
    cg = out["conflicting_groups"]
    if len(cg) == 1:
        out["explanation"] = (f"The {cg[0]} constraints cannot be met even with every other constraint removed: some "
                              "rows have no variable that can satisfy them (for example a requirement with no remaining "
                              "supplier).")
    else:
        out["explanation"] = ("The model is infeasible because these constraint groups cannot all hold together: "
                              + ", ".join(cg) + ". Removing any one of them makes it feasible.")
    return out


def solve(m: Model, cfg: dict) -> Result:
    """Solve; on infeasibility attach a diagnosis and return no values (FR-F-4)."""
    res = _solve(m, cfg)
    if res.status == "INFEASIBLE":
        res.diagnosis = diagnose(m, cfg)
        res.values = {}
    return res
