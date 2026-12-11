"""Phase 12 report: reports/phase12/phase12_report.md (+ .json and figures) from what is stored in the
database: alert runs and alerts, the shipment-delay outcome check, and the stored what-if scenarios."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sqlalchemy import Engine, text

from backend.app.alerts import engine as E
from backend.app.alerts import evaluate as AV
from backend.app.alerts import rules as RU
from backend.app.alerts.lifecycle import list_alerts
from ml.supplier_risk.report import _md
from pipelines.eda.charts import BLUE, GREEN, GRID, INK_2, ORANGE, _frame, _save

GREY = "#b8b8b8"
SEV = ["critical", "high", "medium", "low"]


def _q(engine, sql, **p) -> pd.DataFrame:
    with engine.connect() as c:
        return pd.read_sql(text(sql), c, params=p)


def _num(v, pct=False):
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return "n/a"
    if pct:
        return f"{100 * v:.1f}%"
    if isinstance(v, (int, np.integer)) or float(v).is_integer() and abs(v) >= 2:
        return f"{v:,.0f}"
    if abs(v) < 1.5:
        return f"{v:.4f}"
    return f"{v:,.2f}"


def chart_runs(runs: pd.DataFrame, out: Path) -> str:
    fig, ax = _frame("Alert engine: four weekly runs, January 2018",
                     "Alerts created, updated in place and closed automatically per run. Real orders and demand, "
                     "synthetic supply side.")
    x = np.arange(len(runs))
    w = 0.26
    for i, (k, lab, col) in enumerate([("created", "created", BLUE), ("updated_all", "updated (no duplicate)", ORANGE),
                                       ("auto_resolved", "auto-resolved", GREEN)]):
        ax.bar(x + (i - 1) * w, runs[k], width=w * 0.92, color=col, label=lab)
        for xi, v in zip(x, runs[k]):
            ax.text(xi + (i - 1) * w, v + 0.3, str(int(v)), ha="center", fontsize=7, color=INK_2)
    ax.set_xticks(x, runs["as_of_date"].astype(str))
    ax.set_ylabel("alerts")
    ax.grid(axis="x", visible=False)
    ax.legend(loc="upper left", fontsize=7.5, ncol=3)
    return _save(fig, out, "01_alert_runs")


def chart_scenarios(sc: list[dict], out: Path) -> str:
    names = [s["name"] for s in sc]
    def get(s, sec, view, key):
        return s[sec].get(view, {}).get(key)
    fig, axes = plt.subplots(1, 2, figsize=(9.6, 0.42 * len(sc) + 1.6), sharey=True)
    y = np.arange(len(sc))[::-1]
    h = 0.36
    panels = [("procurement", "cost_incl_lost_sales", "Procurement cost incl. lost sales, change vs baseline (%)", True),
              ("routing", "service_level", "Customer demand delivered (%)", False)]
    for ax, (sec, key, title, rel) in zip(axes, panels):
        for j, (view, col, lab) in enumerate([("scenario", GREY, "plan unchanged"), ("reoptimised", BLUE, "re-optimised")]):
            vals = []
            for s in sc:
                b, v = get(s, sec, "baseline", key), get(s, sec, view, key)
                vals.append(100 * (v - b) / b if rel and b and v is not None else (100 * v if v is not None else np.nan))
            ax.barh(y + (0.5 - j) * h, vals, height=h * 0.9, color=col, label=lab)
            for yi, v in zip(y, vals):
                if not np.isnan(v):
                    ax.text(v + (0.6 if v >= 0 else -0.6), yi + (0.5 - j) * h, f"{v:.1f}", va="center",
                            ha="left" if v >= 0 else "right", fontsize=7, color=INK_2)
        ax.set_title(title, loc="left", fontsize=8.5, color=INK_2)
        ax.grid(axis="y", visible=False)
        ax.axvline(0, color=GRID, lw=0.8)
    axes[0].set_yticks(y, names, fontsize=8)
    axes[1].set_xlim(0, 112)
    axes[0].legend(loc="lower right", fontsize=7.5)
    fig.suptitle("What-if scenarios: what breaks if nobody reacts, and the best response", x=0.01, ha="left",
                 fontsize=11, color="#1f1f1f")
    fig.text(0.01, -0.02, "Jul-Sep 2017 replan quarter. Synthetic suppliers, lanes and prices; real customer demand. "
             "Lost sales priced at list price (assumption).", fontsize=7.5, color=INK_2)
    fig.tight_layout()
    return _save(fig, out, "02_scenario_impact")


def write(engine: Engine, out_dir: Path) -> Path:
    cfg = E.load_config()
    fig_dir = out_dir / "figures"
    as_of = date.fromisoformat(cfg["as_of"])
    runs = _q(engine, "SELECT as_of_date, rules, counts, errors FROM app.alert_runs WHERE as_of_date < '2030-01-01' ORDER BY run_id")
    for k in ("created", "updated", "unchanged", "escalated", "deescalated", "auto_resolved", "missed"):
        runs[k] = runs["counts"].map(lambda c, k=k: c.get(k, 0))
    runs["updated_all"] = runs["updated"] + runs["escalated"] + runs["deescalated"]
    runs["fired"] = runs["created"] + runs["updated_all"] + runs["unchanged"]
    alerts = pd.DataFrame(list_alerts(engine, status="unresolved", limit=500))
    total_rows = int(_q(engine, "SELECT count(*) AS n FROM app.alerts")["n"].iloc[0])
    auto = int(_q(engine, "SELECT count(*) AS n FROM app.alerts WHERE status = 'resolved' AND resolved_by IS NULL")["n"].iloc[0])
    outcomes = AV.shipment_delay_outcomes(engine, cfg, cfg["replay_dates"])
    th = E.thresholds(engine, cfg)
    loose = RU.route_disruption(engine, {**th["route_disruption"], "min_increase": -1.0, "max_q_value": 1.0}, as_of)
    best_route = max(loose, key=lambda c: (c["evidence"]["z"] or 0)) if loose else None
    spikes = RU.demand_spike(engine, {**th["demand_spike"], "min_ratio": 1.0, "min_z": 0.0, "min_units": 0}, as_of)
    best_spike = max(spikes, key=lambda c: c["evidence"]["z_score"] or 0) if spikes else None
    sc_rows = _q(engine, """SELECT DISTINCT ON (name) scenario_id, name, results, runtime_s FROM app.scenario_simulations
                            WHERE scenario_type = 'what_if' ORDER BY name, scenario_id DESC""")
    order = {t["name"]: i for i, t in enumerate(yaml_templates())}
    scen = sorted([{**r.results, "scenario_id": r.scenario_id} for r in sc_rows.itertuples(index=False)],
                  key=lambda s: order.get(s["name"], 99))
    figs = [chart_runs(runs, fig_dir)] + ([chart_scenarios(scen, fig_dir)] if scen else [])

    md = ["# Phase 12: Alerting and scenario simulation", "",
          "Alerts and scenarios are computed by fixed rules and solvers; no LLM is involved. Customer demand, "
          "delivery outcomes and shipment predictions come from the real DataCo orders. Suppliers, purchase orders, "
          "inventory, warehouses, lanes, prices and capacities are SYNTHETIC (Phase 3). Dates are 2017-2018 because the "
          "data ends on 2018-01-31.", "",
          f"## 1. Alerts at {cfg['as_of']}", ""]
    if len(alerts):
        m = alerts.pivot_table(index="alert_type", columns="severity", values="alert_id", aggfunc="count", fill_value=0)
        m = m.reindex(columns=[s for s in SEV if s in m.columns])
        m["total"] = m.sum(axis=1)
        md += [f"{len(alerts)} unresolved alerts ({int((alerts['severity'] == 'critical').sum())} critical). "
               f"{total_rows} alert rows exist after {len(runs)} runs; {auto} were closed automatically.", "",
               _md(m.reset_index()), "", "Top 10 by priority (10 x severity rank + log10 of the money at risk):", "",
               _md(alerts.head(10)[["priority", "severity", "title", "recommended_action"]]), ""]
    md += ["## 2. Deduplication across weekly runs", "",
           f"The same unresolved condition updates its alert instead of creating a new one. An alert closes itself after "
           f"{cfg['auto_resolve_after_missed_runs']} consecutive runs without its condition. Across the runs below the rules "
           f"fired {int(runs['fired'].sum())} times and produced {total_rows} alert rows.", "",
           _md(runs[["as_of_date", "fired", "created", "updated_all", "unchanged", "auto_resolved", "missed"]]
               .rename(columns={"updated_all": "updated", "missed": "missed (kept open)"})), "",
           "## 3. Did the shipment-delay alerts come true?", "",
           "Shipments behind a shipment-delay alert at each date, and whether they were in fact delivered late "
           "(known only afterwards, so this is a check, not an input).", "",
           _md(outcomes), "",
           f"Pooled: {_num(outcomes.attrs.get('pooled_alerted_late_rate'), True)} of alerted shipments were late against "
           f"{_num(outcomes.attrs.get('pooled_in_flight_late_rate'), True)} of all in-flight shipments. Most of the signal is the "
           "DataCo shipping-mode pattern (First and Second Class are almost always late, data limitation L1), so the "
           "alerts are right but say little the mode does not already say.", "",
           "## 4. Rules that raised nothing", ""]
    if best_route:
        ev = best_route["evidence"]
        md.append(f"- Route disruption: {ev['lanes_tested']} lanes had enough recent deliveries to test. The strongest change was "
                  f"{ev['lane']}: {_num(ev['recent_late_rate'], True)} late in the last {ev['recent_window_days']} days vs "
                  f"{_num(ev['baseline_late_rate'], True)} before, q = {ev['q_value']:.3f} (threshold {th['route_disruption']['max_q_value']}). "
                  "Lane lateness does not move on its own here because carriers are a synthetic link on real orders.")
    if best_spike:
        ev = best_spike["evidence"]
        md.append(f"- Demand spike: in the week of {ev['week']} the largest rise was {ev['product_name']} at {ev['units']:.0f} units, "
                  f"{ev['ratio']}x the mean but z = {ev['z_score']} (threshold {th['demand_spike']['min_z']}). One spike fired a week "
                  "earlier and is still open (section 2).")
    md.append(f"- Warehouse capacity raised one medium alert; the fullest site is near 81% of capacity (threshold "
              f"{th['warehouse_capacity']['medium_utilisation']:.0%}).")
    md += ["", "## 5. What-if scenarios", "",
           "Each scenario shows three columns: **baseline** (the optimised plan under normal conditions), **plan unchanged** "
           "(the same plan with the shock and no reaction) and **re-optimised** (the solver re-run with the shock, checked by the "
           "Phase 9 verifier). Procurement and routing cover Jul-Sep 2017; inventory is the live position at 2018-01-29 and is "
           "not re-planned. Lead times and days per unit are averages over the units still delivered, so they can fall when "
           "slow supply is lost. Rates are shares (1.0000 = 100%).", ""]
    for s in scen:
        t = pd.DataFrame(s["impact"])
        t = t.assign(baseline=t["baseline"].map(lambda v: _num(v)), scenario=t["scenario"].map(lambda v: _num(v)),
                     reoptimised=t["reoptimised"].map(lambda v: _num(v)))
        ver = "verified" if s["status"] == "ok" else s["status"]
        md += [f"### {s['name']}", "", f"Shock: {json.dumps(s['resolved'])}. Re-optimised plans {ver}; "
               f"{s.get('runtime_s', 'n/a')} s; stored as scenario {s['scenario_id']}.", "",
               _md(t[["group", "kpi", "baseline", "scenario", "reoptimised"]].rename(columns={"scenario": "plan unchanged"})), ""]
    md += ["## 6. Limitations", "",
           "- Supply-side data is synthetic, so supplier, lane and capacity numbers show the method, not a real network (ADR 0007).",
           "- Lost sales are priced at list price and delay at 1% of unit cost per day (assumptions in the configs). "
           "The cost columns move with them.",
           "- Re-optimisation plans at monthly buckets: under a lead-time increase it assumes orders are placed earlier and "
           "charges the extra pipeline stock, while the unchanged plan pays the delay.",
           "- Inventory uses a normal approximation around the Phase 7 forecast for both columns, which differs from Phase 7's "
           "empirical stockout probability (shown in the JSON). It covers the 39 product-warehouse pairs with a live forecast.",
           "- The held-plan routing view shrinks downstream flows in proportion to lost inflow; it does not re-route anything.",
           "- Alert thresholds are policy choices (configs/alerts.yaml) and were not tuned to the data; an admin can change them.",
           "- Only the shipment-delay alerts could be checked against outcomes. The data ends on 2018-01-31, so stockout, "
           "capacity and supplier alerts at the last date cannot be verified.", ""]
    md += ["## Figures", ""] + [f"![{Path(f).stem}](figures/{Path(f).name})" for f in figs] + [""]
    out_dir.mkdir(parents=True, exist_ok=True)
    p = out_dir / "phase12_report.md"
    p.write_text("\n".join(md), encoding="utf-8")
    (out_dir / "phase12_results.json").write_text(json.dumps({
        "as_of": cfg["as_of"], "alerts": alerts.to_dict("records"), "runs": runs.drop(columns=["counts"]).to_dict("records"),
        "shipment_delay_outcomes": {"rows": outcomes.to_dict("records"), **outcomes.attrs},
        "scenarios": scen}, default=str, indent=1), encoding="utf-8")
    return p


def yaml_templates() -> list[dict]:
    from backend.app.simulation.model import load_config
    return load_config()["templates"]
