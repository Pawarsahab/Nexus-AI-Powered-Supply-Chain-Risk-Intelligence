"""Agent and document-search observability (NFR-OBS-2, NFR-COST-1), computed from app.agent_traces and
rag.queries. Nothing here is estimated except the cost, which uses the list prices in configs/monitoring.yaml.

`source` separates questions people asked from evaluation runs, so a test campaign does not distort the
figures for real use. Document searches made by an agent are part of that agent's question: their tokens are
counted once, in the trace.
"""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy import Engine

from backend.app.api.query import fetch
from backend.app.rag.usage import budget_config

SOURCES = ("user", "evaluation", "test", "unlabelled")

_OVERALL = """
SELECT count(*) AS questions,
       count(*) FILTER (WHERE status IN ('answered', 'partial')) AS written_by_llm,
       count(*) FILTER (WHERE status = 'answered_template') AS from_tables,
       count(*) FILTER (WHERE status = 'failed') AS failed,
       count(*) FILTER (WHERE status = 'refused') AS refused,
       count(*) FILTER (WHERE llm_calls > 0 AND status = 'answered_template') AS llm_draft_rejected,
       count(*) FILTER (WHERE llm_errors > 0) AS with_llm_error,
       count(*) FILTER (WHERE budget_exceeded) AS over_budget,
       sum(llm_calls) AS llm_calls, sum(tool_calls) AS tool_calls,
       sum(prompt_tokens) AS prompt_tokens, sum(completion_tokens) AS completion_tokens,
       sum(est_cost_usd)::float AS est_cost_usd,
       count(prompt_tokens) AS with_token_count,
       max(prompt_tokens + completion_tokens) AS max_tokens_one_question,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY latency_ms) AS p50_ms,
       percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms) AS p95_ms
FROM app.agent_traces WHERE source = ANY(:src)"""

_BY_DAY = """
SELECT created_at::date AS day, count(*) AS questions, sum(prompt_tokens + completion_tokens) AS tokens,
       percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms) AS p95_ms,
       count(*) FILTER (WHERE status = 'failed') AS failed
FROM app.agent_traces WHERE source = ANY(:src) GROUP BY 1 ORDER BY 1 DESC LIMIT 30"""

_BY_TOOL = """
SELECT st->>'tool' AS tool, count(*) AS calls,
       count(*) FILTER (WHERE st->>'status' <> 'ok') AS failed_calls,
       count(*) FILTER (WHERE (st->>'attempt')::int > 1) AS retries,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY (st->>'ms')::float) AS p50_ms,
       percentile_cont(0.95) WITHIN GROUP (ORDER BY (st->>'ms')::float) AS p95_ms
FROM app.agent_traces, jsonb_array_elements(steps) st
WHERE source = ANY(:src) GROUP BY 1 ORDER BY calls DESC"""

_BY_MODEL = """
SELECT coalesce(model, 'no model') AS model, count(*) AS questions, sum(prompt_tokens + completion_tokens) AS tokens,
       sum(est_cost_usd)::float AS est_cost_usd,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY latency_ms) AS p50_ms,
       percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms) AS p95_ms
FROM app.agent_traces WHERE source = ANY(:src) GROUP BY 1 ORDER BY questions DESC"""

_TOOL_ERRORS = """
SELECT st->>'tool' AS tool, left(st->>'error', 160) AS error, count(*) AS times, max(created_at) AS last_seen
FROM app.agent_traces, jsonb_array_elements(steps) st
WHERE source = ANY(:src) AND st->>'status' <> 'ok' GROUP BY 1, 2 ORDER BY times DESC, last_seen DESC LIMIT 10"""

_DOCUMENTS = """
SELECT status, count(*) AS questions, sum(prompt_tokens + completion_tokens) AS tokens,
       percentile_cont(0.5) WITHIN GROUP (ORDER BY latency_ms) AS p50_ms,
       percentile_cont(0.95) WITHIN GROUP (ORDER BY latency_ms) AS p95_ms
FROM rag.queries WHERE source = ANY(:src) GROUP BY 1 ORDER BY questions DESC"""

# Tokens per model in the last 24 hours, whatever the source: the free tier counts them all.
_LAST_DAY = """
SELECT model, sum(t)::int AS tokens, sum(calls)::int AS requests FROM (
    SELECT model, prompt_tokens + completion_tokens AS t, llm_calls AS calls FROM app.agent_traces
    WHERE created_at > now() - interval '24 hours' AND prompt_tokens IS NOT NULL
    UNION ALL
    SELECT model, prompt_tokens + completion_tokens, 1 FROM rag.queries
    WHERE asked_at > now() - interval '24 hours' AND prompt_tokens IS NOT NULL AND source <> 'agent') x
GROUP BY model ORDER BY tokens DESC"""


def summary(engine: Engine, sources: Sequence[str]) -> dict:
    p = {"src": list(sources)}
    cfg = budget_config()
    doc = [*sources, "agent"]
    return {"sources": sources, "overall": fetch(engine, _OVERALL, p)[0], "by_day": fetch(engine, _BY_DAY, p),
            "by_tool": fetch(engine, _BY_TOOL, p), "by_model": fetch(engine, _BY_MODEL, p),
            "tool_errors": fetch(engine, _TOOL_ERRORS, p), "documents": fetch(engine, _DOCUMENTS, {"src": doc}),
            "last_24_hours": fetch(engine, _LAST_DAY, {}),
            "limits": {k: cfg[k] for k in ("max_tokens_per_question", "max_cost_usd_per_question",
                                           "free_tokens_per_day", "free_requests_per_day")}}
