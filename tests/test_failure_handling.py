"""What happens when a part is missing, slow or broken (Phase 15): NFR-REL-1, NFR-REL-2, NFR-COST-1, NFR-SEC-5."""

import io
import json
import time
import urllib.error

import pytest
from sqlalchemy import create_engine, text

from backend.app.rag import llm
from backend.app.rag.llm import Completion, GroqClient, LLMUnavailable
from backend.app.rag.usage import Metered, cost_usd

try:
    from backend.app.database.session import get_engine

    _engine = get_engine()
    with _engine.connect() as _c:
        _ready = _c.execute(text("SELECT to_regclass('ml.monitoring_results') IS NOT NULL")).scalar_one()
except Exception:
    _engine, _ready = None, False

needs_db = pytest.mark.skipif(not _ready, reason="needs the database at migration 0010")

if _ready:
    from api_support import P, _fresh_limits, app, client, h, q, users  # noqa: F401  (fixtures)

    from backend.app.api.routes import assistant
    from backend.app.services import runtime


# ------------------------------------------------------------------------------ the Groq client alone

LLM = {"llm": {"base_url": "http://x", "api_key_env": "NEXUS_TEST_KEY", "model": "a", "fallback_model": "b",
               "temperature": 0, "max_tokens": 10, "timeout_s": 60, "max_retries": 2}}
GOOD = {"choices": [{"message": {"content": "hello"}}], "model": "a", "usage": {"prompt_tokens": 7, "completion_tokens": 3}}


def http(code, retry_after=None):
    return urllib.error.HTTPError("http://x", code, "no", {"retry-after": retry_after} if retry_after else {}, io.BytesIO())


@pytest.fixture
def groq(monkeypatch):
    """A client whose network answers come from a list; waiting is recorded, not done."""
    monkeypatch.setenv("NEXUS_TEST_KEY", "not-a-real-key")
    waits = []
    monkeypatch.setattr(llm.time, "sleep", waits.append)

    def make(*answers):
        c, left = GroqClient(LLM), list(answers)
        c.models, c.waits = [], waits

        def post(payload):
            c.models.append(payload["model"])
            a = left.pop(0) if left else http(500)
            if isinstance(a, Exception):
                raise a
            return a
        monkeypatch.setattr(c, "_post", post)
        return c
    return make


ASK = [{"role": "user", "content": "hi"}]


def test_rate_limit_then_success_waits_as_told(groq):
    c = groq(http(429, "3"), GOOD)
    assert c.chat(ASK).text == "hello" and c.waits == [3.0]


@pytest.mark.parametrize("trouble", [
    http(500), http(503, "Wed, 21 Oct 2026 07:28:00 GMT"), urllib.error.URLError("no route"), TimeoutError(), ConnectionResetError(),
    json.JSONDecodeError("bad", "<html>", 0), {"error": "overloaded"}, {"choices": []}, {"choices": [{"message": None}]}])
def test_one_bad_answer_is_retried(groq, trouble):
    assert groq(trouble, GOOD).chat(ASK).text == "hello"


def test_retries_are_bounded_and_the_second_model_is_tried(groq):
    c = groq()
    with pytest.raises(LLMUnavailable):
        c.chat(ASK)
    assert c.models == ["a"] * 3 + ["b"] * 3


def test_daily_quota_goes_straight_to_the_second_model(groq):
    c = groq(http(429, "4000"), GOOD)
    assert c.chat(ASK).text == "hello" and c.models == ["a", "b"] and c.waits == []


def test_wrong_key_is_not_retried(groq):
    c = groq(http(401))
    with pytest.raises(LLMUnavailable, match="401"):
        c.chat(ASK)
    assert len(c.models) == 1


def test_time_limit_stops_waiting(groq):
    c = groq(http(429, "15"), GOOD)
    c.deadline = time.monotonic() + 5
    with pytest.raises(LLMUnavailable, match="time limit"):
        c.chat(ASK)
    assert c.waits == []
    c.deadline = time.monotonic() - 1
    with pytest.raises(LLMUnavailable, match="time limit"):
        c.chat(ASK)


# -------------------------------------------------------------------------- token budget (NFR-COST-1)

BUDGET = {"price_per_million": {"m": {"prompt": 1.0, "completion": 2.0}}, "max_tokens_per_question": 100,
          "max_cost_usd_per_question": 1.0, "max_seconds_per_question": 45}


class Fake:
    available = True

    def __init__(self, *replies, model="m", size=(30, 20)):
        self.replies, self.model, self.size = list(replies), model, size

    def chat(self, messages, **k):
        r = self.replies.pop(0) if self.replies else ""
        if isinstance(r, Exception):
            raise r
        return Completion(r, self.model, *self.size)


def test_budget_counts_tokens_and_cost_and_then_refuses():
    m = Metered(Fake(), BUDGET)
    m.chat(ASK); m.chat(ASK)
    assert m.tokens == 100 and m.cost == pytest.approx((60 + 80) / 1e6) and not m.exceeded
    with pytest.raises(LLMUnavailable, match="budget"):
        m.chat(ASK)
    assert m.exceeded and m.calls == 2


def test_unknown_price_is_not_shown_as_free():
    assert cost_usd("new-model", 10, 10, BUDGET["price_per_million"]) is None
    m = Metered(Fake(model="new-model"), BUDGET)
    m.chat(ASK)
    assert m.columns() == {"prompt_tokens": 30, "completion_tokens": 20, "est_cost_usd": None}
    assert Metered(Fake(), BUDGET).columns()["prompt_tokens"] is None


def test_every_priced_model_is_the_one_configured():
    import yaml

    from backend.app.core.config import ROOT
    read = lambda n: yaml.safe_load((ROOT / "configs" / n).read_text(encoding="utf-8"))
    rag, mon = read("rag.yaml")["llm"], read("monitoring.yaml")["llm"]
    assert {rag["model"], rag["fallback_model"]} <= set(mon["price_per_million"])


# ----------------------------------------------------------------------- the API with a broken part

def _question(client, users, **extra):
    return client.post(f"{P}/agents/ask", headers=h(client, users, "executive"),
                       json={"question": "Which suppliers are the riskiest?", **extra})


@needs_db
@pytest.mark.parametrize("reply", [LLMUnavailable("HTTP 429 from a"), "not json at all", '{"task_type": "lookup", "steps": "x"}',
                                   '{"task_type": "lookup", "steps": [{"tool": null}, 5, {"tool": "supplier_risk", "args": []}]}'])
def test_analyst_still_answers_when_the_model_fails_or_talks_nonsense(client, users, monkeypatch, reply):
    monkeypatch.setattr(assistant, "_client", lambda use_llm=True: Fake(reply, LLMUnavailable("down"), LLMUnavailable("down")))
    r = _question(client, users)
    d = r.json()["data"]
    assert r.status_code == 200 and d["status"] == "answered_template" and "S-1" in d["answer"], d
    t = q("SELECT source, llm_errors, est_cost_usd FROM app.agent_traces WHERE trace_id = :t", t=d["trace_id"])[0]
    assert t["source"] == "test" and t["llm_errors"] >= 1


@needs_db
def test_question_over_budget_is_answered_from_the_tables(client, users, monkeypatch):
    plan = '{"task_type": "lookup", "steps": [{"tool": "supplier_risk", "args": {}}]}'
    monkeypatch.setattr(assistant, "_client", lambda use_llm=True: Fake(plan, "unused", size=(30_000, 0)))
    d = _question(client, users).json()["data"]
    assert d["status"] == "answered_template" and d["tokens"] == 30_000
    assert q("SELECT budget_exceeded AS b FROM app.agent_traces WHERE trace_id = :t", t=d["trace_id"])[0]["b"]


@needs_db
def test_agent_question_is_audited_with_its_tool_calls(client, users):
    d = _question(client, users, use_llm=False).json()["data"]
    a = q("SELECT user_id, details FROM app.audit_logs WHERE action = 'agent_question' AND entity_id = :t", t=str(d["trace_id"]))
    assert a[0]["user_id"] == users["executive"]["user_id"] and "supplier_risk: ok" in a[0]["details"]["tool_calls"]


@needs_db
def test_stream_reports_progress_then_the_answer(client, users):
    r = client.post(f"{P}/agents/ask/stream", headers=h(client, users, "executive"),
                    json={"question": "Which suppliers are the riskiest?", "use_llm": False})
    ev = [json.loads(x) for x in r.text.splitlines()]
    assert r.headers["content-type"].startswith("application/x-ndjson") and r.headers["X-Request-ID"]
    assert [e["event"] for e in ev[:-1]] == ["progress"] * (len(ev) - 1) and len(ev) >= 4
    assert ev[-1]["event"] == "result" and ev[-1]["data"]["answer"]


@needs_db
def test_stream_failure_is_the_last_line_without_details(client, users, monkeypatch):
    def broken(*a, **k):
        yield {"event": "progress", "step": "orchestrator"}
        raise RuntimeError("secret detail /home/x")
    monkeypatch.setattr(assistant, "iterate_agent", broken)
    r = client.post(f"{P}/agents/ask/stream", headers=h(client, users, "executive"), json={"question": "anything at all"})
    last = json.loads(r.text.splitlines()[-1])
    assert last["event"] == "error" and last["request_id"] == r.headers["X-Request-ID"] and "secret" not in r.text


@pytest.fixture
def quiet(app):
    """A client that returns the error response, as a real server does, instead of raising it in the test."""
    from fastapi.testclient import TestClient
    return TestClient(app, raise_server_exceptions=False)


@needs_db
def test_database_down_gives_503_and_health_says_so(quiet, client, users, monkeypatch):
    head = h(client, users, "analyst")
    dead = create_engine("postgresql+psycopg://nobody:x@127.0.0.1:1/none", connect_args={"connect_timeout": 2})
    monkeypatch.setattr("backend.app.api.deps.get_api_engine", lambda kind="read": dead)
    assert quiet.get(f"{P}/health").status_code == 503
    r = quiet.get(f"{P}/suppliers", headers=head)
    assert r.status_code == 503 and r.json()["error"] == {"code": "unavailable", "message": "the database is not available",
                                                          "details": []}
    assert "127.0.0.1" not in r.text and r.json()["request_id"]


@needs_db
def test_slow_query_gives_504(quiet, client, users, monkeypatch):
    from backend.app.api.routes import suppliers as route
    from backend.app.database.session import get_settings
    slow = create_engine(get_settings().database_url, connect_args={"options": "-c statement_timeout=200"})

    def wait(*a, **k):
        with slow.connect() as c:
            c.execute(text("SELECT pg_sleep(5)"))
    monkeypatch.setattr(route, "paged", wait)
    t = time.perf_counter()
    r = quiet.get(f"{P}/suppliers", headers=h(client, users, "analyst"))
    assert r.status_code == 504 and r.json()["error"]["code"] == "timeout" and time.perf_counter() - t < 3


@needs_db
def test_unexpected_error_gives_an_id_and_no_stack_trace(quiet, client, users, monkeypatch):
    from backend.app.api.routes import suppliers as route
    monkeypatch.setattr(route, "paged", lambda *a, **k: 1 / 0)
    r = quiet.get(f"{P}/suppliers", headers=h(client, users, "analyst"))
    assert r.status_code == 500 and r.json()["error"]["code"] == "internal_error" and r.json()["request_id"]
    assert "ZeroDivision" not in r.text and "Traceback" not in r.text


@needs_db
def test_missing_model_file_stops_scoring_only_and_recovers(quiet, client, users, monkeypatch):
    from ml.shipment_delay import registry
    head = h(client, users, "analyst")
    runtime.reset()
    with monkeypatch.context() as m:
        m.setattr(registry, "ROOT", registry.ROOT / "no-such-folder")
        r = quiet.get(f"{P}/shipments/77204/score", headers=head)
        assert r.status_code == 503 and r.json()["error"]["message"] == "the delay model is not available"
        assert quiet.get(f"{P}/shipments/77204", headers=head).status_code == 200
    assert quiet.get(f"{P}/shipments/77204/score", headers=head).status_code == 200


@needs_db
def test_unreadable_batch_report_does_not_break_the_page(client, users, monkeypatch, tmp_path):
    from backend.app.api.routes import models
    (tmp_path / "broken.json").write_text("{", encoding="utf-8")
    (tmp_path / "ok.json").write_text('{"batch_id": "b"}', encoding="utf-8")
    monkeypatch.setattr(models, "_BATCHES", tmp_path)
    d = client.get(f"{P}/models/monitoring/batches", headers=h(client, users, "analyst")).json()["data"]
    assert d == [{"file": "broken.json", "error": "unreadable"}, {"file": "ok.json", "batch_id": "b"}]


# ------------------------------------------------------------------------------- solver and registry

def test_solver_without_time_never_returns_an_unproven_plan_as_optimal():
    import random

    from backend.app.optimization.solver import OK_STATUSES, Model, solve
    rnd = random.Random(1)
    m = Model("hard")
    xs = [m.var(f"x{i}", ub=1, integer=True, cost=-rnd.randint(50, 100)) for i in range(120)]
    for k in range(40):
        m.add("cap", f"c{k}", {x: rnd.randint(10, 99) for x in xs}, ub=1500)
    r = solve(m, {"lp": "GLOP", "milp": "SCIP", "time_limit_s": 0.2, "relative_gap": 0.0})
    assert r.status != "OPTIMAL" and r.wall_s < 5
    assert (r.status in OK_STATUSES) == bool(r.values)


@needs_db
def test_promoting_an_unknown_version_leaves_the_current_model_in_production():
    from ml.shipment_delay import registry
    before = q("SELECT name, version FROM ml.model_registry WHERE stage = 'production' ORDER BY 1")
    with pytest.raises(ValueError, match="not found"):
        registry.promote(_engine, "shipment_delay", "v999")
    assert q("SELECT name, version FROM ml.model_registry WHERE stage = 'production' ORDER BY 1") == before
