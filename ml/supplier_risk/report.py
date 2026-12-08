"""Phase 6 report: reports/phase6/supplier_risk_report.md, results JSON and figures. Numbers come
from the scoring run; the text is a template around them."""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from pipelines.eda.charts import BLUE, GREEN, INK_2, ORANGE, YELLOW, _frame, _save  # noqa: E402


def _md(df: pd.DataFrame, index: bool = False, fmt: str = "{:,.3f}") -> str:
    d = df.reset_index() if index else df
    head = "| " + " | ".join(map(str, d.columns)) + " |\n| " + " | ".join("---" for _ in d.columns) + " |"
    rows = []
    for r in d.itertuples(index=False):
        cells = []
        for v in r:
            if isinstance(v, (float, np.floating)):
                cells.append("" if np.isnan(v) else fmt.format(v))
            else:
                cells.append(str(v))
        rows.append("| " + " | ".join(cells) + " |")
    return head + "\n" + "\n".join(rows)


def chart_components(last: pd.DataFrame, cfg: dict, out: Path) -> str:
    w = cfg["risk"]["weights"]
    tot = sum(w.values())
    t = last.sort_values("risk_score").copy()
    parts = {"unreliability": w["unreliability"] * (100 - t["reliability_score"]) / tot,
             "dependency": w["dependency"] * t["dependency_score"] / tot,
             "exposure": w["exposure"] * t["exposure_score"] / tot}
    fig, ax = _frame("Supplier risk score and what makes it up",
                     f"SYNTHETIC suppliers, latest scores (as of {t['as_of_date'].max():%Y-%m-%d}). "
                     "Weighted contributions sum to the risk score", size=(7.2, 7.0))
    left = np.zeros(len(t))
    for (name, v), col in zip(parts.items(), [BLUE, ORANGE, GREEN]):
        ax.barh(t["code"], v, left=left, height=0.65, color=col, label=name, edgecolor="white", linewidth=1)
        left += v.to_numpy()
    for y, (v, c) in enumerate(zip(t["risk_score"], t["risk_category"])):
        ax.text(v + 0.8, y, f"{v:.0f} {c}", va="center", fontsize=7.5, color=INK_2)
    for x, lbl in [(cfg["risk"]["categories"][k], k) for k in ("medium", "high", "critical")]:
        ax.axvline(x, color=INK_2, linestyle=":", linewidth=0.7)
    ax.set_xlim(0, 85); ax.set_xlabel("risk score (0-100)"); ax.grid(axis="y", visible=False)
    ax.tick_params(axis="y", labelsize=7.5)
    ax.legend(loc="lower right", fontsize=8)
    return _save(fig, out, "01_risk_components")


def chart_backtest(per_date: pd.DataFrame, out: Path) -> str:
    fig, ax = _frame("Backtest: does the score rank next quarter's late suppliers?",
                     "SYNTHETIC suppliers. Spearman correlation at each month between the score and the late rate "
                     "of POs due in the next 3 months", size=(7.2, 3.8))
    series = [("hidden_true_late_prob", "generator truth (upper bound)", YELLOW),
              ("unreliability", "unreliability (100 - reliability)", BLUE),
              ("naive_prev_late_rate", "naive: last 6 months' late rate", GREEN),
              ("risk_score", "risk score", ORANGE)]
    for col, lbl, c in series:
        ax.plot(per_date["as_of_date"], per_date[col], color=c, linewidth=1.8, label=lbl)
    ax.axhline(0, color=INK_2, linewidth=0.8)
    ax.set_ylim(-0.5, 1); ax.set_ylabel("Spearman rho")
    ax.legend(fontsize=7.5, ncol=2, loc="lower left")
    return _save(fig, out, "02_backtest_spearman")


def chart_tiers(tiers: pd.DataFrame, out: Path) -> str:
    fig, ax = _frame("Realised late rate in the next 3 months, by risk category",
                     "SYNTHETIC suppliers, pooled over all backtest months, weighted by purchase orders",
                     size=(7.2, 3.0))
    ax.bar(tiers.index, 100 * tiers["realised_late_rate"], width=0.55, color=BLUE)
    for x, v, n in zip(tiers.index, tiers["realised_late_rate"], tiers["future_pos"]):
        ax.text(x, 100 * v + 0.6, f"{100 * v:.1f}%  ({int(n):,} POs)", ha="center", fontsize=8, color=INK_2)
    ax.set_ylabel("late POs, %"); ax.set_ylim(0, max(35, 100 * tiers["realised_late_rate"].max() + 6))
    ax.grid(axis="x", visible=False)
    return _save(fig, out, "03_late_rate_by_category")


def chart_deterioration(hist: pd.DataFrame, episode: dict, code: str, out: Path) -> str:
    h = hist[hist["supplier_id"] == episode["supplier_id"]].sort_values("as_of_date")
    fig, ax = _frame(f"Deterioration check: {code}",
                     "SYNTHETIC. Line: on-time rate of the last 3 months at each month (when testable). "
                     "Shaded: generator's hidden deterioration window. Dots: flagged", size=(7.2, 3.4))
    ax.axvspan(pd.Timestamp(episode["start"]), pd.Timestamp(episode["end"]), color=ORANGE, alpha=0.12, linewidth=0)
    ax.plot(h["as_of_date"], 100 * h["recent_otd"], color=BLUE, linewidth=1.8)
    f = h[h["deteriorating"]]
    ax.plot(f["as_of_date"], 100 * f["recent_otd"], "o", color=BLUE, markersize=7, markeredgecolor="white",
            markeredgewidth=1.5)
    ax.set_ylim(0, 105); ax.set_ylabel("on-time POs, %")
    return _save(fig, out, f"04_deterioration_{code}")


def write(out_dir: Path, cfg: dict, hist: pd.DataFrame, bt: dict, tiers: pd.DataFrame, det: dict,
          compare: pd.DataFrame, alts: dict[int, pd.DataFrame], codes: dict[int, str], stored: int) -> Path:
    fig_dir = out_dir / "figures"
    last = hist[hist["as_of_date"] == hist["as_of_date"].max()]
    best_ep = min((e for e in det["episodes"] if e["detected"]), key=lambda e: e["days_to_detect"],
                  default=det["episodes"][0])
    figs = [chart_components(last, cfg, fig_dir), chart_backtest(bt["per_date"], fig_dir), chart_tiers(tiers, fig_dir),
            chart_deterioration(hist, best_ep, codes[best_ep["supplier_id"]], fig_dir)]
    s = bt["summary"]
    lab = bt["labels"]
    L = ["# NEXUS Phase 6: supplier risk intelligence\n",
         f"Generated by `python scripts/score_suppliers.py` (method `{cfg['method_version']}`). **All supplier data is "
         "synthetic** (Phase 3 generator), so these results describe the generator's suppliers, not real ones. "
         "Every number below is computed at run time.\n",
         f"{stored:,} scores were written to `analytics.supplier_risk_scores`: {hist['supplier_id'].nunique()} suppliers, "
         f"monthly from {hist['as_of_date'].min():%Y-%m-%d} to {hist['as_of_date'].max():%Y-%m-%d}. Each score uses only "
         f"purchase orders whose outcome was known before its date (look-back {cfg['window_months']} months).\n",
         "## 1. Method (weights from configs/supplier_risk.yaml)\n",
         "**Reliability (0-100, higher is better)** = 100 x weighted mean of KPI goodness, each KPI mapped linearly "
         "between a fixed worst and best value. Rates are shrunk towards the all-supplier rate with "
         f"{cfg['shrinkage_pseudo_count']} pseudo-observations.\n",
         _md(pd.DataFrame([{"KPI": k, "weight": v["weight"], "worst": v["worst"], "best": v["best"]}
                           for k, v in cfg["reliability"].items()]), fmt="{:g}") + "\n",
         "**Risk (0-100, higher is riskier)** = " + " + ".join(
             f"{v:g} x {k}" for k, v in cfg["risk"]["weights"].items()) +
         ", where unreliability = 100 - reliability, dependency = max(department spend share, share of the supplier's "
         "products it alone supplies) scaled to 100, exposure = mean of inbound lead time and the department's spend "
         "share from the supplier's country, scaled to 100. Categories: " + ", ".join(
             f"{k} >= {v}" for k, v in cfg["risk"]["categories"].items()) + ".\n",
         "## 2. Backtest (FR-C-5) and score labels (FR-C-8)\n",
         f"Spearman correlation between each score at month t and the late rate of POs due in the next "
         f"{cfg['backtest']['horizon_months']} months, for suppliers with at least {cfg['backtest']['min_future_pos']} "
         f"such POs; summary over non-overlapping quarters.\n",
         _md(pd.DataFrame([{"score": k, **v} for k, v in s.items()]), fmt="{:.4f}") + "\n",
         f"Labels: **reliability is {lab['reliability']}**, **risk is {lab['risk']}** (rule: mean Spearman >= "
         f"{cfg['label_rule']['min_mean_spearman']} with one-sided p <= {cfg['label_rule']['max_p_value']}).\n",
         f"Reading: the reliability part predicts next-quarter lateness about as well as the naive previous late "
         f"rate (mean rho {s['unreliability']['mean_spearman']:.2f} vs {s['naive_prev_late_rate']['mean_spearman']:.2f}); "
         f"the generator's hidden late probability reaches {s['hidden_true_late_prob']['mean_spearman']:.2f}, which is "
         f"the ceiling given random noise in a few POs per supplier. The full risk score ranks lateness less well "
         f"({s['risk_score']['mean_spearman']:.2f}) because dependency and exposure measure impact, not the chance of a "
         f"late delivery; it is therefore labelled heuristic unless its backtest passes.\n",
         f"![backtest](figures/{figs[1]})\n",
         _md(tiers, index=True, fmt="{:,.4f}") + "\n",
         f"![tiers](figures/{figs[2]})\n",
         "## 3. Latest scores\n",
         f"![components](figures/{figs[0]})\n",
         _md(last.sort_values("risk_score", ascending=False)[
             ["code", "department", "country", "known_pos", "otd", "mean_delay_days", "fill_rate", "defect_rate",
              "price_cv", "spend_share", "sole_source_share", "lead_time_days", "reliability_score",
              "dependency_score", "exposure_score", "risk_score", "risk_category", "deteriorating"]]) + "\n",
         "Cancellation rate is computed but always 0: the Phase 3 generator creates no cancelled purchase orders.\n",
         "## 4. Deterioration detection (FR-C-4)\n",
         f"One-sided two-proportion z-test of the last {cfg['deterioration']['recent_months']} months' OTD against the "
         f"{cfg['deterioration']['prior_months']} months before (alpha {cfg['deterioration']['alpha']}, drop >= "
         f"{cfg['deterioration']['min_drop']:.0%}, at least {cfg['deterioration']['min_recent_pos']} POs in each window). "
         f"Checked against the generator's hidden deterioration windows (3-month grace after each window):\n",
         _md(pd.DataFrame(det["episodes"]).assign(supplier=lambda d: d["supplier_id"].map(codes))
             .drop(columns=["supplier_id"]), fmt="{:g}") + "\n",
         f"{det['flags']} flags in total; {det['false_flags']} fall outside a hidden episode, out of "
         f"{det['tests_outside_episodes']} tests outside episodes (false-flag rate {det['false_flag_rate']:.1%}).\n",
         f"![deterioration](figures/{figs[3]})\n",
         "## 5. Comparison and alternatives (FR-C-6, FR-C-7)\n",
         "The four highest-risk suppliers side by side:\n",
         _md(compare.reset_index().astype(str)) + "\n"]
    for pid, a in alts.items():
        L.append(f"Alternative suppliers for product {pid}, ranked by risk, cost and lead time:\n")
        L.append(_md(a) + "\n")
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "supplier_risk_report.md"
    path.write_text("\n".join(L), encoding="utf-8")
    (out_dir / "supplier_risk_results.json").write_text(json.dumps({
        "method_version": cfg["method_version"], "stored_rows": stored, "summary": s, "labels": lab,
        "per_date": json.loads(bt["per_date"].to_json(orient="records", date_format="iso")),
        "tiers": json.loads(tiers.reset_index().to_json(orient="records")), "deterioration": det},
        indent=1, default=str), encoding="utf-8")
    return path
