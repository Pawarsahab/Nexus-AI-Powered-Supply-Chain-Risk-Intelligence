"""Phase 4 charts (static PNG for the report). Style follows the project's dataviz rules:
fixed palette order, one axis per chart, thin marks, recessive grid, text in gray inks,
and the data origin in every subtitle. Interactive versions come with the dashboard (Phase 13).
"""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

BLUE, ORANGE, GREEN, YELLOW = "#257de0", "#f47230", "#00b894", "#f2a600"
INK, INK_2, GRID = "#1f1f1f", "#5c5c5c", "#e6e6e6"

plt.rcParams.update({
    "font.size": 9, "axes.edgecolor": GRID, "axes.labelcolor": INK_2, "xtick.color": INK_2,
    "ytick.color": INK_2, "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True,
    "grid.color": GRID, "grid.linewidth": 0.6, "axes.axisbelow": True, "figure.dpi": 100,
    "savefig.dpi": 200, "savefig.bbox": "tight", "legend.frameon": False,
})


def _frame(title: str, subtitle: str, size=(7.2, 3.6)):
    fig, ax = plt.subplots(figsize=size)
    ax.set_title(subtitle, loc="left", fontsize=8.5, color=INK_2, pad=8)
    ax.annotate(title, xy=(0, 1), xycoords="axes fraction", xytext=(0, 22), textcoords="offset points",
                fontsize=11, color=INK, fontweight="bold", ha="left", va="bottom")
    return fig, ax


def _save(fig, out: Path, name: str) -> str:
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{name}.png"
    fig.savefig(path, facecolor="white")
    plt.close(fig)
    return path.name


def late_rate_by_mode(t: pd.DataFrame, out: Path) -> str:
    t = t.sort_values("late_rate")
    fig, ax = _frame("Late rate by shipping mode", "Real data, delivered shipments, 95% Wilson intervals")
    y = np.arange(len(t))
    ax.barh(y, 100 * t["late_rate"], height=0.55, color=BLUE)
    ax.errorbar(100 * t["late_rate"], y, xerr=[100 * (t["late_rate"] - t["ci_low"]), 100 * (t["ci_high"] - t["late_rate"])],
                fmt="none", ecolor=INK_2, elinewidth=0.8, capsize=2)
    ax.set_yticks(y, t.index)
    for yi, v, hi, n in zip(y, t["late_rate"], t["ci_high"], t["delivered"]):
        ax.text(100 * hi + 1.5, yi, f"{100 * v:.1f}%  (n={n:,})", va="center", fontsize=8, color=INK_2)
    ax.set_xlim(0, 118); ax.set_xlabel("late shipments, % of delivered"); ax.grid(axis="y", visible=False)
    return _save(fig, out, "01_late_rate_by_mode")


def same_day_by_hour(t: pd.DataFrame, out: Path) -> str:
    fig, ax = _frame("Same Day: late rate by order hour", "Real data. Orders placed from 12:00 are always one day late")
    ax.bar(t.index, 100 * t["late_rate"], width=0.7, color=BLUE)
    ax.set_xticks(range(0, 24, 2)); ax.set_xlabel("hour the order was placed"); ax.set_ylabel("late, %")
    ax.set_ylim(0, 105); ax.grid(axis="x", visible=False)
    return _save(fig, out, "02_same_day_late_by_hour")


def association_strength(t: pd.DataFrame, out: Path) -> str:
    t = t.sort_values("cramers_v_overall")
    fig, ax = _frame("What is associated with a late delivery?",
                     "Real data. Cramér's V with the late flag (0 = none, 1 = determines it); "
                     "faded bars are not significant at p < 0.01", size=(7.2, 3.8))
    sig = t["p_overall"] < 0.01
    ax.barh(t["feature"], t["cramers_v_overall"], height=0.55, color=[BLUE if s else "#a9cdf6" for s in sig])
    for f, v in zip(t["feature"], t["cramers_v_overall"]):
        ax.text(v + 0.006, f, f"{v:.3f}", va="center", fontsize=8, color=INK_2)
    ax.set_xlim(0, max(0.6, t["cramers_v_overall"].max() + 0.08)); ax.set_xlabel("Cramér's V")
    ax.grid(axis="y", visible=False)
    return _save(fig, out, "03_late_association_strength")


def monthly_otd(m: pd.DataFrame, break_month: str, out: Path) -> str:
    fig, ax = _frame("On-time delivery by month", "Real data, delivered shipments, 95% Wilson band. "
                     "Dashed line: product-mix break (Oct 2017)")
    x = pd.to_datetime(m.index)
    ax.fill_between(x, m["otd_ci_low"], m["otd_ci_high"], color=BLUE, alpha=0.15, linewidth=0)
    ax.plot(x, m["otd_pct"], color=BLUE, linewidth=2)
    ax.axvline(pd.Timestamp(break_month), color=INK_2, linestyle="--", linewidth=0.8)
    ax.set_ylim(0, 100); ax.set_ylabel("on time, % of delivered")
    return _save(fig, out, "04_monthly_otd")


def weekly_demand(w: pd.Series, break_month: str, out: Path) -> str:
    fig, ax = _frame("Weekly demand (units)", "Derived from real order lines. Volume drops by about 80% "
                     "after the October 2017 product-mix break")
    ax.plot(w.index, w.to_numpy(), color=BLUE, linewidth=1.6)
    ax.axvline(pd.Timestamp(break_month), color=INK_2, linestyle="--", linewidth=0.8)
    ax.set_ylim(0, None); ax.set_ylabel("units per week")
    return _save(fig, out, "05_weekly_demand")


def pareto(p: pd.DataFrame, out: Path) -> str:
    fig, ax = _frame("Product concentration (Pareto)", "Derived from real order lines. "
                     "Cumulative share of units by product rank; dots mark the ABC class boundaries")
    rank = np.arange(1, len(p) + 1)
    ax.plot(rank, p["cum_share_pct"], color=BLUE, linewidth=2)
    for cls in ("A", "B"):
        last = p.index[p["abc"] == cls].max()
        ax.plot(last + 1, p.loc[last, "cum_share_pct"], "o", color=BLUE, markersize=6,
                markeredgecolor="white", markeredgewidth=1.5)
        n = int((p["abc"] == cls).sum())
        ax.annotate(f"class {cls}: {n} products", (last + 1, p.loc[last, "cum_share_pct"]),
                    xytext=(8, -12), textcoords="offset points", fontsize=8, color=INK_2)
    ax.set_xlabel("product rank by units"); ax.set_ylabel("cumulative share of units, %"); ax.set_ylim(0, 102)
    return _save(fig, out, "06_product_pareto")


def supplier_scatter(sc: pd.DataFrame, out: Path) -> str:
    fig, ax = _frame("Supplier delivery vs quality", "SYNTHETIC data (generated suppliers). "
                     "One dot per supplier, size = spend", size=(7.2, 4.0))
    size = 20 + 280 * sc["spend"] / sc["spend"].max()
    ax.scatter(sc["otd_pct"], sc["defect_rate_pct"], s=size, color=BLUE, alpha=0.75, edgecolor="white", linewidth=1.2)
    worst = sc.nsmallest(3, "otd_pct")
    for _, r in worst.iterrows():
        ax.annotate(r["supplier"], (r["otd_pct"], r["defect_rate_pct"]), xytext=(6, 4),
                    textcoords="offset points", fontsize=8, color=INK_2)
    ax.set_xlabel("on-time purchase orders, %"); ax.set_ylabel("defective units, %")
    return _save(fig, out, "07_supplier_otd_vs_defects")


def warehouse_stockouts(wh: pd.DataFrame, out: Path) -> str:
    t = wh.sort_values("stockout_units_pct")
    fig, ax = _frame("Units not served from stock, by warehouse",
                     "SYNTHETIC inventory simulation driven by real demand", size=(7.2, 4.0))
    ax.barh(t["warehouse"], t["stockout_units_pct"], height=0.6, color=BLUE)
    for w, v in zip(t["warehouse"], t["stockout_units_pct"]):
        ax.text(v + 0.2, w, f"{v:.1f}%", va="center", fontsize=8, color=INK_2)
    ax.set_xlabel("stockout units, % of demanded units"); ax.grid(axis="y", visible=False)
    return _save(fig, out, "08_warehouse_stockouts")


def lane_concentration(lanes: pd.DataFrame, out: Path) -> str:
    t = lanes.iloc[::-1]
    labels = t["warehouse_code"] + " → " + t["order_region"]
    fig, ax = _frame("Top 10 outbound lanes by units", "Real order flows on SYNTHETIC warehouse assignment",
                     size=(7.2, 3.8))
    ax.barh(labels, t["unit_share_pct"], height=0.6, color=BLUE)
    for lbl, v in zip(labels, t["unit_share_pct"]):
        ax.text(v + 0.2, lbl, f"{v:.1f}%", va="center", fontsize=8, color=INK_2)
    ax.set_xlabel("share of delivered units, %"); ax.grid(axis="y", visible=False)
    return _save(fig, out, "09_top_lanes")


def route_utilisation(u: pd.DataFrame, out: Path) -> str:
    fig, ax = _frame("Outbound route utilisation", "SYNTHETIC route capacity, real weekly volumes. "
                     "Peak week per route; dashed line = capacity")
    ax.hist(u["peak_utilisation_pct"], bins=np.arange(0, 120, 5), color=BLUE, edgecolor="white", linewidth=1)
    ax.axvline(100, color=INK_2, linestyle="--", linewidth=0.8)
    ax.set_xlabel("peak-week units, % of weekly capacity"); ax.set_ylabel("routes"); ax.grid(axis="x", visible=False)
    return _save(fig, out, "10_route_utilisation")


def baselines(b: pd.DataFrame, out: Path) -> str:
    t = b.iloc[::-1]
    fig, ax = _frame("Baselines a delay model must beat", "Real data, delivered shipments, accuracy of simple rules",
                     size=(7.2, 2.6))
    ax.barh(t["rule"], 100 * t["accuracy"], height=0.55, color=BLUE)
    for r, v in zip(t["rule"], t["accuracy"]):
        ax.text(100 * v + 1, r, f"{100 * v:.2f}%", va="center", fontsize=8, color=INK_2)
    ax.set_xlim(0, 100); ax.set_xlabel("accuracy, %"); ax.grid(axis="y", visible=False)
    return _save(fig, out, "11_baseline_rules")


def order_value_hist(s: pd.DataFrame, out: Path) -> str:
    fig, ax = _frame("Order value distribution", "Real data, net order value per shipment (USD)")
    ax.hist(s["order_value"].astype(float), bins=60, color=BLUE, edgecolor="white", linewidth=0.6)
    med = float(s["order_value"].median())
    ax.axvline(med, color=INK_2, linestyle="--", linewidth=0.8)
    ax.annotate(f"median {med:,.0f}", (med, ax.get_ylim()[1] * 0.92), xytext=(6, 0), textcoords="offset points",
                fontsize=8, color=INK_2)
    ax.set_xlabel("USD"); ax.set_ylabel("shipments"); ax.grid(axis="x", visible=False)
    return _save(fig, out, "12_order_value")
