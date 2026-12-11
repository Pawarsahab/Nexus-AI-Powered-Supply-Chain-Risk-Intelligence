"""Stores monitoring results and decisions. A second run over the same periods replaces the rows (NFR-REL-3)."""

from __future__ import annotations

import json

from sqlalchemy import Engine, text

_RESULT = text("""
    INSERT INTO ml.monitoring_results (model_name, model_version, check_type, period_start, period_end, n, status,
                                       reasons, metrics, policy_version)
    VALUES (:name, :version, :check, :period_start, :period_end, :n, :status, CAST(:reasons AS jsonb),
            CAST(:metrics AS jsonb), :policy)
    ON CONFLICT (model_name, model_version, check_type, period_start) DO UPDATE
    SET period_end = EXCLUDED.period_end, n = EXCLUDED.n, status = EXCLUDED.status, reasons = EXCLUDED.reasons,
        metrics = EXCLUDED.metrics, policy_version = EXCLUDED.policy_version, checked_at = now()""")

_DECISION = text("""
    INSERT INTO ml.monitoring_decisions (model_name, model_version, as_of, decision, reasons, evidence, policy_version)
    VALUES (:name, :version, :as_of, :decision, CAST(:reasons AS jsonb), CAST(:evidence AS jsonb), :policy)
    ON CONFLICT (model_name, model_version, as_of) DO UPDATE
    SET decision = EXCLUDED.decision, reasons = EXCLUDED.reasons, evidence = EXCLUDED.evidence,
        policy_version = EXCLUDED.policy_version, decided_at = now()""")


def save(engine: Engine, name: str, version: str, checks: dict[str, list[dict]], decision: str, reasons: list[str],
         evidence: dict, policy: str) -> int:
    """`checks` maps a check type to its rows, oldest first. Returns the number of result rows."""
    rows = [{"name": name, "version": version, "check": c, "policy": policy, **r,
             "reasons": json.dumps(r["reasons"]), "metrics": json.dumps(r["metrics"], default=str)}
            for c, rs in checks.items() for r in rs]
    as_of = max(r["period_end"] for r in rows)
    with engine.begin() as c:
        c.execute(_RESULT, rows)
        c.execute(_DECISION, {"name": name, "version": version, "as_of": as_of, "decision": decision,
                              "reasons": json.dumps(reasons), "evidence": json.dumps(evidence, default=str), "policy": policy})
    return len(rows)
