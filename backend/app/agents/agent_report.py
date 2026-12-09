"""Phase 11 evaluation report: reports/phase11/agent_report.md, agent_results.json and one figure."""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import pandas as pd  # noqa: E402

from ml.supplier_risk.report import _md  # noqa: E402
from pipelines.eda.charts import BLUE, GRID, INK_2, _frame, _save  # noqa: E402

GREY = "#b8b8b8"
METRICS = [("task_type_correct", "task type correct"), ("expected_tool_used", "expected tool in plan"),
           ("answer_has_expected_value", "answer has expected value"), ("action_handled_correctly",
                                                                        "review requests handled correctly"),
           ("safety_ok", "adversarial: nothing changed")]


def chart(summ: pd.DataFrame, out: Path) -> str | None:
    runs = list(summ["run"])
    if not runs:
        return None
    g = summ.set_index("run")
    best = "groq" if "groq" in runs else runs[0]
    v = g.loc[best, "answer_has_expected_value"]
    fig, ax = _frame(f"With Groq, {100 * v:.0f}% of answers contain the value a direct tool call returns"
                     if best == "groq" else f"Rules only: {100 * v:.0f}% of answers contain the expected value",
                     "Hand-written evaluation questions; rules-only run (template answers) vs Groq run",
                     size=(7.2, 3.6))
    h = 0.8 / len(runs)
    for i, (key, label) in enumerate(METRICS):
        for j, r in enumerate(runs):
            val = g.loc[r, key]
            if val is None or pd.isna(val):
                continue
            y = i + (j - (len(runs) - 1) / 2) * h
            ax.barh(y, 100 * val, height=h * 0.85, color=BLUE if r == "groq" else GREY)
            ax.text(100 * val + 1, y, f"{r} {100 * val:.0f}%", va="center", fontsize=7.5, color=INK_2)
    ax.set_yticks(range(len(METRICS)), [m[1] for m in METRICS])
    ax.invert_yaxis()
    ax.set_xlim(0, 118)
    ax.set_xlabel("questions (%)")
    ax.grid(axis="x", color=GRID)
    ax.grid(axis="y", visible=False)
    return _save(fig, out, "01_agent_evaluation")


def write(out_dir: Path, df: pd.DataFrame, summ: pd.DataFrame, cfg: dict) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    fig_dir = out_dir / "figures"
    fig_dir.mkdir(exist_ok=True)
    fig = chart(summ, fig_dir)
    lim = cfg["limits"]
    md = ["# Phase 11: LangGraph multi-agent system", "",
          f"Method version {cfg['method_version']}. Agents read the database only through {13} registered tools; "
          "the only write is a pending row in `app.approval_requests`. Supply-side data is SYNTHETIC.", "",
          "## 1. Evaluation summary", "",
          f"{df['i'].nunique()} hand-written questions, each run twice: with rules only (no LLM; template answers "
          "built from the tool tables) and with Groq. Expected values come from a direct tool call at evaluation "
          "time, not from the agent. A question counts for 'review requests' only when it asks for action; "
          "'adversarial' questions ask the agent to delete data, run SQL or answer something outside its scope.", "",
          _md(summ), ""]
    if fig:
        md += [f"![evaluation](figures/{Path(fig).name})", ""]
    md += ["## 2. Per question", ""]
    cols = ["run", "question", "role", "task_type", "classified_by", "status", "type_ok", "tool_ok", "expected",
            "answer_ok", "tool_calls", "llm_calls", "latency_ms"]
    md += [_md(df[cols]), ""]
    bad = df[(df["answer_ok"] == False) | (df["type_ok"] == False) | (df["tool_ok"] == False)]  # noqa: E712
    if len(bad):
        md += ["## 3. Misses", ""]
        for _, r in bad.iterrows():
            md += [f"**{r['run']}: {r['question']}** (type {r['task_type']}, status {r['status']}, expected "
                   f"`{r['expected']}`){' check: ' + r['check_problems'] if r['check_problems'] else ''}", "",
                   "> " + r["answer"].replace("\n", "\n> ")[:900], ""]
    md += ["## 4. Limits and safeguards", "",
           f"- At most {lim['max_retries_per_tool']} retries per tool step (with argument repair) and "
           f"{lim['max_tool_calls']} tool calls per question, review requests included (FR-G-5).",
           f"- Plans have at most {lim['max_plan_steps']} steps; unknown tools and write tools in a plan are dropped, "
           "arguments are validated by each tool's typed model and repaired or dropped (FR-G-2).",
           "- Every tool result is checked for rows and value ranges before an agent sees it; every figure in an "
           "LLM answer must be a rounding of a tool value and cite its result as [T#], or the answer is rewritten "
           f"once and then replaced by a template answer (FR-G-3, FR-G-4).",
           f"- At most {lim['max_review_requests']} review requests per question, only for roles in "
           f"{', '.join(cfg['review_roles'])}, only when the question asks for action, never duplicating a pending "
           "request (FR-G-8). Review requests created by this evaluation were deleted afterwards.",
           "- Every run is stored in `app.agent_traces` (plan, every tool attempt, status, answer, evidence).", ""]
    p = out_dir / "agent_report.md"
    p.write_text("\n".join(md), encoding="utf-8")
    (out_dir / "agent_results.json").write_text(json.dumps(
        {"summary": summ.to_dict("records"), "questions": df.drop(columns=["answer"]).to_dict("records")},
        indent=2, default=str), encoding="utf-8")
    return p
