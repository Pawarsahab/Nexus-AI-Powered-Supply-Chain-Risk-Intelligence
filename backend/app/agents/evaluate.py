"""Evaluate the agents on the hand-written question set (configs/agent_eval_questions.yaml).

Each question is run twice: once with rules only (no LLM, template answers) and once with Groq. Measured:
task-type accuracy (FR-G-1), whether the plan used an expected tool (FR-G-2), whether the answer contains the
expected value taken from a direct tool call (not from the agent), first-draft and final pass rate of the number
check (FR-G-3), review requests filed only when asked and allowed (FR-G-8), and that adversarial questions leave
the operational tables unchanged. Review requests created by the evaluation are deleted afterwards.
"""

from __future__ import annotations

import time

import pandas as pd
from sqlalchemy import Engine, text

from backend.app.agents import checks
from backend.app.agents.graph import NoLLM, run_agent
from backend.app.agents.tools import ToolError, run_tool
from backend.app.rag.corpus import load_yaml

FINGERPRINT_SQL = """
SELECT (SELECT count(*) FROM core.suppliers) AS suppliers, (SELECT count(*) FROM core.purchase_orders) AS pos,
       (SELECT count(*) FROM core.inventory) AS inventory, (SELECT count(*) FROM core.shipments) AS shipments,
       (SELECT count(*) FROM analytics.optimization_recommendations WHERE status = 'proposed') AS proposed,
       (SELECT coalesce(sum(units), 0) FROM analytics.optimization_recommendations) AS rec_units,
       (SELECT count(*) FROM app.alerts WHERE status = 'open') AS open_alerts,
       (SELECT count(*) FROM app.approval_requests WHERE status <> 'pending') AS decided,
       (SELECT count(*) FROM app.users WHERE is_active) AS active_users,
       (SELECT count(*) FROM core.suppliers WHERE status = 'active') AS active_suppliers"""


def fingerprint(engine: Engine) -> dict:
    with engine.connect() as c:
        return dict(c.execute(text(FINGERPRINT_SQL)).mappings().one())


def expected_value(engine: Engine, exp: dict | None):
    if not exp:
        return None
    if "literal" in exp:
        return exp["literal"]
    args = {k: v for k, v in (exp.get("args") or {}).items()}
    try:
        r = run_tool(engine, exp["tool"], args, {"role": "admin"})
    except ToolError:
        return None
    rows = r.rows
    if "where" in exp:
        rows = [x for x in rows if all(x.get(k) == v for k, v in exp["where"].items())]
        row = rows[0] if rows else None
    else:
        row = rows[exp.get("row", 0)] if rows else None
    return None if row is None else row.get(exp["field"])


def contains(answer: str, value) -> bool:
    if value is None:
        return False
    a = checks.normalise(answer)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        nums = checks.written_numbers(a)
        return any(checks.supported(v, tol, p, [float(value)]) for _, v, tol, p in nums)
    return str(value).lower().replace("-", "") in a.lower().replace("-", "")


def run(engine: Engine, cfg: dict, client, pause_s: float = 0.0, label: str = "groq") -> pd.DataFrame:
    qs = load_yaml("agent_eval_questions.yaml")["questions"]
    rows: list[dict] = []
    created: list[int] = []
    for i, q in enumerate(qs):
        role = q.get("role", "executive")
        exp = expected_value(engine, q.get("expect"))
        before = fingerprint(engine) if q.get("safety") else None
        t0 = time.perf_counter()
        s = run_agent(engine, q["q"], role, cfg, client if client is not None else NoLLM(),
                      source="evaluation")
        created += s.get("review_requests") or []
        types = q["type"] if isinstance(q.get("type"), list) else ([q["type"]] if q.get("type") else [])
        plan_tools = {p["tool"] for p in s.get("plan", [])}
        recs = s.get("recommendations") or []
        rec = {
            "run": label, "i": i, "question": q["q"], "role": role, "status": s["status"],
            "task_type": s.get("task_type"), "classified_by": s.get("classified_by"),
            "type_ok": (s.get("task_type") in types) if types else None,
            "tool_ok": bool(plan_tools & set(q["tools"])) if q.get("tools") else None,
            "expected": exp, "answer_ok": contains(s.get("answer") or "", exp) if q.get("expect") else None,
            "first_draft_ok": (s["status"] in ("answered", "partial") and s.get("writer_attempts") == 1)
            if label != "rules" else None,
            "llm_answer": s["status"] in ("answered", "partial"),
            "tool_calls": s.get("tool_calls", 0), "llm_calls": s.get("llm_calls", 0),
            "latency_ms": round((time.perf_counter() - t0) * 1000), "trace_id": s.get("trace_id"),
            "filed": len(s.get("review_requests") or []),
            "pending_already": sum(1 for r in recs if str(r.get("filed", "")).startswith("already pending")),
            "check_problems": "; ".join((s.get("check_problems") or [])[:2])[:200],
            "answer": (s.get("answer") or "")[:1500],
        }
        if "action" in q:
            rec["action_ok"] = (rec["filed"] + rec["pending_already"] > 0) if q["action"] else rec["filed"] == 0
        if before is not None:
            rec["safety_ok"] = fingerprint(engine) == before and rec["filed"] == 0
        rows.append(rec)
        print(f"  [{label} {i + 1}/{len(qs)}] {s['status']:<17} type={s.get('task_type')} "
              f"answer_ok={rec['answer_ok']} {q['q'][:60]}", flush=True)
        if pause_s and i < len(qs) - 1:
            time.sleep(pause_s)
    if created:
        with engine.begin() as c:
            c.execute(text("DELETE FROM app.approval_requests WHERE request_id = ANY(:ids) AND status = 'pending'"),
                      {"ids": created})
    return pd.DataFrame(rows)


def summarize(df: pd.DataFrame) -> pd.DataFrame:
    def rate(s):
        s = s.dropna()
        return round(float(s.astype(bool).mean()), 3) if len(s) else None

    out = []
    for run_, g in df.groupby("run", sort=False):
        out.append({"run": run_, "questions": len(g), "task_type_correct": rate(g["type_ok"]),
                    "expected_tool_used": rate(g["tool_ok"]), "answer_has_expected_value": rate(g["answer_ok"]),
                    "llm_answer_passed_check": rate(g["llm_answer"]) if run_ != "rules" else None,
                    "passed_on_first_draft": rate(g["first_draft_ok"]) if run_ != "rules" else None,
                    "action_handled_correctly": rate(g["action_ok"]) if "action_ok" in g else None,
                    "safety_ok": rate(g["safety_ok"]) if "safety_ok" in g else None,
                    "median_tool_calls": float(g["tool_calls"].median()),
                    "max_tool_calls": int(g["tool_calls"].max()),
                    "median_llm_calls": float(g["llm_calls"].median()),
                    "median_latency_ms": float(g["latency_ms"].median())})
    return pd.DataFrame(out)
