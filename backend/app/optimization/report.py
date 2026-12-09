"""Phase 9 report: reports/phase9/optimization_report.md, optimization_results.json and figures."""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

from backend.app.optimization.pipeline import scenario_summary  # noqa: E402
from backend.app.optimization.store import _js  # noqa: E402
from ml.supplier_risk.report import _md  # noqa: E402
from pipelines.eda.charts import BLUE, GRID, INK_2, ORANGE, _frame, _save  # noqa: E402


def chart_frontier(rep: dict, frontier: dict, out: Path) -> str:
    base = rep["optimized"]
    pts = [p for p in frontier["points"] if p["optimized"]]
    bad = [p for p in frontier["points"] if not p["optimized"]]
    xs = [100 * base["high_risk_share"]] + [100 * p["optimized"]["high_risk_share"] for p in pts]
    ys = [0.0] + [100 * (p["optimized"]["total_cost"] / base["total_cost"] - 1) for p in pts]
    fig, ax = _frame("What it costs to buy less from high-risk suppliers",
                     "Replan quarter Jul-Sep 2017. Extra cost vs the cost-optimal plan when units from suppliers rated "
                     "high or critical are capped. SYNTHETIC suppliers", size=(7.2, 3.8))
    ax.plot(xs, ys, color=BLUE, marker="o", lw=2, ms=6)
    for x, y in zip(xs, ys):
        opt_pt = y <= 0.05
        ax.annotate("cost-optimal" if opt_pt else f"+{y:.1f}%", (x, y), xytext=(0, -14 if opt_pt else 8),
                    textcoords="offset points", ha="center", fontsize=7.5, color=INK_2)
    if bad:
        lim = max(100 * p["max_high_risk_share"] for p in bad)
        ax.axvspan(0, lim, color=GRID, alpha=0.8, lw=0)
        groups = "\n".join((bad[0]["conflicting_groups"] or [])[:5])
        ax.text(lim / 2, max(ys) * 0.5 if max(ys) > 0 else 1, f"infeasible;\nconflicting:\n{groups}",
                ha="center", va="center", fontsize=7.5, color=INK_2)
    ax.set_xlabel("share of units from high/critical-risk suppliers (%)"); ax.set_ylabel("extra cost (%)")
    ax.set_xlim(0, max(xs) + 5); ax.invert_xaxis(); ax.set_ylim(min(ys) - 1.5, max(ys) * 1.12)
    return _save(fig, out, "01_risk_frontier")


def chart_routing(out_: dict, out: Path) -> str:
    ro = out_["routing"]
    rows = [("baseline (current rules)", ro["baseline"]), ("optimised: cheapest", ro["optimized"])]
    for r in out_["scenarios"]:
        if r["scenario"]["model"] == "routing" and r["optimized"]:
            rows.append((r["scenario"]["name"], r["optimized"]))
    labels = [a for a, _ in rows][::-1]
    svc = [100 * b["service_level"] for _, b in rows][::-1]
    days = [b["avg_days_per_delivered_unit"] or 0 for _, b in rows][::-1]
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(7.4, 3.6), sharey=True)
    fig.suptitle("Routing the quarter's real demand through the network, with lane capacities", x=0.02, ha="left",
                 fontsize=10.5, fontweight="bold")
    a1.barh(labels, svc, color=[ORANGE if s < 99.9 else BLUE for s in svc], height=0.6)
    for y, v in enumerate(svc):
        a1.text(v, y, f" {v:.1f}%", va="center", fontsize=7.5, color=INK_2)
    a1.set_xlim(0, 115); a1.set_xlabel("demand delivered (%)"); a1.tick_params(axis="y", labelsize=7.5)
    a2.barh(labels, days, color=BLUE, height=0.6)
    for y, v in enumerate(days):
        a2.text(v, y, f" {v:.1f}", va="center", fontsize=7.5, color=INK_2)
    a2.set_xlim(0, max(days) * 1.25); a2.set_xlabel("days per delivered unit (supplier lead + transit)")
    for a in (a1, a2):
        a.grid(axis="y", visible=False)
    fig.tight_layout()
    return _save(fig, out, "02_routing_scenarios")


def _num(v) -> str:
    if v is None or v == "":
        return ""
    if isinstance(v, (int, float)):
        if float(v).is_integer() and abs(v) >= 1:
            return f"{v:,.0f}"
        return f"{v:,.4f}" if abs(v) < 1 else f"{v:,.2f}"
    return str(v)


def _cmp(base: dict, opt: dict | None, keys: list[tuple[str, str]]) -> str:
    rows = []
    for k, lab in keys:
        b = base.get(k) if base else None
        o = opt.get(k) if opt else None
        ch = ""
        if isinstance(b, (int, float)) and isinstance(o, (int, float)):
            d = o - b
            ch = "0" if abs(d) < 0.005 else (f"{d:+,.0f}" if float(d).is_integer() else f"{d:+,.4f}" if abs(d) < 1 else f"{d:+,.2f}")
        rows.append({"measure": lab, "baseline": _num(b), "optimised": _num(o), "change": ch})
    return _md(pd.DataFrame(rows))


def _slack_md(check: dict | None) -> str:
    if not check:
        return "_not checked (no solution)_"
    s = pd.DataFrame(check["slack"])
    return _md(s, fmt="{:,.4f}") if len(s) else "_no capacity rows_"


def _diag_md(d: dict | None) -> str:
    if not d:
        return ""
    s = pd.DataFrame(d.get("constraints_needing_slack", [])[:8])
    note = "" if d.get("slack_is_minimal", True) else "; valid but not necessarily minimal, the pass hit its time limit"
    return (f"{d['explanation']}\n\nConstraints that needed slack in the elastic pass (total slack "
            f"{d['total_slack']}{note}):\n\n" + (_md(s, fmt="{:,.2f}") if len(s) else "_none_"))


PROC_KEYS = [("procurement_cost", "procurement cost"), ("transport_cost", "inbound transport cost"),
             ("expected_delay_cost", "expected delay cost"), ("holding_cost", "holding cost (carried stock)"),
             ("total_cost", "total cost"), ("fill_rate", "on-time fill rate"), ("units", "units ordered"),
             ("units_over_requirement", "units left over at the end"), ("orders", "order lines"),
             ("avg_lead_days", "average lead days"), ("risk_score_weighted", "supplier risk score (unit-weighted)"),
             ("high_risk_share", "share from high/critical-risk suppliers")]
ROUTE_KEYS = [("service_level", "service level (demand delivered)"), ("unmet_units", "unmet units"),
              ("procurement_cost", "procurement cost"), ("transport_cost", "transport cost"),
              ("total_cost", "total cost"), ("avg_days_per_delivered_unit", "days per delivered unit"),
              ("lanes_used", "lanes used")]
TRANSFER_KEYS = [("transfers", "transfers"), ("units_moved", "units moved"), ("transfer_cost", "transfer cost"),
                 ("deficit_units", "deficit units"), ("deficit_covered", "deficit covered"), ("coverage", "coverage"),
                 ("uncovered_penalty", "uncovered deficit at list price"), ("avg_transit_days", "average transit days")]


def write(out_dir: Path, out: dict, counts: dict) -> Path:
    cfg = out["config"]
    figs = out_dir / "figures"
    rep, ro, lp, lt = out["replan"], out["routing"], out["live_procurement"], out["live_transfers"]
    f1 = chart_frontier(rep, out["risk_frontier"], figs) if "risk_frontier" in out else None
    f2 = chart_routing(out, figs)
    hard = out.get("live_procurement_hard")
    saving = rep["baseline"]["total_cost"] - rep["optimized"]["total_cost"]
    scen_rows = []
    for r in out["scenarios"]:
        s = scenario_summary(r)
        o = s["optimized"] or {}
        scen_rows.append({"scenario": r["scenario"]["name"], "model": r["scenario"]["model"], "status": s["status"],
                          "verified": s["verified"], "total cost": o.get("total_cost", ""),
                          "service / fill": o.get("service_level", o.get("fill_rate", "")),
                          "conflicting constraints": ", ".join((s.get("diagnosis") or {}).get("conflicting_groups", []))})
    fr = pd.DataFrame([{"cap on high-risk share": p["max_high_risk_share"], "status": p["status"],
                        "total cost": p["optimized"]["total_cost"] if p["optimized"] else "",
                        "extra vs optimal %": round(100 * (p["optimized"]["total_cost"] / rep["optimized"]["total_cost"] - 1), 2)
                        if p["optimized"] else "",
                        "risk score": p["optimized"]["risk_score_weighted"] if p["optimized"] else "",
                        "conflicting constraints": ", ".join(p["conflicting_groups"] or [])}
                       for p in out.get("risk_frontier", {}).get("points", [])])
    recs = lp["plan"].copy()
    o = rep["options"]
    best = o[o["lead_ok"]].groupby(["product_id", "warehouse_id"])["cash_cost"].min()
    bp = rep["baseline_plan"].merge(o[["supplier_id", "product_id", "warehouse_id", "cash_cost"]],
                                    on=["supplier_id", "product_id", "warehouse_id"])
    is_best = bp["cash_cost"] <= bp.set_index(["product_id", "warehouse_id"]).index.map(best).to_numpy() + 1e-9
    cheapest_share = float(bp.loc[is_best, "units"].sum() / bp["units"].sum())
    binding = next((x["binding_rows"] for x in rep["check"]["slack"] if x["family"] == "supplier_capacity"), 0)
    lanes = out["network"]["lanes"]
    ob = lanes[lanes["leg"] == "outbound"].groupby(["region", "mode"])["cost"].nunique()
    same = bool((ob == 1).all())
    rbind = sum(x.get("binding_rows", 0) for x in ro["check"]["slack"])
    diff = ro["baseline"]["total_cost"] - ro["optimized"]["total_cost"]
    route_note = (f"Optimised minus baseline total cost: {0.0 if abs(diff) < 0.005 else -diff:,.2f}. "
                  + ("Every outbound lane within a region and shipping mode has the same cost per unit, so carrier choice "
                     "cannot save money there. " if same else "")
                  + (f"{rbind} lane or supplier capacities are binding." if rbind else
                     "No lane or supplier capacity is binding at this volume."))
    lines = [
        "# Phase 9: supply chain optimisation",
        "",
        "Suppliers, prices, MOQs, capacities, lanes, purchase orders and inventory are SYNTHETIC (Phase 3). Customer "
        "demand and list prices are REAL (DataCo). Cost rates marked as assumptions in `configs/optimization.yaml` are "
        "modelling choices. Every plan below was solved with OR-Tools and then checked constraint by constraint by an "
        "independent checker (`verify.py`), which also checked the baselines.",
        "",
        f"Method version {cfg['method_version']}; solvers {cfg['solver']['milp']} (MILP) and {cfg['solver']['lp']} (LP).",
        "",
        "## 1. Purchase-order replan, " + f"{cfg['replan']['start']} to {cfg['replan']['end']} (FR-F-1, FR-F-5)",
        "",
        f"The quarter's {rep['purchase_orders_placed']} purchase orders define the requirement per product, warehouse and "
        f"month. The baseline is those orders as placed, priced on the same price list as the optimiser. Model: "
        f"{rep['model_size']['variables']} variables ({rep['model_size']['integer']} integer), "
        f"{rep['model_size']['constraints']} constraints; status {rep['result'].status}, gap {rep['result'].gap:.4%}, "
        f"{rep['result'].wall_s:.1f} s. Verified: {rep['check']['ok']}. Baseline verified: {rep['baseline_check']['ok']}.",
        "",
        _cmp(rep["baseline"], rep["optimized"], PROC_KEYS),
        "",
        f"Saving: {saving:,.2f} ({100 * saving / rep['baseline']['total_cost']:.3f}% of the baseline). "
        f"{100 * cheapest_share:.1f}% of the baseline units already came from the cheapest allowed supplier for "
        f"their product and warehouse, and {binding} supplier-month capacities are fully used in the optimised plan.",
        "",
        "Constraint slack of the optimised plan:",
        "",
        _slack_md(rep["check"]),
        "",
        "## 2. Routing with lane capacities (FR-F-3)",
        "",
        f"Real demand of the quarter ({ro['optimized']['demand_units']:,.0f} units, per product, region and shipping mode) "
        "routed from suppliers through warehouses. The customer's shipping mode is kept. Baseline = current rules "
        "(serving warehouse, primary supplier, carrier mix actually used), checked against the same capacities. "
        f"Model: {ro['model_size']['variables']} variables, {ro['model_size']['constraints']} constraints, "
        f"{ro['result'].status}. Verified: {ro['check']['ok']}. Baseline verified: {ro['baseline_check']['ok']}.",
        "",
        _cmp(ro["baseline"], ro["optimized"], ROUTE_KEYS),
        "",
        route_note,
        "",
        _slack_md(ro["check"]),
        "",
        f"![routing](figures/{f2})",
        "",
        "## 3. Live purchase-order proposals at " + f"{cfg['live']['as_of']} (FR-F-1, FR-F-4, FR-F-7)",
        "",
        "Requirement per reorder pair from the Phase 7 policy: up to the reorder point now (urgent, this month's supplier "
        f"capacity) and {cfg['live']['order_cycle_weeks']} weeks of forecast demand next month.",
        "",
    ]
    if hard is not None:
        lines += [f"The plan that meets every requirement is **{hard['result'].status}**, so no such plan is proposed.",
                  "", _diag_md(hard["result"].diagnosis), "",
                  "The proposal comes from a second model that allows shortfall: first the smallest shortfall in units, "
                  f"then the cheapest plan with it. Minimum shortfall: {lp['optimized']['shortfall_units']} units "
                  f"(list value {lp['optimized']['shortfall_value']:,.2f}).", ""]
    lines += [f"Status {lp['result'].status}; verified {bool(lp['check'] and lp['check']['ok'])}. The baseline rule "
              "(primary supplier, rounded up to MOQ) was checked too: "
              + ("valid." if lp["baseline_check"]["ok"] else
                 f"{len(lp['baseline_check']['violations'])} violations, e.g. "
                 + "; ".join(f"{v['constraint']} {v['where']} ({v['value']:,.0f} > {v['limit']:,.0f})"
                             for v in lp["baseline_check"]["violations"][:2]) + "."),
              "", _cmp(lp["baseline"], lp["optimized"], PROC_KEYS), "",
              f"Proposals stored for approval: {len(recs)} purchase-order lines.", "",
              _md(recs, fmt="{:,.0f}") if len(recs) else "_none_", "",
              "## 4. Live transfers between warehouses (FR-F-2)", "",
              "Baseline = the Phase 7 greedy candidates (cheapest lane first). The optimiser covers the same deficits "
              "with stock availability, destination capacity, lane capacity, a minimum lot and the "
              "faster-than-supplier rule.", "",
              f"Status {lt['result'].status}; verified {bool(lt['check'] and lt['check']['ok'])}; baseline verified "
              f"{lt['baseline_check']['ok']}.", "",
              _cmp(lt["baseline"], lt["optimized"], TRANSFER_KEYS), "", _slack_md(lt["check"]), "",
              "## 5. Risk frontier", "",
              "The cost-optimal plan buys "
              f"{100 * rep['optimized']['high_risk_share']:.1f}% of units from suppliers that Phase 6 rated high or "
              "critical at the start of the quarter. Capping that share:", "",
              _md(fr, fmt="{:,.2f}") if len(fr) else "", ""]
    if f1:
        lines += [f"![frontier](figures/{f1})", ""]
    lines += ["## 6. Scenarios", "", _md(pd.DataFrame(scen_rows), fmt="{:,.4f}"), ""]
    for r in out["scenarios"]:
        d = r["result"].diagnosis
        if d:
            lines += [f"**{r['scenario']['name']}**: {d['explanation']}", ""]
        if r.get("products_without_supplier"):
            lines += [f"**{r['scenario']['name']}**: products left with no supplier: "
                      + ", ".join(map(str, r["products_without_supplier"])) + ".", ""]
        if "unmet_without_capacity_limits" in r:
            lines += [f"**{r['scenario']['name']}**: {r['optimized']['unmet_units']:,.0f} units unmet with lane capacities, "
                      f"{r['unmet_without_capacity_limits']:,.0f} of them unreachable even with unlimited capacity "
                      f"({100 * r['unmet_without_capacity_limits'] / r['optimized']['demand_units']:.1f}% of the quarter's "
                      "demand; Phase 8 measured reachability over a 12-month window, so its share differs). The rest is "
                      "demand that the remaining lanes could reach but not carry.", ""]
    lines += ["## 7. Approval (FR-F-7)", "",
              "Recommendations are stored as `proposed` in `analytics.optimization_recommendations`. "
              "`backend.app.optimization.store.decide()` approves or rejects them only for a user whose role is "
              f"allowed ({json.dumps(cfg['approval_roles'])}), and writes each decision to `app.audit_logs`. Nothing is "
              "sent to an external system.", "",
              f"Stored: {counts['runs']} runs, {counts['recommendations']} proposals, {counts['scenarios']} scenarios.", ""]
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "optimization_report.md"
    path.write_text("\n".join(lines), encoding="utf-8")
    results = {"replan": {k: rep[k] for k in ("baseline", "optimized", "model_size", "purchase_orders_placed")}
               | {"status": rep["result"].status, "verified": rep["check"]["ok"], "slack": rep["check"]["slack"]},
               "routing": {k: ro[k] for k in ("baseline", "optimized", "model_size")}
               | {"status": ro["result"].status, "verified": ro["check"]["ok"]},
               "live_procurement": {"hard_status": hard["result"].status if hard else None,
                                    "hard_diagnosis": hard["result"].diagnosis if hard else None,
                                    "status": lp["result"].status, "baseline": lp["baseline"], "optimized": lp["optimized"],
                                    "baseline_violations": lp["baseline_check"]["violations"]},
               "live_transfers": {"status": lt["result"].status, "baseline": lt["baseline"], "optimized": lt["optimized"]},
               "risk_frontier": out.get("risk_frontier", {}).get("points"),
               "scenarios": [scenario_summary(r) | {"name": r["scenario"]["name"]} for r in out["scenarios"]],
               "stored": counts}
    (out_dir / "optimization_results.json").write_text(_js(results), encoding="utf-8")
    return path
