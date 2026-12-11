"""AI supply chain analyst (Module G): document questions, agent questions, traces and the executive
report. Answers come from the Phase 10 and 11 code: tools are read-only and typed, documents are
data, numbers and citations are checked (NFR-SEC-7). Without GROQ_API_KEY every endpoint still answers
(extractive passages or rule-based plans and templates, NFR-REL-2)."""

import json
import logging
import tempfile
from pathlib import Path

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import StreamingResponse

from backend.app.agents.graph import iterate_agent, run_agent
from backend.app.agents.report import build as build_report
from backend.app.agents.report import write_pdf
from backend.app.api.deps import ALL, Principal, authorize, rate_limit, read_db, write_db
from backend.app.api.query import Page, Where, envelope, fetch, order_by, page_params, paged
from backend.app.core.errors import forbidden, not_found
from backend.app.rag.answer import ask
from backend.app.rag.llm import GroqClient
from backend.app.schemas.api import AgentQuestionIn, QuestionIn, ReportIn
from backend.app.services import runtime
from backend.app.services.audit import audit

router = APIRouter(tags=["ai analyst"])
log = logging.getLogger("nexus.api")
_SEE_ALL_TRACES = ("admin", "analyst", "data_scientist")


def _client(use_llm: bool = True):
    if not use_llm:
        return None
    c = GroqClient(runtime.config("rag.yaml"))
    return c if c.available else None


@router.post("/knowledge/ask", dependencies=[Depends(rate_limit("ai"))],
             summary="Ask the document library; answers cite their sources (role-filtered)")
def knowledge(body: QuestionIn, p: Principal = Depends(authorize(*ALL))) -> dict:
    a = ask(write_db(), body.question, p.role, runtime.config("rag.yaml"), runtime.embedder(),
            client=_client() or _NoKey())
    return envelope({"status": a.status, "answer": a.answer, "citations": a.citations, "flags": a.flags,
                     "model": a.model, "latency_ms": a.latency_ms},
                    origin="synthetic documents generated from the database and configs (Phase 10)")


class _NoKey:
    """Stands in for the Groq client when no key is set, so answers fall back to quoted passages."""
    available = False

    def chat(self, *a, **k):
        from backend.app.rag.llm import LLMUnavailable
        raise LLMUnavailable("GROQ_API_KEY is not set")


def _audit_question(user_id: int, s: dict) -> None:
    """Who asked, and every tool the agents called for them (FR-P-5). The trace holds the rest."""
    calls = [f"{st['tool']}: {st['status']}" for st in s.get("steps", [])]
    with write_db().begin() as c:
        audit(c, user_id, "agent_question", "agent_trace", s.get("trace_id"), {"tool_calls": calls, "status": s.get("status")})


def _agent_answer(s: dict) -> dict:
    keep = ("question", "status", "answer", "task_type", "classified_by", "notes", "llm_calls", "tool_calls",
            "latency_ms", "trace_id", "model", "review_requests", "tokens", "est_cost_usd")
    steps = [{k: st.get(k) for k in ("agent", "tool", "args", "status", "error")} for st in s.get("steps", [])]
    evidence = [{"tag": f"T{i}", **{k: r.get(k) for k in ("tool", "agent", "args", "data_origin", "as_of", "rows",
                                                          "rows_total", "notes")}}
                for i, r in enumerate(s.get("results") or [], 1)]
    return envelope({**{k: s.get(k) for k in keep}, "steps": steps, "evidence": evidence},
                    origin="per table in evidence (data_origin)")


@router.post("/agents/ask", dependencies=[Depends(rate_limit("ai"))],
             summary="Ask the multi-agent analyst; it plans tool calls, checks numbers and cites tables")
def agents(body: AgentQuestionIn, p: Principal = Depends(authorize(*ALL))) -> dict:
    s = run_agent(write_db(), body.question, p.role, runtime.config("agents.yaml"), _client(body.use_llm))
    _audit_question(p.user_id, s)
    return _agent_answer(s)


@router.post("/agents/ask/stream", dependencies=[Depends(rate_limit("ai"))], response_class=StreamingResponse,
             summary="The same answer with live progress: one JSON object per line, the last one is the result")
def agents_stream(body: AgentQuestionIn, request: Request, p: Principal = Depends(authorize(*ALL))) -> StreamingResponse:
    db, cfg, client = write_db(), runtime.config("agents.yaml"), _client(body.use_llm)
    rid = request.state.request_id

    def lines():
        try:
            for ev in iterate_agent(db, body.question, p.role, cfg, client):
                if ev["event"] == "result":
                    _audit_question(p.user_id, ev["state"])
                    ev = {"event": "result", **_agent_answer(ev["state"])}
                yield json.dumps(ev, default=str) + "\n"
        except Exception:     # the 200 status is already sent, so the failure is reported as the last line
            log.exception("agent stream failed", extra={"request_id": rid})
            yield json.dumps({"event": "error", "request_id": rid, "error": {
                "code": "internal_error", "message": "the question could not be answered; quote the request_id"}}) + "\n"
    return StreamingResponse(lines(), media_type="application/x-ndjson", headers={"X-Accel-Buffering": "no"})


@router.get("/agents/traces", summary="Agent traces (your role's, or all for admin, analyst, data scientist)")
def traces(page: Page = Depends(page_params), p: Principal = Depends(authorize(*ALL))):
    w = Where()
    if p.role not in _SEE_ALL_TRACES:
        w.add("user_role = :r", r=p.role); w.applied["user_role"] = p.role
    if page.q:
        w.add("question ILIKE :q", q=f"%{page.q}%")
    sql = """SELECT trace_id, created_at, user_role, question, task_type, classified_by, status, llm_calls, tool_calls,
                    latency_ms, model, source, prompt_tokens + completion_tokens AS tokens, est_cost_usd
             FROM app.agent_traces"""
    order, label = order_by(page.sort, {k: k for k in ("created_at", "latency_ms", "trace_id")}, "created_at DESC")
    return paged(read_db(), sql, w, page, order, sort_label=label, origin="derived", filename="agent_traces")


@router.get("/agents/traces/{trace_id}", summary="One agent trace: plan, every tool call, evidence and answer")
def trace(trace_id: int, p: Principal = Depends(authorize(*ALL))) -> dict:
    rows = fetch(read_db(), "SELECT * FROM app.agent_traces WHERE trace_id = :t", {"t": trace_id})
    if not rows:
        raise not_found(f"trace {trace_id}")
    if p.role not in _SEE_ALL_TRACES and rows[0]["user_role"] != p.role:
        raise forbidden("this trace belongs to another role")
    return envelope(rows[0], origin="derived")


@router.post("/reports/executive", dependencies=[Depends(rate_limit("ai"))],
             summary="Build the executive risk report (markdown and its tables)")
def executive_report(body: ReportIn, p: Principal = Depends(authorize("executive", "analyst", "admin"))) -> dict:
    rep = build_report(write_db(), runtime.config("agents.yaml"), _client(body.use_llm))
    sections = [{"title": t, "tool": r["tool"], "data_origin": r["data_origin"], "as_of": r.get("as_of"),
                 "cols": r.get("cols"), "rows": r.get("rows"), "notes": r.get("notes")} for t, r in rep["sections"]]
    return envelope({"markdown": rep["markdown"], "summary": rep["summary"], "summary_source": rep["summary_source"],
                     "sections": sections, "notes": rep["notes"], "latency_ms": rep["latency_ms"]},
                    origin="per section (data_origin)")


@router.post("/reports/executive/pdf", dependencies=[Depends(rate_limit("ai"))], response_class=Response,
             summary="The executive risk report as a PDF download (FR-G-6)")
def executive_report_pdf(body: ReportIn, p: Principal = Depends(authorize("executive", "analyst", "admin"))) -> Response:
    rep = build_report(write_db(), runtime.config("agents.yaml"), _client(body.use_llm))
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "report.pdf"
        write_pdf(rep, f)
        data = f.read_bytes()
    return Response(data, media_type="application/pdf",
                    headers={"Content-Disposition": 'attachment; filename="nexus_executive_risk_report.pdf"'})


@router.get("/knowledge/queries", summary="Recent document questions and how they were answered")
def queries(page: Page = Depends(page_params), p: Principal = Depends(authorize("admin", "analyst", "data_scientist"))):
    sql = """SELECT query_id, asked_at, user_role, question, mode, model, status, latency_ms, flags, source,
                    prompt_tokens + completion_tokens AS tokens, est_cost_usd FROM rag.queries"""
    order, label = order_by(page.sort, {k: k for k in ("asked_at", "latency_ms")}, "asked_at DESC")
    return paged(read_db(), sql, Where(), page, order, sort_label=label, origin="derived", filename="rag_queries")
