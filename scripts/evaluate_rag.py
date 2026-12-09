"""Phase 10: evaluate retrieval (and, with GROQ_API_KEY, generated answers) and write reports/phase10.

Usage (from the repo root, venv active):
    python scripts/build_knowledge_base.py
    python scripts/evaluate_rag.py                 # retrieval only: about 20 s
    python scripts/evaluate_rag.py --answers 32    # also ask Groq 32 sampled + all out-of-scope questions
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402
from sqlalchemy import text  # noqa: E402

from backend.app.database.session import get_engine  # noqa: E402
from backend.app.rag import evaluate as E  # noqa: E402
from backend.app.rag import report  # noqa: E402
from backend.app.rag.answer import looks_like_injection  # noqa: E402
from backend.app.rag.corpus import load_yaml  # noqa: E402
from backend.app.rag.index import load_embedder  # noqa: E402
from backend.app.rag.retrieve import search  # noqa: E402


def recs(df: pd.DataFrame) -> list[dict]:
    return df.to_dict(orient="records")


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--answers", type=int, default=0, help="generated questions to ask the LLM (0 = skip)")
    p.add_argument("--pause", type=float, default=12.0, help="seconds between LLM questions (rate limit)")
    args = p.parse_args()
    t0 = time.time()
    cfg, engine = load_yaml("rag.yaml"), get_engine()
    emb = load_embedder(cfg)
    q = E.all_questions(engine, cfg)
    r = E.retrieval(engine, cfg, emb, q)
    by = E.summarize(r, cfg, ["split", "mode"])
    dev = by[by["split"] == "dev"].sort_values(["mrr", "hit@6"], ascending=False)
    chosen = dev.iloc[0]["mode"]
    if chosen != cfg["retrieval"]["mode"]:
        print(f"WARNING: configs/rag.yaml uses '{cfg['retrieval']['mode']}' but '{chosen}' is best on the dev half")
    rt = r[(r["split"] == "test") & (r["mode"] == chosen)]

    with engine.connect() as c:
        lib = pd.read_sql(text("""SELECT d.doc_type, count(DISTINCT d.doc_id) AS documents, count(*) AS chunks,
                                         round(avg(c.n_words)) AS mean_words
                                  FROM rag.documents d JOIN rag.chunks c USING (doc_id) GROUP BY 1 ORDER BY 1"""), c)
        all_chunks = pd.read_sql(text("SELECT content FROM rag.chunks"), c)
        n_docs = c.execute(text("SELECT count(*) FROM rag.documents")).scalar_one()
        max_words = c.execute(text("SELECT max(n_words) FROM rag.chunks")).scalar_one()
        embedder = c.execute(text("SELECT min(embedder) FROM rag.chunks")).scalar_one()

    contract_q = q[q["qtype"].str.startswith("contract_")]
    leaked = 0
    for x in contract_q["question"]:
        leaked += sum(h.doc_type == "supplier_contract" for h in search(engine, x, "analyst", cfg, emb))

    res = {
        "method_version": cfg["method_version"],
        "chosen_mode": chosen,
        "config_mode": cfg["retrieval"]["mode"],
        "llm": {"provider": cfg["llm"]["provider"], "model": cfg["llm"]["model"]},
        "access": cfg["access"],
        "index": {"documents": int(n_docs), "chunks": int(len(all_chunks)), "max_chunk_words": int(max_words),
                  "embedder": embedder},
        "library": {"by_type": recs(lib)},
        "questions": {"total": len(q), "generated": int((q["source"] == "generated").sum()),
                      "handwritten": int((q["source"] == "handwritten").sum()),
                      "out_of_scope": int((q["qtype"] == "out_of_scope").sum()),
                      "dev": int((q["split"] == "dev").sum()), "test": int((q["split"] == "test").sum())},
        "retrieval": {"by_split_mode": recs(by),
                      "by_type_test": recs(E.summarize(rt, cfg, ["qtype"])),
                      "handwritten_test": recs(E.summarize(r[(r["split"] == "test") & (r["source"] == "handwritten")],
                                                           cfg, ["mode"])),
                      "per_question": recs(r)},
        "checks": {"analyst_contract_questions": int(len(contract_q)), "analyst_contract_chunks": int(leaked),
                   "injection_flags_in_library": int(sum(looks_like_injection(x) for x in all_chunks["content"]))},
    }
    if args.answers:
        a = E.answers(engine, cfg, emb, q, args.answers, args.pause)
        if len(a):
            a["kind"] = a["qtype"].map(lambda t: "out of scope" if t == "out_of_scope"
                                       else "policy (hand-written)" if t == "policy" else "contract/carrier (generated)")
            res["answers"] = {
                "n": int(len(a)), "model": ", ".join(sorted(set(a["model"].dropna()))) or cfg["llm"]["model"],
                "by_kind": recs(a.groupby("kind").agg(n=("correct", "size"), correct=("correct", "mean"),
                                                      median_latency_ms=("latency_ms", "median"))
                                .round(3).reset_index()),
                "by_status": recs(a.groupby("status").size().rename("n").reset_index()),
                "wrong": recs(a.loc[~a["correct"], ["qtype", "question", "expected", "status", "flags"]]),
                "per_question": recs(a),
            }
    path = report.write(ROOT / "reports" / "phase10", res)
    t = by[(by["split"] == "test") & (by["mode"] == chosen)].iloc[0]
    print(f"retrieval ({chosen}, test half): hit@1 {t['hit@1']:.3f}, hit@6 {t['hit@6']:.3f}, MRR {t['mrr']:.3f}")
    print(f"access check: {leaked} contract chunks returned to an analyst over {len(contract_q)} questions")
    if "answers" in res:
        for k in res["answers"]["by_kind"]:
            print(f"answers, {k['kind']}: {k['correct']:.0%} correct of {k['n']}")
    print(f"report {path} ({time.time() - t0:.0f} s)")


if __name__ == "__main__":
    main()
