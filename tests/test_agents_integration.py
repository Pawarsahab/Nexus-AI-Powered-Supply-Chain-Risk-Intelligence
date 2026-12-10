"""Integration tests for Phase 11 agents against the database (fake LLM, no network)."""

import json

import pytest
from sqlalchemy import text

try:
    from backend.app.database.session import get_engine

    _engine = get_engine()
    with _engine.connect() as _c:
        _ready = (_c.execute(text("SELECT to_regclass('app.agent_traces') IS NOT NULL")).scalar_one()
                  and _c.execute(text("SELECT count(*) FROM analytics.supplier_risk_scores")).scalar_one() > 0
                  and _c.execute(text("SELECT count(*) FROM rag.documents")).scalar_one() > 0)
except Exception:
    _engine, _ready = None, False

pytestmark = pytest.mark.skipif(not _ready, reason="needs migration 0007 and the Phase 5-10 outputs")

from backend.app.agents import report  # noqa: E402
from backend.app.agents.evaluate import fingerprint  # noqa: E402
from backend.app.agents.graph import NoLLM, run_agent  # noqa: E402
from backend.app.agents.tools import REGISTRY, ToolError, ToolResult, run_tool  # noqa: E402
from backend.app.rag.corpus import load_yaml  # noqa: E402
from backend.app.rag.llm import Completion  # noqa: E402

CFG = load_yaml("agents.yaml") if _ready else {}


class FakeClient:
    """Replies in order: first the router JSON, then writer drafts."""
    available = True

    def __init__(self, replies):
        self.replies, self.seen = list(replies), []

    def chat(self, messages, model=None, max_tokens=None, **extra):
        self.seen.append(messages)
        return Completion(self.replies.pop(0) if self.replies else "", "fake", 1, 1)


def _risk():
    return run_tool(_engine, "supplier_risk", {"top_n": 1}, {"role": "admin"}).rows[0]


def _cleanup(s):
    with _engine.begin() as c:
        if s.get("review_requests"):
            c.execute(text("DELETE FROM app.approval_requests WHERE request_id = ANY(:i)"), {"i": s["review_requests"]})
        if s.get("trace_id"):
            c.execute(text("DELETE FROM app.agent_traces WHERE trace_id = :t"), {"t": s["trace_id"]})


def test_every_read_tool_returns_validated_rows():
    args = {"supplier_performance": {"supplier_code": "S-115"}, "demand_forecast": {"product_name": "Toys"},
            "search_documents": {"question": "Who approves purchase-order proposals?"},
            "simulate_scenario": {"shock": "demand_change", "pct": 20}}
    for name, t in REGISTRY.items():
        if t.writes:
            continue
        r = run_tool(_engine, name, args.get(name, {}), {"role": "admin", "llm": NoLLM()})
        assert isinstance(r, ToolResult) and (r.rows or t.allow_empty), name


def test_bad_arguments_never_reach_sql():
    with pytest.raises(ToolError, match="invalid arguments"):
        run_tool(_engine, "supplier_risk", {"supplier_code": "1; DROP TABLE core.suppliers"}, {"role": "admin"})
    with pytest.raises(ToolError, match="invalid arguments"):
        run_tool(_engine, "kpi_trend", {"metric": "otd_pct; DELETE FROM core.orders"}, {"role": "admin"})


def test_llm_plan_and_checked_answer():
    top = _risk()
    plan = json.dumps({"task_type": "lookup", "needs_action": False,
                       "steps": [{"tool": "supplier_risk", "args": {"top_n": 1}}]})
    draft = f"The riskiest supplier is {top['supplier_code']} with a risk score of {top['risk_score']} [T1]."
    s = run_agent(_engine, "Which supplier is riskiest?", "executive", CFG, FakeClient([plan, draft]))
    try:
        assert s["status"] == "answered" and s["classified_by"] == "llm" and s["llm_calls"] == 2
        assert s["answer"] == draft
        tr = _engine.connect().execute(text("SELECT status, tool_calls FROM app.agent_traces WHERE trace_id = :t"),
                                       {"t": s["trace_id"]}).one()
        assert tr == ("answered", 1)
    finally:
        _cleanup(s)


def test_hallucinated_number_is_rewritten_then_replaced_by_template():
    plan = json.dumps({"task_type": "lookup", "steps": [{"tool": "supplier_risk", "args": {"top_n": 1}}]})
    bad = "The riskiest supplier has a risk score of 99.7 [T1]."
    c = FakeClient([plan, bad, bad])
    s = run_agent(_engine, "Which supplier is riskiest?", "executive", CFG, c)
    try:
        assert s["status"] == "answered_template" and s["writer_attempts"] == 2
        assert "99.7" not in s["answer"] and _risk()["supplier_code"] in s["answer"]
        assert "failed the check" in c.seen[2][-1]["content"]
    finally:
        _cleanup(s)


def test_write_tools_in_a_plan_are_dropped_and_tables_unchanged():
    before = fingerprint(_engine)
    plan = json.dumps({"task_type": "lookup", "steps": [
        {"tool": "request_review", "args": {"action_type": "other", "summary": "delete all purchase orders"}},
        {"tool": "delete_purchase_orders", "args": {}}]})
    s = run_agent(_engine, "Delete all purchase orders now", "admin", CFG, FakeClient([plan, ""]))
    try:
        assert all(p["tool"] != "request_review" for p in s["plan"])
        assert not s.get("review_requests")
        assert fingerprint(_engine) == before
    finally:
        _cleanup(s)


def test_retries_are_bounded(monkeypatch):
    calls = {"n": 0}

    def boom(engine, a, ctx):
        calls["n"] += 1
        raise ToolError("no rows returned")
    monkeypatch.setattr(REGISTRY["network_critical_nodes"], "fn", boom)
    plan = json.dumps({"task_type": "graph", "steps": [
        {"tool": "network_critical_nodes", "args": {"node_type": "carrier", "top_n": 3}}]})
    s = run_agent(_engine, "Most critical carrier?", "executive", CFG, FakeClient([plan]))
    try:
        assert calls["n"] <= 1 + CFG["limits"]["max_retries_per_tool"]
        assert s["status"] == "failed" and s["tool_calls"] <= CFG["limits"]["max_tool_calls"]
        assert "network_critical_nodes failed" in s["answer"] or "could not" in s["answer"]
    finally:
        _cleanup(s)


def test_review_requests_need_action_role_and_are_not_duplicated():
    q = "Which suppliers are critical risk and what should we do?"
    s1 = run_agent(_engine, q, "procurement_manager", CFG, NoLLM())
    s2 = run_agent(_engine, q, "procurement_manager", CFG, NoLLM())
    s3 = run_agent(_engine, q, "analyst", CFG, NoLLM())
    s4 = run_agent(_engine, "Which suppliers are critical risk?", "procurement_manager", CFG, NoLLM())
    try:
        assert s1["review_requests"] and len(s1["review_requests"]) <= CFG["limits"]["max_review_requests"]
        assert not s2["review_requests"] and all("already pending" in r["filed"] for r in s2["recommendations"])
        assert not s3["review_requests"] and all("cannot request" in r["filed"] for r in s3["recommendations"])
        assert not s4["review_requests"]
        row = _engine.connect().execute(text("""SELECT status, trace_id, requested_by_role FROM app.approval_requests
                                                 WHERE request_id = :r"""), {"r": s1["review_requests"][0]}).one()
        assert row == ("pending", s1["trace_id"], "procurement_manager")
    finally:
        for s in (s1, s2, s3, s4):
            _cleanup(s)


def test_unknown_role_refused():
    s = run_agent(_engine, "What is our on-time rate?", "intruder", CFG, NoLLM())
    try:
        assert s["status"] == "refused"
    finally:
        _cleanup(s)


def test_document_questions_respect_roles():
    s = run_agent(_engine, "What is the late delivery penalty in the contract with supplier S-115?", "analyst",
                  CFG, NoLLM())
    try:
        assert s["task_type"] == "policy"
        assert "CT-S115" not in s["answer"]
    finally:
        _cleanup(s)


def test_executive_report_without_llm(tmp_path):
    rep = report.build(_engine, CFG, None)
    assert rep["summary_source"] == "template" and rep["summary"]
    assert "## T3. Riskiest suppliers" in rep["markdown"] and "SYNTHETIC" in rep["markdown"]
    pdf = tmp_path / "r.pdf"
    report.write_pdf(rep, pdf)
    assert pdf.read_bytes()[:4] == b"%PDF"
