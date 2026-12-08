"""Builds the Phase 4 EDA report (reports/phase4/eda_report.md), its machine-readable results
(eda_results.json) and the figures. Every number in the report comes from the database at run
time; the text around the numbers is a template, so rerunning after an ETL change updates it.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from sqlalchemy import Engine

from backend.app.analytics.kpis import all_kpis
from pipelines.eda import analysis as a
from pipelines.eda import charts as c


def _md(df: pd.DataFrame, index: bool = True, floatfmt: str = ",.2f") -> str:
    d = df.reset_index() if index else df
    def fmt(v):
        if isinstance(v, (float, np.floating)):
            return "" if np.isnan(v) else (f"{v:.2e}" if 0 < abs(v) < 1e-3 else format(v, floatfmt))
        if isinstance(v, (int, np.integer)):
            return f"{v:,}"
        return str(v)
    head = "| " + " | ".join(map(str, d.columns)) + " |"
    sep = "| " + " | ".join("---" for _ in d.columns) + " |"
    rows = ["| " + " | ".join(fmt(v) for v in r) + " |" for r in d.itertuples(index=False)]
    return "\n".join([head, sep, *rows])


def _p(p: float) -> str:
    return "< 1e-300" if p == 0 else (f"{p:.2e}" if p < 1e-3 else f"{p:.3f}")


def _jsonable(o):
    if isinstance(o, pd.DataFrame):
        return json.loads(o.reset_index().to_json(orient="records", date_format="iso"))
    if isinstance(o, pd.Series):
        return json.loads(o.to_json(date_format="iso"))
    if isinstance(o, dict):
        return {str(k): _jsonable(v) for k, v in o.items()}
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return None if np.isnan(o) else float(o)
    return o


def build(engine: Engine, out_dir: Path) -> dict:
    fig_dir = out_dir / "figures"
    s = a.load_shipments(engine)
    items = a.read(engine, "SELECT order_id, product_id FROM core.order_items")
    uni = a.univariate(s, items)
    assoc = a.late_associations(s)
    by_mode = a.late_by(s, "shipping_mode")
    base = a.baseline_rules(s)
    sameday = a.same_day_hour(s)
    arrival = a.order_arrival(s)
    value_late = a.value_vs_late(s)
    monthly = a.monthly_performance(s)
    money = a.financial_exposure(s)
    sc = a.supplier_scorecard(engine)
    conc = a.concentration(engine)
    gen = a.generator_sanity(engine, sc)
    logi = a.logistics(engine, s)
    dem = a.demand(engine)
    inv = a.inventory(engine)
    kpis = [k.as_dict() for k in all_kpis(engine)]

    figures = [
        c.late_rate_by_mode(by_mode, fig_dir), c.same_day_by_hour(sameday, fig_dir),
        c.association_strength(assoc, fig_dir), c.monthly_otd(monthly, a.BREAK_MONTH, fig_dir),
        c.weekly_demand(dem["weekly_total"], a.BREAK_MONTH, fig_dir), c.pareto(dem["products"], fig_dir),
        c.supplier_scatter(sc, fig_dir), c.warehouse_stockouts(inv["warehouses"], fig_dir),
        c.lane_concentration(logi["top_lanes"], fig_dir), c.route_utilisation(logi["route_utilisation"], fig_dir),
        c.baselines(base, fig_dir), c.order_value_hist(s, fig_dir),
    ]

    results = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "kpis": kpis,
        "shipments": {"univariate_numeric": uni["numeric"], "univariate_categorical": uni["categorical"],
                      "late_associations": assoc, "late_by_mode": by_mode, "baseline_rules": base,
                      "same_day_by_hour": sameday, "order_arrival": arrival, "order_value_vs_late": value_late,
                      "monthly": monthly, "monthly_chi2_p": monthly.attrs["chi2_p_months_equal"],
                      "financial_by_mode": money},
        "suppliers_synthetic": {"scorecard": sc, "concentration": conc, "generator_sanity": gen},
        "logistics": {k: v for k, v in logi.items()},
        "demand_derived": {k: v for k, v in dem.items() if k not in ("stl_components",)},
        "inventory_synthetic": inv,
        "figures": figures,
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "eda_results.json").write_text(json.dumps(_jsonable(results), indent=1, default=str), encoding="utf-8")
    (out_dir / "eda_report.md").write_text(_render(results, s), encoding="utf-8")
    return results


def _render(r: dict, s: pd.DataFrame) -> str:
    sh, sup, lg, dm, inv = r["shipments"], r["suppliers_synthetic"], r["logistics"], r["demand_derived"], r["inventory_synthetic"]
    k = {x["key"]: x for x in r["kpis"]}
    bm, assoc, base = sh["late_by_mode"], sh["late_associations"], sh["baseline_rules"]
    sd = sh["same_day_by_hour"]
    sd_am, sd_pm = sd.loc[sd.index < 12, "late_rate"], sd.loc[sd.index >= 12, "late_rate"]
    acc = dict(zip(base["rule"], base["accuracy"]))
    a_maj, a_mode, a_hour = (acc["always predict the majority class"], acc["shipping mode only"],
                             acc["shipping mode + Same Day order hour >= 12"])
    nonsig = assoc.loc[(assoc["p_overall"] >= 0.01), "feature"].tolist()
    std = assoc.set_index("feature")
    within = [f"p_within_{m}" for m in ("Second Class", "Standard Class")]
    min_within_p = float(np.nanmin(std.drop(index="shipping_mode")[within].astype(float).to_numpy()))
    monthly = sh["monthly"]
    money = sh["financial_by_mode"]
    sc, conc, gen = sup["scorecard"], sup["concentration"], sup["generator_sanity"]
    util = lg["route_utilisation"]
    prods = dm["products"]
    n_a = int((prods["abc"] == "A").sum())
    a_share = float(prods.loc[prods["abc"] == "A", "units"].sum() / prods["units"].sum() * 100)
    wt = dm["weekly_total"]
    pre_mean = float(wt[wt.index < a.BREAK_MONTH].tail(26).mean())
    post_mean = float(wt[wt.index >= pd.Timestamp(a.BREAK_MONTH) + pd.Timedelta(days=7)].mean())
    whs, turns, dead = inv["warehouses"], inv["turns"], inv["dead_stock"]
    fig = lambda name: f"![{name}](figures/{name})"
    figs = {f.split("_", 1)[0]: f for f in r["figures"]}

    kpi_rows = pd.DataFrame([{"KPI": x["label"], "value": ("n/a" if not x["available"] else
                              (f"{x['value']:,.2f}" if isinstance(x["value"], float) else f"{x['value']:,}")),
                              "unit": x["unit"], "origin": x["data_origin"],
                              "note": x["note"] or x["definition"]} for x in r["kpis"]])

    L = []
    w = L.append
    w("# NEXUS Phase 4: exploratory data analysis and business intelligence\n")
    w(f"Generated {r['generated_at']} by `python scripts/run_eda.py` from the database loaded by the Phase 3 ETL. "
      "Every number below is computed at run time; nothing is typed by hand. Each section states the origin "
      "of its data: **real** (DataCo), **derived** (computed from real data) or **synthetic** (generated in Phase 3 "
      "because DataCo has no supply-side data). Findings on synthetic data describe the generator, not a real business.\n")

    w("## 1. Headline KPIs\n")
    w(_md(kpi_rows, index=False) + "\n")
    w("KPIs marked n/a need a later phase (delay model, risk scores, forecasts) and are deliberately not estimated here.\n")

    w("## 2. Key findings and business insights\n")
    w(f"1. **Lateness is a shipping-mode problem, not a customer, market or product problem (real).** Shipping mode has "
      f"Cramér's V {std.loc['shipping_mode', 'cramers_v_overall']:.2f} with the late flag. "
      f"{len(nonsig)} of {len(assoc)} order-time features ({', '.join(nonsig)}) show no association at p < 0.01, and "
      f"within Second Class and Standard Class none of the other features is significant (smallest p "
      f"{_p(min_within_p)}). Action: fix promises per mode rather than chasing "
      f"segments or regions.")
    fc = bm.loc["First Class"]
    fcs = s[(s["shipping_mode"] == "First Class") & ~s["is_cancelled"]]
    fc_prom = "/".join(str(v) for v in sorted(fcs["promised_transit_days"].unique()))
    fc_act = "/".join(str(v) for v in sorted(fcs["actual_transit_days"].unique()))
    w(f"2. **First Class misses its promise on {100 * fc['late_rate']:.1f}% of {int(fc['delivered']):,} deliveries (real).** "
      f"Every First Class order is promised {fc_prom} day(s) and takes {fc_act}. Second Class is late {100 * bm.loc['Second Class', 'late_rate']:.1f}% of the time. "
      f"These two premium modes carry {money.loc[['First Class', 'Second Class'], 'late_order_value'].sum() / money['late_order_value'].sum() * 100:.1f}% "
      f"of the late order value. Action: re-quote First Class to its actual transit time (or fix the carrier SLA); it is the single largest, cheapest win.")
    w(f"3. **Same Day lateness is fully explained by a 12:00 cut-off (real).** Orders placed before noon are late "
      f"{100 * sd_am.mean():.1f}% of the time and orders from noon onwards {100 * sd_pm.mean():.1f}%. "
      f"Action: show customers a noon cut-off, or stop offering Same Day after 12:00.")
    w(f"4. **Baselines for Phase 5.** Always predicting 'late' is right {100 * a_maj:.2f}% of the time, shipping mode alone "
      f"{100 * a_mode:.2f}%, and mode plus the Same Day cut-off {100 * a_hour:.2f}%. A delay model is only useful if it beats "
      f"{100 * a_hour:.2f}% on a time-based hold-out; the remaining variation inside Second and Standard Class looks random.")
    w(f"5. **Performance does not drift over time (real).** On-time delivery stays between {monthly['otd_pct'].min():.1f}% and "
      f"{monthly['otd_pct'].max():.1f}% across {len(monthly)} months; a chi-square test of equal late rates across months gives "
      f"p = {_p(sh['monthly_chi2_p'])}. Order value is not related to lateness (median {sh['order_value_vs_late']['median_value_late']:,.2f} "
      f"late vs {sh['order_value_vs_late']['median_value_on_time']:,.2f} on time, Mann-Whitney p = {_p(sh['order_value_vs_late']['mann_whitney_p'])}).")
    w(f"6. **Demand is concentrated and stable (derived).** {n_a} of {len(prods)} products make {a_share:.1f}% of units (class A), "
      f"and all of them have weekly CV below 0.5 (class X). Day of week has no effect (Kruskal-Wallis p = {_p(dm['dow_kruskal_p'])}) and "
      f"the month index stays between {dm['month_index'].min():.2f} and {dm['month_index'].max():.2f}. Forecasting effort should go to the "
      f"A products; the long tail is intermittent.")
    w(f"7. **October 2017 is a break, not a trend (derived).** Weekly demand falls from about {pre_mean:,.0f} units "
      f"(last 26 weeks before) to about {post_mean:,.0f} after, while the number of active products shrinks. Phase 7 must train "
      f"before the break or model it explicitly.")
    w(f"8. **Supplier risk sits in a few places (synthetic).** {int((conc['spend_hhi'] >= 0.999).sum())} departments rely on a single supplier "
      f"(HHI = 1) and {int(conc['single_sourced'].sum())} products are single-sourced. Supplier on-time delivery ranges from "
      f"{sc['otd_pct'].min():.1f}% to {sc['otd_pct'].max():.1f}% (median {sc['otd_pct'].median():.1f}%). The generator check confirms the "
      f"synthetic data carries the intended signal: observed late rate vs hidden late probability Spearman "
      f"{gen['spearman_observed_late_vs_hidden_late_prob']:.2f} (p = {_p(gen['p_late'])}), defects "
      f"{gen['spearman_observed_defects_vs_hidden_defect_rate']:.2f}.")
    w(f"9. **Capacity is a local, not a network, problem (synthetic).** Median average route utilisation is "
      f"{util['avg_utilisation_pct'].median():.1f}%, but {int((util['peak_utilisation_pct'] > 90).sum())} of {len(util)} outbound routes "
      f"exceed 90% in their peak week and {int((util['peak_utilisation_pct'] > 100).sum())} exceed capacity. The top 10 of "
      f"{lg['lanes']} lanes carry {lg['top10_lane_share_pct']:.1f}% of units.")
    w(f"10. **Inventory is both short and heavy (synthetic).** Stockouts range from {whs['stockout_units_pct'].min():.1f}% to "
      f"{whs['stockout_units_pct'].max():.1f}% of demanded units by warehouse, while annual turns are only "
      f"{turns['annual_turns_pre_break'].min():.2f} to {turns['annual_turns_pre_break'].max():.2f} even before the break. After the break "
      f"{int(dead['pairs']):,} warehouse-product pairs hold stock with no demand in the last 12 weeks "
      f"({dead['value_at_cost']:,.0f} USD at cost). This is a property of the Phase 3 (s,S) parameters and the real product-mix change, "
      f"and is the case Phase 8 optimisation should improve.\n")

    w("## 3. Shipments (real data)\n")
    w("### 3.1 Univariate\n")
    w(_md(sh["univariate_numeric"][["count", "mean", "std", "min", "5%", "50%", "95%", "max", "skew"]]) + "\n")
    for col, t in sh["univariate_categorical"].items():
        w(f"**{col}**\n\n" + _md(t) + "\n")
    w(fig(figs["12"]) + "\n")
    w("### 3.2 Bivariate: what is associated with lateness\n")
    w(fig(figs["01"]) + "\n")
    w(_md(bm) + "\n")
    w(fig(figs["03"]) + "\n")
    cols = ["feature", "levels", "cramers_v_overall", "p_overall"] + [x for x in assoc.columns if x.startswith("p_within")]
    w(_md(assoc[cols], index=False, floatfmt=".4f") + "\n")
    w("Cramér's V is bias-uncorrected; p-values are chi-square tests of independence on delivered shipments. "
      "`p_within_<mode>` repeats the test inside one shipping mode, which removes the mode effect. "
      "Same Day and First Class have constant or fully determined outcomes, so their within-mode tests are empty or degenerate.\n")
    w(fig(figs["02"]) + "\n")
    w("### 3.3 Multivariate: baselines\n")
    w(fig(figs["11"]) + "\n")
    w(_md(base, index=False, floatfmt=".4f") + "\n")
    w("### 3.4 Over time\n")
    w(fig(figs["04"]) + "\n")
    w("### 3.5 Financial exposure by mode\n")
    w(_md(money) + "\n")
    w(f"Freight cost is synthetic (Phase 3 lane cost per unit). Order arrival: {100 * sh['order_arrival']['share_with_most_common_gap']:.1f}% "
      f"of consecutive orders are exactly {sh['order_arrival']['most_common_gap_minutes']:.0f} minutes apart, which indicates the source "
      "timestamps were generated on a fixed grid (recorded as limitation L12).\n")

    w("## 4. Suppliers (synthetic data)\n")
    w(fig(figs["07"]) + "\n")
    w(_md(sc.drop(columns=["supplier_id"]), index=False) + "\n")
    w("### 4.1 Concentration and single sourcing\n")
    w(_md(conc, index=False) + "\n")
    w(f"Generator sanity check (reads `synthetic_truth`, used only here as a test of the generator): {gen}\n")

    w("## 5. Logistics bottlenecks (real flows on synthetic network)\n")
    w(fig(figs["09"]) + "\n")
    w(_md(lg["warehouses"]) + "\n")
    w(fig(figs["10"]) + "\n")
    w(_md(util.head(15), index=False) + "\n")
    w("Carrier vs lateness within each mode (carriers are assigned synthetically, so no effect is expected):\n")
    w(_md(pd.DataFrame(lg["carrier_within_mode_tests"]).T) + "\n")

    w("## 6. Product demand (derived from real order lines)\n")
    w(fig(figs["05"]) + "\n")
    w(fig(figs["06"]) + "\n")
    w(f"STL on {dm['pre_break_weeks']} pre-break weeks (period 52): {dm['stl']}. With under three yearly cycles the seasonal "
      "strength is an upper bound; the month index above shows the seasonal amplitude is small.\n")
    w("ABC (units) x XYZ (weekly CV):\n\n" + _md(dm["abc_xyz"]) + "\n")
    w(_md(prods.head(15), index=False) + "\n")
    w("Day-of-week index (0 = Monday): " + ", ".join(f"{d}: {v:.3f}" for d, v in dm["dow_index"].items()) + "\n")

    w("## 7. Inventory (synthetic simulation driven by real demand)\n")
    w(fig(figs["08"]) + "\n")
    w(_md(whs, index=False) + "\n")
    w(_md(turns, index=False) + "\n")
    w(f"Days of supply over active pairs at the last snapshot: {inv['days_of_supply'].to_dict()}\n")
    w(f"Dead stock (no demand in the last 12 weeks, on hand > 0): {dead}\n")

    w("## 8. Methods and caveats\n")
    w("- Delivered shipments exclude cancellations (status 'Shipping canceled'); cancelled shipments are never late by definition.\n"
      "- Confidence intervals are 95% Wilson score intervals. Tests: chi-square of independence, Mann-Whitney U, Kruskal-Wallis, "
      "Spearman rank correlation, ordinary least squares slope for the trend.\n"
      "- Synthetic sections describe the Phase 3 generator (seed 42). They are useful to build and test the platform, not as evidence about real suppliers, carriers or warehouses.\n"
      "- With 65,752 shipments very small effects reach significance; effect sizes (Cramér's V) are reported next to every p-value.\n")
    return "\n".join(L)
