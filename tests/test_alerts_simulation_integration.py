"""Integration tests for Phase 12 against the database: deduplication, escalation and auto-resolve,
acknowledge/resolve permissions and audit, admin thresholds, scenario simulation and the approval queue.
Alert tests use the route_disruption type (no real alerts of that type) and as-of dates in 2030, and
remove everything they create."""

import uuid
from datetime import date

import pytest
from sqlalchemy import text

try:
    from backend.app.database.session import get_engine

    _engine = get_engine()
    with _engine.connect() as _c:
        _ready = (_c.execute(text("SELECT to_regclass('app.alert_runs') IS NOT NULL")).scalar_one()
                  and _c.execute(text("SELECT count(*) FROM analytics.inventory_policy")).scalar_one() > 0
                  and _c.execute(text("SELECT count(*) FROM analytics.optimization_runs")).scalar_one() > 0)
except Exception:
    _engine, _ready = None, False

pytestmark = pytest.mark.skipif(not _ready, reason="needs migration 0008 and the Phase 5-9 outputs")

from backend.app import approvals as A  # noqa: E402
from backend.app.alerts import engine as E  # noqa: E402
from backend.app.alerts import lifecycle as L  # noqa: E402
from backend.app.alerts import rules as RU  # noqa: E402
from backend.app.simulation import run as S  # noqa: E402

CFG = E.load_config() if _ready else {}
TYPE = "route_disruption"


def q(sql, **p):
    with _engine.connect() as c:
        return [dict(r) for r in c.execute(text(sql), p).mappings().all()]


@pytest.fixture
def users():
    tag = uuid.uuid4().hex[:8]
    roles = ("analyst", "logistics_manager", "procurement_manager", "admin")
    with _engine.begin() as c:
        ids = {r: c.execute(text("""INSERT INTO app.users (email, password_hash, role) VALUES (:e, 'not-a-real-hash', :r)
                                    RETURNING user_id"""), {"e": f"{r}.{tag}@test.invalid", "r": r}).scalar_one() for r in roles}
    yield ids
    with _engine.begin() as c:
        u = list(ids.values())
        c.execute(text("DELETE FROM app.approval_requests WHERE requested_by = ANY(:u) OR decided_by = ANY(:u)"), {"u": u})
        c.execute(text("DELETE FROM app.alert_settings WHERE updated_by = ANY(:u)"), {"u": u})
        c.execute(text("UPDATE app.alerts SET acknowledged_by = NULL, acknowledged_at = NULL WHERE acknowledged_by = ANY(:u)"), {"u": u})
        c.execute(text("UPDATE app.alerts SET resolved_by = NULL WHERE resolved_by = ANY(:u)"), {"u": u})
        c.execute(text("DELETE FROM app.alert_events WHERE user_id = ANY(:u)"), {"u": u})
        c.execute(text("DELETE FROM app.audit_logs WHERE user_id = ANY(:u)"), {"u": u})
        c.execute(text("DELETE FROM app.users WHERE user_id = ANY(:u)"), {"u": u})


@pytest.fixture
def clean_test_alerts():
    yield
    with _engine.begin() as c:
        c.execute(text("DELETE FROM app.alerts WHERE fingerprint LIKE 'route_disruption|route:test-%'"))
        c.execute(text("DELETE FROM app.alert_runs WHERE as_of_date >= '2030-01-01'"))


def _cand(eid, sev, value=1.0):
    c = {"alert_type": TYPE, "entity_type": "route", "entity_id": f"test-{eid}", "title": f"test lane {eid}",
         "condition": "late_rate_increase", "severity": sev, "exposure_value": 1000.0,
         "evidence": {"value": value}, "recommended_action": "test"}
    c["fingerprint"] = E.fingerprint(c)
    c["priority"] = E.priority(sev, 1000.0, CFG)
    return c


def _sync(d, cands):
    return E.sync(_engine, {"candidates": cands, "evaluated": [TYPE], "errors": {}, "thresholds": {}}, date.fromisoformat(d), CFG)


def _alert(eid):
    r = q("SELECT * FROM app.alerts WHERE fingerprint = :f ORDER BY alert_id",
          f=f"route_disruption|route:test-{eid}|late_rate_increase")
    return r


def test_same_condition_updates_instead_of_duplicating(clean_test_alerts):
    assert _sync("2030-01-07", [_cand("a", "medium")])["created"] == 1
    n = _sync("2030-01-07", [_cand("a", "medium")])
    assert n["unchanged"] == 1 and n["created"] == 0                     # re-running the same date changes nothing
    n = _sync("2030-01-14", [_cand("a", "medium", 2.0)])
    rows = _alert("a")
    assert n["updated"] == 1 and len(rows) == 1 and rows[0]["occurrences"] == 2 and rows[0]["evidence"]["value"] == 2.0
    assert _sync("2030-01-03", [_cand("a", "critical")])["skipped_older_run"] == 1   # never moves backwards
    events = q("SELECT event FROM app.alert_events WHERE alert_id = :a ORDER BY event_id", a=rows[0]["alert_id"])
    assert [e["event"] for e in events] == ["created", "updated"]


def test_escalation_reopens_an_acknowledged_alert(clean_test_alerts, users):
    _sync("2030-02-05", [_cand("b", "medium")])
    aid = _alert("b")[0]["alert_id"]
    L.acknowledge(_engine, aid, users["logistics_manager"], CFG)
    _sync("2030-02-12", [_cand("b", "medium", 3.0)])
    assert _alert("b")[0]["status"] == "acknowledged"                    # same severity: stays acknowledged
    n = _sync("2030-02-19", [_cand("b", "high")])
    a = _alert("b")[0]
    assert n["escalated"] == 1 and n["reopened"] == 1 and a["status"] == "open" and a["acknowledged_by"] is None


def test_auto_resolve_waits_for_consecutive_missed_runs(clean_test_alerts):
    _sync("2030-03-04", [_cand("c", "high")])
    n = _sync("2030-03-11", [])
    assert n["missed"] == 1 and _alert("c")[0]["status"] == "open"
    n = _sync("2030-03-18", [])
    a = _alert("c")[0]
    assert n["auto_resolved"] == 1 and a["status"] == "resolved" and "condition not met in 2 runs" in a["resolution_note"]
    _sync("2030-03-25", [_cand("c", "high")])                            # comes back: a new alert, history kept
    rows = _alert("c")
    assert len(rows) == 2 and rows[1]["status"] == "open"


def test_failed_rule_leaves_its_alerts_alone(clean_test_alerts, monkeypatch):
    _sync("2030-04-01", [_cand("d", "high")])
    monkeypatch.setitem(RU.RULES, TYPE, lambda *a: (_ for _ in ()).throw(RuntimeError("source down")))
    ev = E.evaluate(_engine, CFG, date(2030, 4, 8), [TYPE])
    assert TYPE in ev["errors"] and ev["evaluated"] == []
    E.sync(_engine, ev, date(2030, 4, 8), CFG)
    E.sync(_engine, ev, date(2030, 4, 15), CFG)
    assert _alert("d")[0]["status"] == "open"


def test_acknowledge_and_resolve_check_roles_and_are_audited(clean_test_alerts, users):
    _sync("2030-05-06", [_cand("e", "high")])
    aid = _alert("e")[0]["alert_id"]
    with pytest.raises(L.AlertError):
        L.acknowledge(_engine, aid, users["analyst"], CFG)
    with pytest.raises(L.AlertError):
        L.acknowledge(_engine, aid, users["procurement_manager"], CFG)     # not this alert type
    assert _alert("e")[0]["status"] == "open"
    L.acknowledge(_engine, aid, users["logistics_manager"], CFG, "looking")
    with pytest.raises(L.AlertError):
        L.resolve(_engine, aid, users["logistics_manager"], CFG, "  ")      # a note is required
    L.resolve(_engine, aid, users["admin"], CFG, "carrier confirmed recovery")
    a = _alert("e")[0]
    assert a["status"] == "resolved" and a["resolved_by"] == users["admin"]
    audit = q("SELECT action FROM app.audit_logs WHERE entity_type = 'alert' AND entity_id = :e ORDER BY audit_id", e=str(aid))
    assert [x["action"] for x in audit] == ["alert_acknowledged", "alert_resolved"]
    with pytest.raises(L.AlertError):
        L.resolve(_engine, aid, users["admin"], CFG, "again")


def test_admin_thresholds_are_validated_used_and_audited(users):
    with pytest.raises(L.AlertError):
        L.set_threshold(_engine, users["logistics_manager"], "stockout_risk", "high_probability", 0.3, CFG)
    with pytest.raises(L.AlertError):
        L.set_threshold(_engine, users["admin"], "stockout_risk", "high_probability", 1.5, CFG)
    with pytest.raises(L.AlertError):     # would put high above critical
        L.set_threshold(_engine, users["admin"], "stockout_risk", "high_probability", 0.6, CFG)
    with pytest.raises(L.AlertError):
        L.set_threshold(_engine, users["admin"], "stockout_risk", "no_such_key", 0.3, CFG)
    r = L.set_threshold(_engine, users["admin"], "stockout_risk", "medium_probability", 0.9 * CFG["rules"]["stockout_risk"]["medium_probability"], CFG)
    assert E.thresholds(_engine, CFG)["stockout_risk"]["medium_probability"] == pytest.approx(r["to"])
    L.set_threshold(_engine, users["admin"], "stockout_risk", "medium_probability", None, CFG)
    assert E.thresholds(_engine, CFG)["stockout_risk"]["medium_probability"] == CFG["rules"]["stockout_risk"]["medium_probability"]
    assert len(q("""SELECT 1 FROM app.audit_logs WHERE user_id = :u AND action = 'alert_threshold_changed'""", u=users["admin"])) == 2


def test_rules_only_read_the_past_and_cite_thresholds():
    th = E.thresholds(_engine, CFG)
    for name, fn in RU.RULES.items():
        for c in fn(_engine, th[name], date.fromisoformat(CFG["as_of"])):
            assert c["severity"] in ("medium", "high", "critical") and c["exposure_value"] >= 0
            assert "thresholds" in c["evidence"] and "data_origin" in c["evidence"]
    # before any data exists nothing can fire
    assert all(not fn(_engine, th[n], date(2014, 1, 6)) for n, fn in RU.RULES.items() if n != "supplier_concentration")


def test_null_scenario_reproduces_the_baseline():
    r = S.simulate(_engine, {"name": "null", "shocks": [{"type": "demand_change", "pct": 0}]}, reuse=False, persist=False)
    for row in r["impact"]:
        assert row["scenario"] == row["baseline"], row["kpi"]
        if row["reoptimised"] is not None:
            assert row["reoptimised"] == pytest.approx(row["baseline"], rel=1e-6), row["kpi"]
    assert r["status"] == "ok"


def test_supplier_loss_scenario_is_consistent():
    r = S.simulate(_engine, {"name": "t", "shocks": [{"type": "supplier_unavailable", "supplier": "top_volume"}]},
                   reuse=False, persist=False)
    p = r["procurement"]
    assert p["reoptimised"]["verified"] and r["routing"]["reoptimised"]["verified"]
    assert p["scenario"]["fill_rate"] < 1 and p["reoptimised"]["fill_rate"] >= p["scenario"]["fill_rate"]
    assert p["reoptimised"]["cost_incl_lost_sales"] <= p["scenario"]["cost_incl_lost_sales"] + 0.01
    sid = r["resolved"][0]["supplier_id"]
    assert sid not in set(r["procurement"].get("products_without_supplier", [])) and p["orders_lost_in_held_plan"] > 0


def test_unknown_targets_are_refused():
    for spec in ({"type": "supplier_unavailable", "supplier": "S-999"}, {"type": "route_unavailable", "carrier": "CR-NOPE"},
                 {"type": "route_unavailable", "route": 999999}):
        with pytest.raises(S.ScenarioError):
            S.simulate(_engine, {"name": "bad", "shocks": [spec]}, persist=False)


def test_scenario_plan_goes_through_four_eyes_approval(users):
    r = S.simulate(_engine, {"name": "Transport cost +15%", "shocks": [{"type": "transport_cost_change", "pct": 15}]})
    sid = r["scenario_id"]
    with pytest.raises(S.ScenarioError):
        S.submit_plan(_engine, sid, users["analyst"])
    rid = S.submit_plan(_engine, sid, users["procurement_manager"], "test")
    with pytest.raises(S.ScenarioError):
        S.submit_plan(_engine, sid, users["logistics_manager"])          # one pending request per scenario
    with pytest.raises(A.ApprovalError):
        A.decide(_engine, rid, users["procurement_manager"], "approved")   # not your own request
    with pytest.raises(A.ApprovalError):
        A.decide(_engine, rid, users["analyst"], "approved")
    assert A.decide(_engine, rid, users["logistics_manager"], "approved", "ok")["status"] == "approved"
    row = q("SELECT status, decided_by, decision_note FROM app.approval_requests WHERE request_id = :r", r=rid)[0]
    assert row == {"status": "approved", "decided_by": users["logistics_manager"], "decision_note": "ok"}
    with pytest.raises(A.ApprovalError):
        A.decide(_engine, rid, users["admin"], "rejected")
    assert q("SELECT 1 FROM app.audit_logs WHERE action = 'request_approved' AND entity_id = :e", e=str(rid))


def test_alert_escalation_files_one_review_request(clean_test_alerts, users):
    _sync("2030-06-03", [_cand("f", "critical")])
    aid = _alert("f")[0]["alert_id"]
    with pytest.raises(L.AlertError):
        L.escalate(_engine, aid, users["analyst"], CFG)
    rid = L.escalate(_engine, aid, users["logistics_manager"], CFG, "needs a carrier decision")
    with pytest.raises(L.AlertError):
        L.escalate(_engine, aid, users["logistics_manager"], CFG)
    r = q("SELECT action_type, status, requested_by FROM app.approval_requests WHERE request_id = :r", r=rid)[0]
    assert r == {"action_type": "review_alert", "status": "pending", "requested_by": users["logistics_manager"]}
    assert A.decide(_engine, rid, users["procurement_manager"], "rejected", "not now")["status"] == "rejected"
