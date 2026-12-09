"""Storage of optimisation runs, recommendations and scenarios, and the approval step (FR-F-7).

Only a run whose status is OPTIMAL or FEASIBLE and whose plan passed the independent check produces
recommendations (FR-F-4, FR-F-6). Recommendations start as 'proposed'. Approving or rejecting needs a
user whose role is allowed for that kind of recommendation; each decision is written to app.audit_logs.
Nothing is sent to an external system: in NEXUS an approved recommendation is a decision on record.
"""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
from sqlalchemy import Engine, text


class ApprovalError(PermissionError):
    pass


def _js(v) -> str:
    def conv(o):
        if isinstance(o, (np.integer,)):
            return int(o)
        if isinstance(o, (np.floating,)):
            return None if np.isnan(o) else float(o)
        if isinstance(o, (np.bool_,)):
            return bool(o)
        if isinstance(o, (pd.Timestamp,)):
            return o.isoformat()
        return str(o)
    return json.dumps(v, default=conv)


def store_run(engine: Engine, *, model: str, scenario: str, purpose: str, as_of, window: tuple | None, result,
              check: dict | None, baseline: dict | None, optimized: dict | None, parameters: dict, version: str) -> int:
    with engine.begin() as conn:
        return conn.execute(text("""
            INSERT INTO analytics.optimization_runs (model, scenario, purpose, as_of_date, window_start, window_end,
                solver, status, objective, mip_gap, solve_seconds, verified, violations, baseline, optimized, diagnosis,
                parameters, method_version)
            VALUES (:m, :s, :p, :a, :ws, :we, :sv, :st, :o, :g, :t, :v, CAST(:vi AS jsonb), CAST(:b AS jsonb),
                    CAST(:op AS jsonb), CAST(:d AS jsonb), CAST(:pa AS jsonb), :ver) RETURNING run_id"""),
            {"m": model, "s": scenario, "p": purpose, "a": as_of, "ws": window[0] if window else None,
             "we": window[1] if window else None, "sv": result.solver, "st": result.status,
             "o": None if result.objective is None else round(float(result.objective), 4),
             "g": None if result.gap is None else round(float(result.gap), 6),
             "t": None if result.wall_s is None else round(float(result.wall_s), 3),
             "v": bool(check and check["ok"]), "vi": _js(check["violations"] if check else []),
             "b": _js(baseline), "op": _js(optimized), "d": _js(result.diagnosis), "pa": _js(parameters),
             "ver": version}).scalar_one()


def store_recommendations(engine: Engine, run_id: int, rec_type: str, plan: pd.DataFrame, result, check: dict) -> int:
    """Write proposals for a verified, solved run; earlier open proposals of the same type are superseded."""
    if not (result.ok and check and check["ok"]):
        return 0
    rows = []
    for r in plan.to_dict("records"):
        rows.append({"r": run_id, "t": rec_type, "p": int(r["product_id"]),
                     "s": int(r["supplier_id"]) if r.get("supplier_id") is not None else None,
                     "f": int(r["from_wh"]) if r.get("from_wh") is not None else None,
                     "w": int(r.get("warehouse_id", r.get("to_wh"))) if r.get("warehouse_id", r.get("to_wh")) is not None else None,
                     "rt": int(r["route_id"]) if r.get("route_id") is not None else None, "u": int(r["units"]),
                     "c": None if r.get("est_cost") is None else round(float(r["est_cost"]), 2),
                     "d": _js({k: v for k, v in r.items() if k in ("month", "supplier_code", "lead_days", "transit_days")})})
    with engine.begin() as conn:
        conn.execute(text("""UPDATE analytics.optimization_recommendations SET status = 'superseded'
                             WHERE rec_type = :t AND status = 'proposed'"""), {"t": rec_type})
        if rows:
            conn.execute(text("""INSERT INTO analytics.optimization_recommendations (run_id, rec_type, product_id,
                    supplier_id, from_warehouse_id, to_warehouse_id, route_id, units, est_cost, detail)
                    VALUES (:r, :t, :p, :s, :f, :w, :rt, :u, :c, CAST(:d AS jsonb))"""), rows)
    return len(rows)


def store_scenario(engine: Engine, name: str, parameters: dict, results: dict) -> int:
    with engine.begin() as conn:
        return conn.execute(text("""INSERT INTO app.scenario_simulations (name, scenario_type, parameters, results)
                                    VALUES (:n, 'optimization', CAST(:p AS jsonb), CAST(:r AS jsonb)) RETURNING scenario_id"""),
                            {"n": name, "p": _js(parameters), "r": _js(results)}).scalar_one()


def clear_scenarios(engine: Engine) -> None:
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM app.scenario_simulations WHERE scenario_type = 'optimization'"))


def decide(engine: Engine, rec_ids: list[int], user_id: int, decision: str, roles: dict, note: str | None = None) -> int:
    """Approve or reject proposals. Raises ApprovalError if the user is missing, inactive or not allowed
    for any of the recommendation types; nothing is changed in that case."""
    if decision not in ("approved", "rejected"):
        raise ValueError("decision must be 'approved' or 'rejected'")
    with engine.begin() as conn:
        user = conn.execute(text("SELECT user_id, role, is_active FROM app.users WHERE user_id = :u"),
                            {"u": user_id}).mappings().first()
        if user is None or not user["is_active"]:
            raise ApprovalError(f"user {user_id} does not exist or is inactive")
        recs = conn.execute(text("""SELECT rec_id, rec_type, status FROM analytics.optimization_recommendations
                                    WHERE rec_id = ANY(:ids) FOR UPDATE"""), {"ids": list(rec_ids)}).mappings().all()
        if len(recs) != len(set(rec_ids)):
            raise ApprovalError("some recommendations do not exist")
        for r in recs:
            if user["role"] not in roles[r["rec_type"]]:
                raise ApprovalError(f"role {user['role']} may not decide {r['rec_type']} recommendations")
            if r["status"] != "proposed":
                raise ApprovalError(f"recommendation {r['rec_id']} is {r['status']}, not proposed")
        conn.execute(text("""UPDATE analytics.optimization_recommendations
                             SET status = :d, decided_by = :u, decided_at = now(), decision_note = :n
                             WHERE rec_id = ANY(:ids)"""), {"d": decision, "u": user_id, "n": note, "ids": list(rec_ids)})
        conn.execute(text("""INSERT INTO app.audit_logs (user_id, action, entity_type, entity_id, details)
                             VALUES (:u, :a, 'optimization_recommendation', :e, CAST(:d AS jsonb))"""),
                     [{"u": user_id, "a": f"recommendation_{decision}", "e": str(r["rec_id"]),
                       "d": _js({"rec_type": r["rec_type"], "role": user["role"], "note": note})} for r in recs])
    return len(recs)
