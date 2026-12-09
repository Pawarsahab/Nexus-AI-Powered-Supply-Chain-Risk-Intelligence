"""Integration tests for Phase 9 (skipped until scripts/optimize_supply_chain.py has run)."""

import json
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text

try:
    from backend.app.database.session import get_engine

    _engine = get_engine()
    with _engine.connect() as _c:
        _ready = _c.execute(text("SELECT count(*) FROM analytics.optimization_runs")).scalar_one() > 0
except Exception:
    _engine, _ready = None, False

pytestmark = pytest.mark.skipif(not _ready, reason="no optimisation runs (run scripts/optimize_supply_chain.py)")

from backend.app.analytics.kpis import optimization_kpis  # noqa: E402
from backend.app.optimization import store as S  # noqa: E402
from backend.app.optimization.data import load_config  # noqa: E402

OUT = Path(__file__).resolve().parents[1] / "reports" / "phase9"


def q(sql, **p):
    with _engine.connect() as c:
        return c.execute(text(sql), p).mappings().all()


def test_replans_are_solved_and_verified():
    rows = q("""SELECT DISTINCT ON (model) model, status, verified FROM analytics.optimization_runs
                WHERE purpose = 'replan' ORDER BY model, created_at DESC, run_id DESC""")
    assert {r["model"] for r in rows} == {"procurement", "routing"}
    assert all(r["status"] in ("OPTIMAL", "FEASIBLE") and r["verified"] for r in rows)


def test_recommendations_only_come_from_solved_verified_runs():
    bad = q("""SELECT count(*) AS n FROM analytics.optimization_recommendations r
               JOIN analytics.optimization_runs u USING (run_id)
               WHERE NOT u.verified OR u.status NOT IN ('OPTIMAL', 'FEASIBLE')""")
    assert bad[0]["n"] == 0


def test_infeasible_runs_carry_a_diagnosis_and_no_plan():
    rows = q("SELECT diagnosis, optimized FROM analytics.optimization_runs WHERE status = 'INFEASIBLE'")
    assert rows, "the configured scenarios include infeasible cases"
    for r in rows:
        assert r["diagnosis"]["conflicting_groups"] and r["optimized"] is None


def test_open_purchase_proposals_respect_moq_and_monthly_capacity():
    rows = q("""SELECT r.supplier_id, r.product_id, r.detail->>'month' AS month, sum(r.units) AS units,
                       min(r.units) AS smallest, sp.moq, sp.capacity_per_month
                FROM analytics.optimization_recommendations r
                JOIN core.supplier_products sp USING (supplier_id, product_id)
                WHERE r.rec_type = 'purchase_order' AND r.status = 'proposed'
                GROUP BY 1, 2, 3, sp.moq, sp.capacity_per_month""")
    assert rows
    for r in rows:
        assert r["smallest"] >= r["moq"] and r["units"] <= r["capacity_per_month"]


def test_approval_needs_an_allowed_role_and_is_audited():
    cfg = load_config()
    rec = q("""SELECT rec_id FROM analytics.optimization_recommendations
               WHERE rec_type = 'purchase_order' AND status = 'proposed' ORDER BY rec_id LIMIT 1""")[0]["rec_id"]
    tag = uuid.uuid4().hex[:8]
    with _engine.begin() as c:
        ids = {role: c.execute(text("""INSERT INTO app.users (email, password_hash, role, is_active)
                                       VALUES (:e, 'not-a-real-hash', :r, TRUE) RETURNING user_id"""),
                               {"e": f"{role}.{tag}@test.invalid", "r": role}).scalar_one()
               for role in ("analyst", "procurement_manager")}
    try:
        with pytest.raises(S.ApprovalError):
            S.decide(_engine, [rec], ids["analyst"], "approved", cfg["approval_roles"])
        assert q("SELECT status FROM analytics.optimization_recommendations WHERE rec_id = :r", r=rec)[0]["status"] == "proposed"
        assert S.decide(_engine, [rec], ids["procurement_manager"], "approved", cfg["approval_roles"], "test") == 1
        r = q("SELECT status, decided_by FROM analytics.optimization_recommendations WHERE rec_id = :r", r=rec)[0]
        assert r["status"] == "approved" and r["decided_by"] == ids["procurement_manager"]
        audit = q("""SELECT action, details FROM app.audit_logs WHERE user_id = :u AND entity_id = :e""",
                  u=ids["procurement_manager"], e=str(rec))
        assert audit and audit[0]["action"] == "recommendation_approved"
        with pytest.raises(S.ApprovalError):          # a decided recommendation cannot be decided again
            S.decide(_engine, [rec], ids["procurement_manager"], "rejected", cfg["approval_roles"])
    finally:
        with _engine.begin() as c:
            c.execute(text("""UPDATE analytics.optimization_recommendations
                              SET status = 'proposed', decided_by = NULL, decided_at = NULL, decision_note = NULL
                              WHERE rec_id = :r"""), {"r": rec})
            c.execute(text("DELETE FROM app.audit_logs WHERE user_id = ANY(:u)"), {"u": list(ids.values())})
            c.execute(text("DELETE FROM app.users WHERE user_id = ANY(:u)"), {"u": list(ids.values())})


def test_kpis_and_report():
    k = {x.key: x for x in optimization_kpis(_engine)}
    assert k["optimization_saving"].available and k["proposals_awaiting_approval"].value > 0
    res = json.loads((OUT / "optimization_results.json").read_text(encoding="utf-8"))
    assert res["replan"]["verified"] and (OUT / "optimization_report.md").exists()
    assert (OUT / "figures" / "01_risk_frontier.png").exists()
