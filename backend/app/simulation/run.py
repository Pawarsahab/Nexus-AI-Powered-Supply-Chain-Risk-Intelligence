"""Run a scenario end to end, store it, and send a re-optimised plan for human review."""

from __future__ import annotations

import json
import time

from pydantic import ValidationError
from sqlalchemy import Engine, text

from backend.app.simulation import model as M
from backend.app.simulation.spec import ScenarioSpec, apply_limits


class ScenarioError(ValueError):
    pass


def _js(v) -> str:
    return json.dumps(v, default=str, sort_keys=True)


def parse(spec: dict | ScenarioSpec, cfg: dict) -> ScenarioSpec:
    try:
        s = spec if isinstance(spec, ScenarioSpec) else ScenarioSpec.model_validate(spec)
        apply_limits(s, cfg)
        return s
    except (ValidationError, ValueError) as e:
        raise ScenarioError(f"invalid scenario: {e}") from e


def simulate(engine: Engine, spec: dict | ScenarioSpec, user_id: int | None = None, reuse: bool = True,
             persist: bool = True) -> dict:
    """Validate, compute all three views and the impact table, and store the result. An identical
    request (same shocks, same method version) returns the stored result unless reuse=False."""
    cfg = M.load_config()
    s = parse(spec, cfg)
    h = s.params_hash(cfg["method_version"])
    if reuse:
        with engine.connect() as c:
            row = c.execute(text("""SELECT scenario_id, results FROM app.scenario_simulations
                                    WHERE params_hash = :h AND status = 'ok' ORDER BY scenario_id DESC LIMIT 1"""),
                            {"h": h}).first()
        if row is not None:
            return {**row.results, "scenario_id": row.scenario_id, "reused": True}
    t0 = time.perf_counter()
    ctx = M.context(engine)
    try:
        sh = M.apply_shocks(ctx, s)
    except ValueError as e:
        raise ScenarioError(str(e)) from e
    res = {"name": s.name, "shocks": [x.model_dump() for x in s.shocks], "resolved": sh["resolved"],
           "method_version": cfg["method_version"], "windows": ctx["windows"],
           "procurement": M.procurement(ctx, sh), "routing": M.routing(ctx, sh), "inventory": M.inventory(ctx, sh)}
    res["impact"] = M.impact_table(res)
    ok = all(res[k]["reoptimised"].get("verified") for k in ("procurement", "routing"))
    res["status"] = "ok" if ok else "unverified"
    res["data_origin"] = ("synthetic suppliers, prices, capacities, lanes, purchase orders and inventory (Phase 3); "
                          "real customer demand (DataCo); cost rates marked ASSUMPTION in configs")
    res["runtime_s"] = round(time.perf_counter() - t0, 2)
    if persist:
        with engine.begin() as c:
            res["scenario_id"] = c.execute(text("""
                INSERT INTO app.scenario_simulations (name, scenario_type, parameters, results, created_by, params_hash,
                                                      method_version, status, runtime_s)
                VALUES (:n, 'what_if', CAST(:p AS jsonb), CAST(:r AS jsonb), :u, :h, :v, :st, :rt) RETURNING scenario_id"""),
                {"n": s.name, "p": _js({"shocks": res["shocks"], "resolved": sh["resolved"]}), "r": _js(res), "u": user_id,
                 "h": h, "v": cfg["method_version"], "st": res["status"], "rt": res["runtime_s"]}).scalar_one()
    res["reused"] = False
    return res


def run_templates(engine: Engine, reuse: bool = False) -> list[dict]:
    cfg = M.load_config()
    return [simulate(engine, t, reuse=reuse) for t in cfg["templates"]]


def submit_plan(engine: Engine, scenario_id: int, user_id: int, note: str | None = None) -> int:
    """File the re-optimised plan of a stored scenario for review (app.approval_requests). Only roles in
    submit_roles may do it; a scenario that is not verified, or one already pending, is refused."""
    cfg = M.load_config()
    with engine.begin() as c:
        u = c.execute(text("SELECT role, is_active FROM app.users WHERE user_id = :u"), {"u": user_id}).mappings().first()
        if u is None or not u["is_active"] or u["role"] not in cfg["submit_roles"]:
            raise ScenarioError(f"user {user_id} may not submit scenario plans")
        row = c.execute(text("SELECT name, status, results FROM app.scenario_simulations WHERE scenario_id = :s AND scenario_type = 'what_if'"),
                        {"s": scenario_id}).mappings().first()
        if row is None:
            raise ScenarioError(f"scenario {scenario_id} does not exist")
        if row["status"] != "ok":
            raise ScenarioError(f"scenario {scenario_id} is {row['status']}; only verified plans can be submitted")
        dup = c.execute(text("""SELECT request_id FROM app.approval_requests WHERE status = 'pending'
                                AND action_type = 'review_scenario_plan' AND entity_id = :e"""), {"e": str(scenario_id)}).first()
        if dup is not None:
            raise ScenarioError(f"scenario {scenario_id} already has pending request {dup[0]}")
        imp = {r["kpi"]: {"baseline": r["baseline"], "reoptimised": r["reoptimised"]} for r in row["results"]["impact"]}
        rid = c.execute(text("""
            INSERT INTO app.approval_requests (requested_by_role, requested_by, action_type, entity_type, entity_id, summary, evidence)
            VALUES (:r, :u, 'review_scenario_plan', 'scenario', :e, :s, CAST(:ev AS jsonb)) RETURNING request_id"""),
            {"r": u["role"], "u": user_id, "e": str(scenario_id),
             "s": f"Review the re-optimised plan for scenario '{row['name']}'" + (f": {note}" if note else ""),
             "ev": _js({"scenario_id": scenario_id, "impact": imp})}).scalar_one()
        c.execute(text("""INSERT INTO app.audit_logs (user_id, action, entity_type, entity_id, details)
                          VALUES (:u, 'scenario_plan_submitted', 'scenario', :e, CAST(:d AS jsonb))"""),
                  {"u": user_id, "e": str(scenario_id), "d": _js({"request_id": rid, "note": note})})
    return rid
