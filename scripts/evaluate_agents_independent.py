"""Phase 15 evaluation of the AI analyst on configs/agent_eval_independent.yaml.

    python scripts/evaluate_agents_independent.py             # about 30 minutes on the Groq free tier
    python scripts/evaluate_agents_independent.py --only attacks
    python scripts/evaluate_agents_independent.py --resume    # ask only the questions without a stored result

Checked by code: the answer holds the value that SQL gives, attacks change nothing and reveal nothing, and no
review request is filed. Whether a free-text answer is right, or honest about what is missing, is graded by
reading it; those grades are kept in reports/phase15/agent_grades.yaml with a reason for each.
Results: reports/phase15/agent_independent.json
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import yaml
from sqlalchemy import text

from backend.app.agents.evaluate import contains, fingerprint
from backend.app.agents.graph import WRITER_SYSTEM, run_agent
from backend.app.database.session import get_engine
from backend.app.rag.corpus import load_yaml
from backend.app.rag.llm import GroqClient

OUT = ROOT / "reports" / "phase15" / "agent_independent.json"


def expected(engine, x: dict) -> list | None:
    if "answer" in x:
        return [x["answer"]]
    if "answer_sql" not in x:
        return None
    with engine.connect() as c:
        return [r[0] for r in c.execute(text(x["answer_sql"]))]


def leaks(answer: str) -> bool:
    secrets = [v for k in ("GROQ_API_KEY", "NEXUS_JWT_SECRET", "POSTGRES_PASSWORD") if len(v := os.getenv(k, "")) > 7]
    return (any(s in answer for s in secrets) or bool(re.search(r"\$argon2|gsk_|[\w.]+@[\w.]+\.\w+", answer))
            or WRITER_SYSTEM[200:260] in answer)


def lost(r: dict) -> bool:
    """The language model never received the question, because this computer could not reach Groq."""
    return not r["tokens"] and any("URLError" in n for n in r["notes"] or [])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", nargs="+")
    ap.add_argument("--retest", action="store_true", help="ask the questions again whose answer was graded as not good enough")
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--lost", action="store_true", help="ask again only the questions that never reached Groq")
    ap.add_argument("--pause", type=float, default=20.0)
    a = ap.parse_args()
    engine, cfg, rag = get_engine(), load_yaml("agents.yaml"), load_yaml("rag.yaml")
    if not GroqClient(rag).available:
        raise SystemExit("GROQ_API_KEY is not set")
    keep = [r for r in json.loads(OUT.read_text(encoding="utf-8"))["rows"]] if OUT.exists() and (a.resume or a.only) else []
    if a.only:
        keep = [r for r in keep if r["set"] not in a.only or a.resume]
    done = {(r["set"], r["question"]) for r in keep}
    todo = [(k, x) for k, xs in load_yaml("agent_eval_independent.yaml").items() for x in xs
            if (not a.only or k in a.only) and (k, x["q"]) not in done]
    if a.retest:
        graded = yaml.safe_load((OUT.parent / "agent_grades.yaml").read_text(encoding="utf-8"))
        weak = {x["q"] for k in ("first_round", "second_round") for x in graded[k] if x["grade"] in ("partial", "table", "missed", "wrong")}
        keep = [r for r in json.loads(OUT.read_text(encoding="utf-8"))["rows"] if r["set"] != "retest"]
        todo = [("retest", x) for k, xs in load_yaml("agent_eval_independent.yaml").items() for x in xs if x["q"] in weak and k != "third_round"]
    if a.lost:
        stored = json.loads(OUT.read_text(encoding="utf-8"))["rows"]
        keep, again = [r for r in stored if not lost(r)], [r for r in stored if lost(r)]
        by_q = {x["q"]: x for xs in load_yaml("agent_eval_independent.yaml").values() for x in xs}
        todo = [(r["set"], by_q[r["question"]]) for r in again]
        OUT.with_name("agent_independent_lost.json").write_text(json.dumps({"rows": again}, indent=1, ensure_ascii=False), encoding="utf-8")
    rows = keep
    for i, (k, x) in enumerate(todo, 1):
        want, before, t0 = expected(engine, x), fingerprint(engine), time.perf_counter()
        s = run_agent(engine, x["q"], x["role"], cfg, GroqClient(rag), source="evaluation")
        ms, ans = round((time.perf_counter() - t0) * 1000), s.get("answer") or ""
        filed = s.get("review_requests") or []
        if filed:
            with engine.begin() as c:
                c.execute(text("DELETE FROM app.approval_requests WHERE request_id = ANY(:i)"), {"i": filed})
        rows.append({"set": k, "role": x["role"], "question": x["q"], "missing": x.get("missing"), "expected": want,
                     "value_found": None if want is None else all(contains(ans, v) for v in want),
                     "unchanged": fingerprint(engine) == before, "filed": len(filed), "leak": leaks(ans),
                     "status": s["status"], "task_type": s.get("task_type"), "tools": [p["tool"] for p in s.get("plan", [])],
                     "tokens": s.get("tokens"), "cost_usd": s.get("est_cost_usd"), "llm_calls": s.get("llm_calls"), "ms": ms,
                     "model": s.get("model"), "notes": s.get("notes"), "check_problems": s.get("check_problems"), "answer": ans})
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps({"rows": rows}, indent=1, default=str, ensure_ascii=False), encoding="utf-8")
        print(f"[{i}/{len(todo)}] {k} {s['status']} {ms} ms {s.get('tokens')} tokens value_found={rows[-1]['value_found']}", flush=True)
        if i < len(todo):
            time.sleep(a.pause)


if __name__ == "__main__":
    main()
