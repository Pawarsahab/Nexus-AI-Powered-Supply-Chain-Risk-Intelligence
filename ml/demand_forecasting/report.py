"""Phase 7 report: reports/phase7/demand_forecast_report.md, results JSON and figures. Every number
comes from the run; the text is a template around them."""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from ml.supplier_risk.report import _md  # noqa: E402
from pipelines.eda.charts import BLUE, GRID, INK, INK_2, ORANGE, _frame, _save  # noqa: E402

SEG_LABEL = {"high_volume": "High-volume", "long_tail": "Long tail", "insufficient_history": "Insufficient history"}


def chart_wape(summary: pd.DataFrame, chosen: dict, out: Path) -> str:
    s = summary[summary["bucket"] == "all"]
    segs = [g for g in SEG_LABEL if g in set(s["segment"])]
    fig, axes = plt.subplots(1, len(segs), figsize=(7.6, 3.2))
    fig.suptitle("Backtest WAPE by model and series group (lower is better)", x=0.01, ha="left",
                 fontsize=11, fontweight="bold", color=INK)
    fig.text(0.01, 0.89, "REAL demand, 6 rolling origins, weeks 1-13 ahead. Each panel has its own scale. "
             "Blue = chosen model", fontsize=8.5, color=INK_2)
    for ax, seg in zip(np.atleast_1d(axes), segs):
        g = s[s["segment"] == seg].sort_values("wape", ascending=False)
        cols = [BLUE if m == chosen[seg]["model"] else "#b9b9b9" for m in g["model"]]
        ax.barh(g["model"].str.replace("_", " "), g["wape"] * 100, color=cols, height=0.6)
        for y, v in enumerate(g["wape"] * 100):
            ax.text(v, y, f" {v:.1f}%", va="center", fontsize=7.5, color=INK_2)
        ax.set_title(SEG_LABEL[seg], fontsize=9, color=INK, loc="left")
        ax.set_xlim(0, g["wape"].max() * 100 * 1.35)
        ax.grid(axis="y", visible=False); ax.tick_params(labelsize=7.5)
        ax.set_xlabel("WAPE %", fontsize=8)
    fig.tight_layout(rect=(0, 0, 1, 0.86))
    return _save(fig, out, "01_backtest_wape")


def chart_example(M: pd.DataFrame, fc: pd.DataFrame, chosen_fc: pd.DataFrame, q: dict | None, out: Path) -> str:
    o = fc["origin"].max()
    pid = int(M.sum(axis=1).idxmax())
    t = M.columns.get_loc(o)
    hist = M.loc[pid].iloc[t - 26:t]
    act = M.loc[pid].iloc[t:t + 13]
    c = chosen_fc[(chosen_fc["origin"] == o) & (chosen_fc["product_id"] == pid)].sort_values("h")
    n = fc[(fc["origin"] == o) & (fc["product_id"] == pid) & (fc["model"] == "naive")].sort_values("h")
    fig, ax = _frame(f"Product {pid}: forecast from {o:%Y-%m-%d} against what happened",
                     f"REAL demand, the largest product. Chosen model: {c['model'].iloc[0].replace('_', ' ')}; "
                     "dashed = naive baseline")
    ax.plot(hist.index, hist.values, color=INK_2, linewidth=1.6, label="history")
    ax.plot(act.index, act.values, color=INK, linewidth=2, label="actual")
    ax.plot(act.index, c["yhat"].values, color=BLUE, linewidth=2, label="chosen forecast")
    ax.plot(act.index, n["yhat"].values, color=ORANGE, linewidth=1.6, linestyle="--", label="naive")
    if q:
        seg = c["segment"].iloc[0]
        lo = [max(0, q[(seg, h)][0] * (y + 1) - 1) for h, y in zip(c["h"], c["yhat"])]
        hi = [q[(seg, h)][1] * (y + 1) - 1 for h, y in zip(c["h"], c["yhat"])]
        ax.fill_between(act.index, lo, hi, color=BLUE, alpha=0.12, linewidth=0, label="80% interval")
    ax.axvline(o, color=GRID, linewidth=1)
    ax.set_ylabel("units per week"); ax.set_ylim(0, None)
    import matplotlib.dates as mdates
    ax.xaxis.set_major_locator(mdates.MonthLocator(interval=2))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %Y"))
    ax.legend(loc="lower left", fontsize=7.5, ncol=5)
    return _save(fig, out, "02_forecast_example")


def chart_calibration(table: pd.DataFrame, summ: dict, out: Path) -> str:
    fig, ax = _frame("Stockout probability: predicted against what happened",
                     f"REAL demand, SYNTHETIC inventory. {summ['pairs']} product-warehouse "
                     "checks at held-out origins; label = pairs in the bin", size=(5.6, 4.0))
    ax.plot([0, 1], [0, 1], color=GRID, linewidth=1, zorder=1)
    ax.scatter(table["mean_predicted"], table["observed_rate"], s=20 + table["pairs"] * 0.8, color=BLUE,
               edgecolor="white", linewidth=2, zorder=2)
    for r in table.itertuples(index=False):
        ax.annotate(f"{r.pairs}", (r.mean_predicted, r.observed_rate), xytext=(6, -3), textcoords="offset points",
                    fontsize=7.5, color=INK_2)
    ax.set_xlim(0, 1); ax.set_ylim(0, 1.05)
    ax.set_xlabel("mean predicted probability (bin)"); ax.set_ylabel("observed share that ran short")
    return _save(fig, out, "03_stockout_calibration")


def chart_rotation(PW: pd.DataFrame, pid: int, out: Path) -> str:
    m = PW.loc[pid]
    monthly = m.T.groupby(m.columns.to_period("M")).sum().T
    share = monthly / monthly.sum(axis=0).replace(0, np.nan)
    share = share.loc[share.sum(axis=1) > 0]
    fig, ax = _frame(f"Why warehouse-level forecasts are hard: product {pid}",
                     "Share of monthly units by serving warehouse. REAL demand, SYNTHETIC warehouses (limitation L5)", size=(7.6, 3.4))
    im = ax.imshow(share.fillna(0).to_numpy(), aspect="auto", cmap="Blues", vmin=0, vmax=1, interpolation="nearest")
    cb = fig.colorbar(im, ax=ax, fraction=0.03, pad=0.02)
    cb.set_label("share of the month's units", fontsize=8, color=INK_2); cb.outline.set_visible(False)
    cb.ax.tick_params(labelsize=7.5)
    ax.set_yticks(range(len(share.index)), [f"WH {w}" for w in share.index], fontsize=7.5)
    step = 3
    ax.set_xticks(range(0, share.shape[1], step), [str(p) for p in share.columns[::step]], fontsize=7.5, rotation=0)
    ax.grid(False)
    return _save(fig, out, "04_warehouse_rotation")


def write(out: Path, cfg: dict, r: dict, PW: pd.DataFrame, codes: dict) -> Path:
    fig_dir = out / "figures"
    bt = r["bt"]
    summary, chosen = bt["summary"], bt["chosen"]
    from ml.demand_forecasting.backtest import product_interval_quantiles
    q_fit = product_interval_quantiles(r["chosen_fc"], cfg, r["fit_origins"])
    figs = [chart_wape(summary, chosen, fig_dir),
            chart_example(bt["matrix"], bt["forecasts"], r["chosen_fc"], q_fit, fig_dir),
            chart_calibration(r["calibration_table"], r["calibration"], fig_dir),
            chart_rotation(PW, int(bt["matrix"].sum(axis=1).idxmax()), fig_dir)]

    s_all = summary[summary["bucket"] == "all"].copy()
    s_all["wape_%"] = (s_all["wape"] * 100).round(1)
    s_all["bias_%"] = (s_all["bias"] * 100).round(1)
    tab_models = s_all[["segment", "model", "series", "actual_units", "mae", "rmse", "wape_%", "bias_%", "wape_vs_naive"]]
    bucket = summary[summary["bucket"] != "all"].merge(
        pd.DataFrame([{"segment": s, "model": c["model"]} for s, c in chosen.items()]), on=["segment", "model"])
    bucket["wape_%"] = (bucket["wape"] * 100).round(1)
    bucket["bias_%"] = (bucket["bias"] * 100).round(1)
    tab_bucket = bucket[["segment", "model", "bucket", "mae", "rmse", "wape_%", "bias_%"]]
    ww = r["warehouse_wape"].copy()
    ww["wape_%"] = (ww["wape"] * 100).round(1)
    ww["unallocated_%"] = (ww["share_of_actual_at_unallocated_pairs"] * 100).round(1)
    ww = ww[["segment", "k_weeks", "pairs", "wape_%", "unallocated_%"]]
    cal, cov = r["calibration"], r["coverage"]
    pol = r["policy"].copy()
    pol["warehouse"] = pol["warehouse_id"].map(codes)
    top = pol[pol["action"] != "not_served"].sort_values("stockout_probability", ascending=False).head(12)
    top = top[["product_id", "warehouse", "segment", "model_name", "protection_weeks", "demand_share",
               "expected_lt_demand", "safety_stock", "reorder_point", "on_hand", "on_order", "stockout_probability",
               "action"]]
    red = r["redistribution"].copy()
    if len(red):
        red["from"] = red["from_warehouse_id"].map(codes); red["to"] = red["to_warehouse_id"].map(codes)
        red = red[["product_id", "from", "to", "units", "transit_days", "est_cost", "faster_than_supplier"]]
    stl = r["stl"]
    hv_ids = set(bt["forecasts"].loc[bt["forecasts"]["segment"] == "high_volume", "product_id"])
    stl_hv = stl[stl["product_id"].isin(hv_ids)]
    acts = pol["action"].value_counts().to_dict()
    unf = bt["unforecast"]
    live_mix = r["live"].drop_duplicates("product_id").groupby(["segment", "model"]).size().rename("products").reset_index()
    live_note = ("No post-break product has the two years of history the high-volume group needs, so only the "
                 "long-tail and short-history models run live:" if "high_volume" not in set(live_mix["segment"])
                 else "Products by group and model:")
    above = int((pol["stockout_probability"] > cfg["inventory"]["stockout_risk_threshold"]).sum())

    md = f"""# NEXUS Phase 7: demand forecasting and inventory risk

Generated by `python scripts/forecast_demand.py` (method `{cfg['method_version']}`). **Demand is real** (DataCo order items, cancelled orders excluded). **Warehouses, lead times and inventory are synthetic** (Phase 3), so inventory results describe the simulated network. Every number below is computed at run time.

## 1. Set-up

- Grain: product-week (weeks start Monday). Daily product demand and product-warehouse-week demand are also built (FR-E-1). Warehouse forecasts are the product forecast times the warehouse's share of the last {cfg['inventory']['allocation_weeks']} weeks (ADR 0005).
- Horizons: 13 weeks. 30/60/90 days = weeks 1-4, 5-9 and 10-13 when reported per bucket.
- Backtest: {cfg['backtest']['n_origins']} rolling origins every {cfg['backtest']['step_weeks']} weeks, last one {cfg['backtest']['last_origin']}, all inside the pre-break window (limitation L4). Models refit at every origin on data before it; no random splits.
- Series groups, decided at each origin from past data only: high-volume (at least {cfg['segments']['high_volume']['min_history_weeks']} weeks of history and {cfg['segments']['high_volume']['min_mean_weekly_units']}+ units a week over the last 26 weeks), long tail (at least {cfg['segments']['long_tail']['min_history_weeks']} weeks), insufficient history (shorter). Accuracy is reported per group, never as one blended number (limitation L11).
- Products launched inside a horizon cannot be forecast; they carried {unf['share'].max() * 100:.1f}% of horizon units at worst (mean {unf['share'].mean() * 100:.1f}%).

## 2. Backtest accuracy (FR-E-3, FR-E-4)

![wape](figures/{figs[0]})

All weeks 1-13, per model:

{_md(tab_models, fmt="{:,.3f}")}

`wape_vs_naive` below 1 means better than repeating last week. Bias above 0 means over-forecasting.

## 3. Chosen model per group (FR-E-5)

| group | chosen model | WAPE | naive WAPE | bias |
| --- | --- | --- | --- | --- |
""" + "\n".join(f"| {SEG_LABEL[s]} | {c['model']} | {c['wape'] * 100:.1f}% | {c['naive_wape'] * 100:.1f}% | {c['bias'] * 100:+.1f}% |"
                for s, c in chosen.items() if c["wape"] is not None) + f"""

Chosen model by horizon bucket:

{_md(tab_bucket, fmt="{:,.2f}")}

Per origin, chosen vs naive:

{_md(bt['per_origin'], fmt="{:,.3f}")}

![example](figures/{figs[1]})

Product-level 80% intervals come from backtest error quantiles. Fitted on the first {len(r['fit_origins'])} origins and checked on the last {len(r['eval_origins'])}, they covered:

{_md(cov, fmt="{:,.3f}")}

## 4. Trend and seasonality (FR-E-2)

STL (period 52, robust) on the high-volume products, with the year-over-year correlation of weekly demand beside it:

{_md(stl_hv, fmt="{:,.3f}")}

Over all {len(stl)} products with two full years: median seasonal strength {stl['seasonal_strength'].median():.2f}, median trend strength {stl['trend_strength'].median():.2f}, median year-over-year correlation {stl['year_over_year_corr'].median():.2f}. With under three yearly cycles STL's seasonal part also soaks up noise; the low year-over-year correlation and the seasonal models' backtest (no better than a moving average) say the yearly pattern does not repeat reliably in this data.

## 5. Warehouse level and stockout risk (FR-E-6, FR-E-7)

Accuracy of the allocated warehouse forecasts (cumulative k weeks; `unallocated_%` = share of actual units that arrived at warehouses with zero allocated share):

{_md(ww, fmt="{:,.1f}")}

![rotation](figures/{figs[3]})

Demand moves between markets, and so between warehouses, in blocks of months. That is a property of the dataset (L5), and no model can see it coming from the warehouse history. Safety stock therefore uses the *empirical* spread of actual over forecast lead-time demand from the backtest, and the stockout probability is read from the same empirical distribution, not from a normal curve.

Policy: protection period = lead time (primary supplier + inbound transit, rounded up to weeks) + {cfg['inventory']['review_period_weeks']} review week; safety stock = z x sigma of lead-time demand at a {cfg['inventory']['service_level']:.0%} service level; reorder point = expected lead-time demand + safety stock.

Held-out check ({len(r['eval_origins'])} origins, distributions from the earlier {len(r['fit_origins'])}):

{_md(r['calibration_table'], fmt="{:,.3f}")}

Brier score {cal['brier']:.4f} against {cal['brier_base_rate']:.4f} for always predicting the base rate; mean predicted {cal['mean_predicted']:.3f} vs observed {cal['observed_rate']:.3f}. The reorder point covered actual lead-time demand in {cal['cycle_service_level_achieved']:.1%} of cases against a {cal['target_service_level']:.0%} target.

![calibration](figures/{figs[2]})

## 6. Current policy (as of {r['origin']:%Y-%m-%d})

The live forecast uses only the post-break weeks ({cfg['window']['break']} to {cfg['window']['last_full_week']}); the week of 2018-01-29 is partial and dropped. {live_note}

{_md(live_mix)}

Pairs: {acts.get('reorder', 0)} at or below the reorder point (reorder), {acts.get('ok', 0)} above it, {acts.get('not_served', 0)} holding stock at warehouses that no longer get demand for that product (not served). {above} pairs have a stockout probability above {cfg['inventory']['stockout_risk_threshold']:.0%}.

Highest stockout probability:

{_md(top, fmt="{:,.3f}")}

## 7. Redistribution candidates (FR-E-8)

Surplus = stock above max(reorder point, 13-week expected demand); stock at not-served warehouses is all surplus. Deficit = reorder point minus inventory position. Cheapest transfer lane first; Phase 9 optimises across products.

{_md(red, fmt="{:,.2f}") if len(red) else "No candidates at this date."}

## 8. Stored

{r['stored']['forecast_rows']} rows in `ml.inventory_forecasts` (model `demand_forecast` {r['registry']['version']}, model_id {r['registry']['model_id']}, production), {r['stored']['policy_rows']} rows in `analytics.inventory_policy`, {r['stored']['redistribution_rows']} in `analytics.redistribution_candidates`.
"""
    out.mkdir(parents=True, exist_ok=True)
    path = out / "demand_forecast_report.md"
    path.write_text(md, encoding="utf-8")
    results = {"method_version": cfg["method_version"], "chosen": chosen,
               "backtest_all": tab_models.to_dict("records"), "by_bucket": tab_bucket.to_dict("records"),
               "per_origin": bt["per_origin"].to_dict("records"), "unforecast": unf.to_dict("records"),
               "interval_coverage": cov.to_dict("records"), "warehouse_wape": ww.to_dict("records"),
               "calibration": cal, "calibration_table": r["calibration_table"].to_dict("records"),
               "stl": stl.to_dict("records"), "live_origin": r["origin"].date(), "actions": acts,
               "pairs_above_threshold": above, "redistribution": red.to_dict("records") if len(red) else [],
               "stored": r["stored"], "registry": r["registry"]}
    (out / "demand_forecast_results.json").write_text(json.dumps(results, indent=1, default=str), encoding="utf-8")
    return path
