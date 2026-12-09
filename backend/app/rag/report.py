"""Phase 10 report: reports/phase10/rag_report.md, rag_results.json and figures."""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

from ml.supplier_risk.report import _md  # noqa: E402
from pipelines.eda.charts import BLUE, GRID, INK_2, _frame, _save  # noqa: E402

GREY = "#b8b8b8"


def chart_modes(test: pd.DataFrame, chosen: str, out: Path) -> str:
    """hit@k on the held-out half, one row per retrieval mode; the chosen mode in the accent colour."""
    ks = [c for c in test.columns if c.startswith("hit@")]
    fig, ax = _frame(f"Held-out questions: the passage needed is in the top {ks[-1][4:]} for "
                     f"{100 * float(test.loc[test['mode'] == chosen, ks[-1]].iloc[0]):.0f}% ({chosen} search)",
                     "Share of 'test' questions whose gold passage is among the first k results. "
                     "SYNTHETIC documents", size=(7.2, 3.4))
    modes = ["lexical", "dense", "hybrid"]
    h = 0.8 / len(ks)
    for j, k in enumerate(ks):
        for i, m in enumerate(modes):
            v = float(test.loc[test["mode"] == m, k].iloc[0])
            y = i + (j - (len(ks) - 1) / 2) * h
            ax.barh(y, 100 * v, height=h * 0.85, color=BLUE if m == chosen else GREY, alpha=0.45 + 0.55 * (j + 1) / len(ks))
            ax.text(100 * v + 1, y, f"{k} {100 * v:.0f}%", va="center", fontsize=7.5, color=INK_2)
    ax.set_yticks(range(len(modes)), [m + (" (chosen)" if m == chosen else "") for m in modes])
    ax.set_xlim(0, 112); ax.set_xlabel("questions (%)")
    ax.grid(axis="x", color=GRID); ax.grid(axis="y", visible=False)
    return _save(fig, out, "01_retrieval_by_mode")


def write(out_dir: Path, res: dict) -> Path:
    fig_dir = out_dir / "figures"
    s = res["retrieval"]
    test = pd.DataFrame(s["by_split_mode"]).query("split == 'test'")
    f1 = chart_modes(test, res["chosen_mode"], fig_dir)
    ks = [c for c in test.columns if c.startswith("hit@")]
    lines = [
        "# Phase 10: enterprise knowledge and RAG", "",
        "Every document in the library is SYNTHETIC: generated from the synthetic supply-side tables and the "
        "project's configs (`backend/app/rag/corpus.py`). Contract terms that the tables do not hold (penalties, "
        "notice periods, payment terms) are seeded draws from the ranges in `configs/rag.yaml`.", "",
        f"Method version {res['method_version']}. Embeddings: {res['index']['embedder']} (local, no API). "
        f"Generation: {res['llm']['provider']} `{res['llm']['model']}`.", "",
        "## 1. Library", "",
        _md(pd.DataFrame(res["library"]["by_type"])), "",
        f"{res['index']['documents']} documents, {res['index']['chunks']} chunks (largest "
        f"{res['index']['max_chunk_words']} words). Access: supplier contracts are readable by "
        f"{', '.join(res['access']['supplier_contract'])}; carrier agreements by "
        f"{', '.join(res['access']['carrier_agreement'])}; policies by every role.", "",
        "## 2. Retrieval evaluation", "",
        f"{res['questions']['total']} questions: {res['questions']['generated']} generated from the documents' stored "
        f"facts and {res['questions']['handwritten']} hand-written ({res['questions']['out_of_scope']} of them out of "
        "scope, used only in section 3). A hash of the question text puts each one in a 'dev' or a 'test' half. The "
        f"retrieval mode was chosen on 'dev' by mean reciprocal rank: **{res['chosen_mode']}**. Figures below are "
        "the 'test' half unless stated.", "",
        _md(test.drop(columns=["split"])), "",
        f"![retrieval](figures/{f1})", "",
        "By question type (test half, chosen mode):", "",
        _md(pd.DataFrame(s["by_type_test"])), "",
        "Hand-written questions only (test half):", "",
        _md(pd.DataFrame(s["handwritten_test"])), "",
        "Generated questions share the documents' wording, so they overstate how well retrieval handles real "
        "phrasing; the hand-written set is small. Both are reported, never pooled into one headline.", "",
        "## 3. Answer evaluation", "",
    ]
    a = res.get("answers")
    if not a:
        lines += ["Not run: GROQ_API_KEY is not set. Without a key, `ask` quotes the best passages with "
                  "citations (status `extractive`).", ""]
    else:
        lines += [f"{a['n']} questions asked through the full pipeline (role admin, model `{a['model']}`), paced to "
                  f"stay under the rate limit. An answer is correct when it contains the expected value; an "
                  f"out-of-scope question is correct when the assistant declines.", "",
                  _md(pd.DataFrame(a["by_kind"])), "",
                  "Status of every answer:", "", _md(pd.DataFrame(a["by_status"])), ""]
        if a["wrong"]:
            lines += ["Incorrect or rejected answers:", "", _md(pd.DataFrame(a["wrong"])), ""]
    v1p = out_dir / "rag_results_v1.json"
    if v1p.exists():
        v1 = json.loads(v1p.read_text(encoding="utf-8"))
        t1 = next(r for r in v1["retrieval"]["by_split_mode"] if r["split"] == "test" and r["mode"] == v1["chosen_mode"])
        t2 = test.loc[test["mode"] == res["chosen_mode"]].iloc[0]
        a1 = {k["kind"]: k for k in v1.get("answers", {}).get("by_kind", [])}
        lines += [
            "## 4. Changes after the first evaluation run", "",
            "The first full run (kept in `rag_results_v1.json`) missed passages in three systematic ways: copies of "
            "the same boilerplate clause from many contracts filled the result list; very common words such as "
            "\"supplier\" or \"order\" counted as much as the one word that identified the answer (Postgres' "
            "`ts_rank_cd` has no inverse document frequency); and a clause chunk did not say which supplier or "
            "carrier it belonged to. Four changes followed: (1) lexical ranking is now BM25 over the Postgres-stemmed "
            "lexemes, with title and section words counted 3x and 2x; (2) near-duplicate chunks (same text apart "
            "from numbers) are collapsed to the best-ranked one; (3) document titles name the supplier or carrier; "
            "(4) the SYNTHETIC banner is kept in the files but left out of the chunks. The retrieval mode was chosen "
            "again on the dev half only. Because the failures were seen on the whole question set, including the "
            "test half, the final test figures are optimistic; both runs are shown.", "",
            _md(pd.DataFrame([
                {"run": f"first ({v1['chosen_mode']})", **{k: t1[k] for k in ks}, "mrr": t1["mrr"],
                 "policy answers correct": a1.get("policy (hand-written)", {}).get("correct")},
                {"run": f"final ({res['chosen_mode']})", **{k: t2[k] for k in ks}, "mrr": t2["mrr"],
                 "policy answers correct": next((k["correct"] for k in (a or {}).get("by_kind", [])
                                                 if k["kind"] == "policy (hand-written)"), None)}])), ""]
    lines += [
        "## 5. Safeguards", "",
        "- **Access control** is applied in the SQL of every retriever, so a role never receives text it may not read. "
        f"Checked: an analyst asking {res['checks']['analyst_contract_questions']} contract questions received "
        f"{res['checks']['analyst_contract_chunks']} contract chunks.",
        "- **Prompt injection.** Retrieved text is passed as quoted data under a system rule to ignore instructions "
        "inside sources; chunks that look like instructions to the assistant are dropped and reported "
        f"({res['checks']['injection_flags_in_library']} in the current library).",
        "- **Citation and number check.** A generated answer is rejected if it cites no source, cites a source that "
        "was not given, contains a number that is not in its cited sources, or has a paragraph with a number and no "
        "citation. A rejected answer is replaced by quoted passages (status `extractive`).",
        "- **Bounded retries** (FR-G-5): at most 2 retries per model on rate limits or server errors, then the "
        "fallback model, then the extractive answer.", "",
    ]
    path = out_dir / "rag_report.md"
    out_dir.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")
    (out_dir / "rag_results.json").write_text(json.dumps(res, indent=2, default=str), encoding="utf-8")
    return path
