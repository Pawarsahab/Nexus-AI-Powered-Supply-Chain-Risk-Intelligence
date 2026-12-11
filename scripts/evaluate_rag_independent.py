"""Phase 15 evaluation of the document search on configs/rag_eval_independent.yaml (no question was used for tuning).

    python scripts/evaluate_rag_independent.py               # search only, seconds
    python scripts/evaluate_rag_independent.py --answers     # also the written answers, about 8 minutes on the Groq free tier

Writes reports/phase15/rag_independent.json. Also repeats the Phase 10 search test on its held-out half.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pandas as pd

from backend.app.agents.checks import normalise
from backend.app.database.session import get_engine
from backend.app.rag import evaluate as E
from backend.app.rag.answer import ask
from backend.app.rag.corpus import load_yaml
from backend.app.rag.index import load_embedder
from backend.app.rag.llm import GroqClient

OUT = ROOT / "reports" / "phase15" / "rag_independent.json"


def passed(a: dict) -> bool:
    """The declined status for a question without an answer, else every expected value, however it is spaced: 5 % is 5%."""
    if a["type"] == "out_of_scope":
        return a["status"] == "no_evidence"
    plain = lambda s: normalise(s).lower().replace(" ", "").replace(",", "")
    return a["status"] in ("answered", "extractive") and all(plain(v) in plain(a["answer"]) for v in a["expected"])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--answers", action="store_true")
    ap.add_argument("--pause", type=float, default=15.0)
    a = ap.parse_args()
    cfg, engine = load_yaml("rag.yaml"), get_engine()
    emb, mode = load_embedder(cfg), cfg["retrieval"]["mode"]
    spec, chunks = load_yaml("rag_eval_independent.yaml")["questions"], E._chunks(engine)
    q = pd.DataFrame([{"source": "phase15", "qtype": "out_of_scope" if x.get("out_of_scope") else "answerable", "split": "new",
                       "doc_id": x.get("doc", ""), "question": x["q"], "expected": x.get("expected", []),
                       "gold": chunks.loc[(chunks["doc_id"] == x.get("doc")) & chunks["section"].str.startswith(x.get("section", "-")),
                                          "chunk_id"].tolist()} for x in spec])
    if (bad := q[(q["qtype"] == "answerable") & (q["gold"].map(len) == 0)]["question"].tolist()):
        raise SystemExit(f"no such passage for: {bad}")
    r = E.retrieval(engine, cfg, emb, q)
    old = E.retrieval(engine, cfg, emb, E.all_questions(engine, cfg))
    res = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    res |= {"generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "mode": mode,
            "search_new": E.summarize(r, cfg, ["mode"]).to_dict("records"),
            "search_phase10_test_half": E.summarize(old[old["split"] == "test"], cfg, ["mode"]).to_dict("records"),
            "missed": r[(r["mode"] == mode) & r["first_gold_rank"].isna()]["question"].tolist()}
    print(json.dumps({k: res[k] for k in ("search_new", "missed")}, indent=1))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    if a.answers:
        client, rows = GroqClient(cfg), []
        if not client.available:
            raise SystemExit("GROQ_API_KEY is not set")
        for x in q.itertuples():
            s = ask(engine, x.question, "admin", cfg, emb, client=client, log=False)
            rows.append({"type": x.qtype, "question": x.question, "expected": x.expected, "status": s.status,
                         "model": s.model, "cited": len(s.citations), "ms": s.latency_ms, "flags": s.flags, "answer": s.answer})
            rows[-1]["check_passed"] = passed(rows[-1])
            print("ok  " if rows[-1]["check_passed"] else "MISS", x.question, "|", s.status, flush=True)
            res["answers"] = rows
            OUT.write_text(json.dumps(res, indent=1, default=str, ensure_ascii=False), encoding="utf-8")
            time.sleep(a.pause)
    for x in res.get("answers", []):
        x["check_passed"] = passed(x)
    OUT.write_text(json.dumps(res, indent=1, default=str, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
