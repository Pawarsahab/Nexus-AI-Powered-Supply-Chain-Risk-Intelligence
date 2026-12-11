"""Deterministic scenario impact (FR-I-1 to FR-I-3).

Three views of every scenario:
- baseline: the optimised plan under normal conditions (Phase 9 models, no budget, shortfall allowed
  only if the network cannot meet the requirement);
- scenario: that same plan, unchanged, with the shock applied. Lost supply removes the units that
  can no longer move; downstream flows shrink in proportion (routing) or the requirement goes unmet
  (procurement). Late supply under a lead-time increase costs its delay at the configured rate;
- re-optimised: the solver re-run on the shocked network and requirement, checked by the Phase 9
  independent verifier.

Inventory (stockout risk at the live origin) is computed for baseline and scenario with the same
normal approximation, so the two are comparable; the Phase 7 empirical figure is shown for reference.
When a shock removes a pair's primary supplier or lane, the pair is replenished by the fastest remaining
path, but its protection period is never shortened below today's (switching does not make supply faster).
A pair with no path left is judged over the whole forecast horizon (13 weeks), since nothing can arrive.
Inventory is not re-planned, so it has no re-optimised column.
Nothing here calls an LLM.
"""

from __future__ import annotations

import copy
import math
from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from scipy import stats
from sqlalchemy import Engine, text

from backend.app.optimization import data as D
from backend.app.optimization import pipeline as PL
from backend.app.optimization import procurement as P
from backend.app.optimization import routing as R

ROOT = Path(__file__).resolve().parents[3]
_CTX: dict = {}


def load_config(path: Path | None = None) -> dict:
    return yaml.safe_load((path or ROOT / "configs" / "scenarios.yaml").read_text(encoding="utf-8"))


# ---------------------------------------------------------------- context (computed once per process)

def _inventory_rows(engine: Engine, as_of) -> pd.DataFrame:
    with engine.connect() as c:
        d = pd.read_sql(text("""
            SELECT ip.product_id, ip.warehouse_id, ip.expected_lt_demand::float AS e, ip.sigma_lt_demand::float AS sigma,
                   ip.on_hand, ip.on_order, ip.protection_weeks, ip.service_level::float AS service_level,
                   ip.stockout_probability::float AS p_emp, (ip.components->>'lead_days')::int AS lead_days,
                   (ip.components->>'primary_supplier_id')::int AS primary_supplier_id
            FROM analytics.inventory_policy ip
            WHERE ip.as_of_date = :d AND ip.stockout_probability IS NOT NULL"""), c, params={"d": as_of})
        po = pd.read_sql(text("""
            SELECT supplier_id, product_id, warehouse_id, sum(qty - coalesce(received_qty, 0))::float AS open_units
            FROM core.purchase_orders WHERE status IN ('open', 'partially_received') AND order_date < :d
            GROUP BY 1, 2, 3"""), c, params={"d": as_of})
    return d, po


def context(engine: Engine, refresh: bool = False) -> dict:
    if _CTX and not refresh:
        return _CTX
    ocfg = D.load_config()
    pcfg, rp, lv = ocfg["procurement"], ocfg["replan"], ocfg["live"]
    scfg = load_config()
    net = D.network(engine)
    orders = D.replan_orders(engine, rp["start"], rp["end"])
    req = D.requirements_from_orders(orders)
    late = D.supplier_lateness(engine, rp["history_start"], rp["start"])
    risk = D.supplier_risk(engine, rp["start"])
    price = (net["products"].set_index("product_id")["list_price"] * scfg["lost_sale_price_factor"]).to_dict()
    dem = D.demand(engine, rp["start"], rp["end"])
    usage = D.outbound_usage(engine, rp["start"], rp["end"])
    proc = PL.procurement_case(net, req, late, risk, ocfg, pcfg, None, None, shortfall_price=price)
    route = PL.routing_case(net, dem, usage, ocfg, ocfg["routing"]["objective"], with_baseline=False)
    inv, po = _inventory_rows(engine, lv["as_of"])
    fcfg = yaml.safe_load((ROOT / "configs" / "demand_forecast.yaml").read_text(encoding="utf-8"))
    _CTX.clear()
    _CTX.update(ocfg=ocfg, scfg=scfg, net=net, req=req, late=late, risk=risk, price=price, dem=dem, usage=usage,
                proc=proc, route=route, inv=inv, po=po, review_weeks=int(fcfg["inventory"]["review_period_weeks"]),
                horizon_weeks=int(fcfg["horizon_weeks"]),
                windows={"procurement_and_routing": [rp["start"], rp["end"]], "inventory_as_of": lv["as_of"]})
    return _CTX


# ---------------------------------------------------------------- shocks

def apply_shocks(ctx: dict, spec) -> dict:
    """Return the shocked network, requirement and demand factor, with every template resolved."""
    net = copy.deepcopy(ctx["net"])
    req = ctx["req"].copy()
    sup_code = net["suppliers"].set_index("code")["supplier_id"]
    plan0 = ctx["proc"]["plan"]
    factor, removed_sup, removed_routes = 1.0, set(), set()
    lead: dict = {}
    resolved = []
    for s in spec.shocks:
        if s.type == "supplier_unavailable":
            sid = (int(plan0.groupby("supplier_id")["units"].sum().idxmax()) if s.supplier == "top_volume"
                   else int(sup_code[s.supplier]) if s.supplier in sup_code.index else None)
            if sid is None:
                raise ValueError(f"unknown supplier {s.supplier}")
            removed_sup.add(sid)
            code = net["suppliers"].set_index("supplier_id").at[sid, "code"]
            resolved.append({"type": s.type, "supplier": code, "supplier_id": sid})
        elif s.type == "demand_change":
            factor *= 1 + s.pct / 100
            resolved.append({"type": s.type, "pct": s.pct})
        elif s.type == "transport_cost_change":
            net["lanes"]["cost"] = net["lanes"]["cost"] * (1 + s.pct / 100)
            resolved.append({"type": s.type, "pct": s.pct})
        elif s.type == "route_unavailable":
            lanes = net["lanes"]
            if s.carrier is not None:
                ids = set(lanes.loc[lanes["carrier"] == s.carrier, "route_id"].astype(int))
                if not ids:
                    raise ValueError(f"unknown carrier {s.carrier}")
                resolved.append({"type": s.type, "carrier": s.carrier, "routes_removed": len(ids)})
            else:
                rid = (int(plan0.groupby("route_id")["units"].sum().idxmax()) if s.route == "busiest_inbound" else int(s.route))
                if rid not in set(lanes["route_id"]):
                    raise ValueError(f"unknown or inactive route {rid}")
                ids = {rid}
                r = lanes.set_index("route_id").loc[rid]
                resolved.append({"type": s.type, "route_id": rid, "leg": r["leg"], "carrier": r["carrier"], "mode": r["mode"],
                                 "lane": _lane_label(r, net)})
            removed_routes |= ids
        elif s.type == "lead_time_change":
            if s.supplier == "all":
                targets = set(net["supplier_products"]["supplier_id"].astype(int))
            elif s.supplier in sup_code.index:
                targets = {int(sup_code[s.supplier])}
            else:
                raise ValueError(f"unknown supplier {s.supplier}")
            for t in targets:
                lead[t] = lead.get(t, 0) + s.days
            resolved.append({"type": s.type, "days": s.days, "supplier": s.supplier, "suppliers_affected": len(targets)})
    sp = net["supplier_products"]
    if lead:
        add = sp["supplier_id"].map(lead).fillna(0).astype(int)
        sp["lead_time_days"] = (sp["lead_time_days"] + add).clip(lower=0)
    net["supplier_products"] = sp[~sp["supplier_id"].isin(removed_sup)].reset_index(drop=True)
    lanes = net["lanes"]
    lanes = lanes[~lanes["route_id"].isin(removed_routes)]
    lanes = lanes[~(lanes["leg"].eq("inbound") & lanes["supplier_id"].isin(removed_sup))]
    net["lanes"] = lanes.reset_index(drop=True)
    if factor != 1.0:
        req["required"] = (req["required"] * factor).round().astype(int)
    return {"net": net, "req": req, "factor": factor, "removed_suppliers": removed_sup, "removed_routes": removed_routes,
            "lead_shift": lead, "resolved": resolved}


def _lane_label(r, net) -> str:
    wh = net["warehouses"].set_index("warehouse_id")["code"]
    sup = net["suppliers"].set_index("supplier_id")["code"]
    src = sup.get(int(r["supplier_id"])) if pd.notna(r["supplier_id"]) else wh.get(int(r["from_wh"]))
    dst = wh.get(int(r["to_wh"])) if pd.notna(r["to_wh"]) else r["region"]
    return f"{src} to {dst} by {r['carrier']} ({r['mode']})"


# ---------------------------------------------------------------- procurement views

def _dependency(plan: pd.DataFrame) -> dict:
    if plan.empty or plan["units"].sum() == 0:
        return {"suppliers_used": 0, "top_supplier_share": None, "supplier_hhi": None, "single_source_products": 0}
    by = plan.groupby("supplier_id")["units"].sum()
    sh = by / by.sum()
    per = plan[plan["units"] > 0].groupby("product_id")["supplier_id"].nunique()
    return {"suppliers_used": int(len(by)), "top_supplier_share": round(float(sh.max()), 4),
            "supplier_hhi": round(float((sh ** 2).sum()), 4), "single_source_products": int((per == 1).sum())}


def _proc_view(plan, req, opts, price, wpm, extra_delay=0.0, pipeline=0.0, status=None, verified=None) -> dict:
    ev: dict = P.evaluate(plan, req, opts, wpm) if len(plan) else {
        "units": 0, "procurement_cost": 0.0, "transport_cost": 0.0, "expected_delay_cost": 0.0, "holding_cost": 0.0,
        "total_cost": 0.0, "fill_rate": 0.0, "avg_lead_days": None, "risk_score_weighted": None, "high_risk_share": 0.0}
    cov = P.coverage(plan, req)
    cov["short"] = cov["required"] - cov["met"]
    unmet = float(cov["short"].sum())
    lost = float(sum(r.short * price.get(r.product_id, 0.0) for r in cov.itertuples(index=False)))
    total = ev["total_cost"] + extra_delay + pipeline
    out = {"units_bought": int(ev["units"]), "procurement_cost": ev["procurement_cost"], "transport_cost": ev["transport_cost"],
           "expected_delay_cost": round(ev["expected_delay_cost"] + extra_delay, 2), "holding_cost": ev["holding_cost"],
           "pipeline_holding_cost": round(pipeline, 2), "total_cost": round(total, 2),
           "unmet_units": int(round(unmet)), "lost_sales_value": round(lost, 2),
           "cost_incl_lost_sales": round(total + lost, 2), "fill_rate": ev["fill_rate"],
           "avg_lead_days": ev["avg_lead_days"], "risk_score_weighted": ev["risk_score_weighted"],
           "high_risk_share": ev["high_risk_share"], **_dependency(plan)}
    if status is not None:
        out.update(status=status, verified=verified)
    return out


def procurement(ctx: dict, sh: dict) -> dict:
    ocfg, pcfg = ctx["ocfg"], ctx["ocfg"]["procurement"]
    wpm, price = pcfg["weeks_per_month"], ctx["price"]
    base = ctx["proc"]
    base_view = _proc_view(base["plan"], ctx["req"], base["options"], price, wpm, status=base["result"].status,
                           verified=bool(base["check"] and base["check"]["ok"]))
    net1, req1 = sh["net"], sh["req"]
    opts1 = P.options(net1, req1, ctx["late"], ctx["risk"], pcfg)
    keys = set(zip(opts1["supplier_id"], opts1["product_id"], opts1["warehouse_id"]))
    alive = set(net1["lanes"]["route_id"].astype(int))
    plan0 = base["plan"]
    held = plan0[[(s, p, w) in keys and int(r) in alive for s, p, w, r in
                  zip(plan0["supplier_id"], plan0["product_id"], plan0["warehouse_id"], plan0["route_id"])]]
    uc = net1["supplier_products"].set_index(["supplier_id", "product_id"])["unit_cost"]
    rate = pcfg["delay_cost_rate_per_day"]
    extra = float(sum(r.units * max(0, sh["lead_shift"].get(r.supplier_id, 0)) * rate * uc.get((r.supplier_id, r.product_id), 0.0)
                      for r in held.itertuples(index=False)))
    held_view = _proc_view(held, req1, opts1, price, wpm, extra_delay=extra)
    r = PL.procurement_case(net1, req1, ctx["late"], ctx["risk"], ocfg, pcfg, None, None, baseline_plan=held,
                            shortfall_price=price)
    hold = net1["warehouses"].set_index("warehouse_id")["holding_week"]
    pipe = float(sum(x.units * max(0, sh["lead_shift"].get(x.supplier_id, 0)) / 7 * hold.get(x.warehouse_id, 0.0)
                     for x in r["plan"].itertuples(index=False))) if r["result"].ok else 0.0
    re_view = (_proc_view(r["plan"], req1, r["options"], price, wpm, pipeline=pipe, status=r["result"].status,
                          verified=bool(r["check"] and r["check"]["ok"]))
               if r["result"].ok else {"status": r["result"].status, "verified": False})
    sp1 = net1["supplier_products"]
    no_sup = sorted(int(p) for p in set(req1["product_id"]) - set(opts1["product_id"]))
    return {"baseline": base_view, "scenario": held_view, "reoptimised": re_view,
            "orders_lost_in_held_plan": int(len(plan0) - len(held)),
            "products_without_supplier": no_sup,
            "network_single_source_products": int((sp1.groupby("product_id").size() == 1).sum()),
            "baseline_network_single_source_products": int((ctx["net"]["supplier_products"].groupby("product_id").size() == 1).sum()),
            "model_size": r["model_size"]}


# ---------------------------------------------------------------- routing views

def _held_flows(flows: pd.DataFrame, net0: dict, alive: set, dem: pd.DataFrame, factor: float):
    lanes = net0["lanes"].set_index("route_id")
    f = flows.join(lanes[["leg", "from_wh", "to_wh", "region", "mode"]], on="route_id").copy()
    f["alive"] = f["route_id"].astype(int).isin(alive)
    f["kept"] = np.where(f["alive"], f["units"], 0.0)
    into = f["leg"].isin(["inbound", "transfer"])
    for _ in range(4):           # transfer chains settle in a couple of passes
        tot = f[into].groupby(["product_id", "to_wh"])["units"].sum()
        kept = f[into].groupby(["product_id", "to_wh"])["kept"].sum()
        k = (kept / tot).fillna(1.0).to_dict()
        outgoing = f["leg"].isin(["transfer", "outbound"])
        f.loc[outgoing, "kept"] = [u * a * k.get((p, w), 1.0) for u, a, p, w in
                                   zip(f.loc[outgoing, "units"], f.loc[outgoing, "alive"], f.loc[outgoing, "product_id"],
                                       f.loc[outgoing, "from_wh"])]
    out = f[f["leg"] == "outbound"].groupby(["product_id", "region", "mode"])["kept"].sum()
    um = []
    for r in dem.itertuples(index=False):
        got = float(out.get((r.product_id, r.region, r.mode), 0.0))
        miss = r.units * factor - got
        if miss > 1e-6:
            um.append({"product_id": r.product_id, "region": r.region, "mode": r.mode, "units": miss})
    held = f[f["kept"] > 1e-9][["product_id", "route_id"]].assign(units=f.loc[f["kept"] > 1e-9, "kept"])
    return held.reset_index(drop=True), pd.DataFrame(um, columns=["product_id", "region", "mode", "units"])


def _route_view(ev: dict, status=None, verified=None) -> dict:
    out = {k: ev[k] for k in ("demand_units", "delivered_units", "unmet_units", "service_level", "procurement_cost",
                              "transport_cost", "total_cost", "unmet_value", "avg_days_per_delivered_unit", "lanes_used")}
    out["cost_incl_lost_sales"] = round(ev["total_cost"] + ev["unmet_value"], 2)
    if status is not None:
        out.update(status=status, verified=verified)
    return out


def routing(ctx: dict, sh: dict) -> dict:
    ocfg = ctx["ocfg"]
    base = ctx["route"]
    base_view = _route_view(base["optimized"], base["result"].status, bool(base["check"] and base["check"]["ok"]))
    net1, factor = sh["net"], sh["factor"]
    alive = set(net1["lanes"]["route_id"].astype(int))
    hf, hu = _held_flows(base["flows"], ctx["net"], alive, ctx["dem"], factor)
    held_view = _route_view(R.evaluate(hf, hu, ctx["dem"], net1, ocfg["routing"], factor))
    r = PL.routing_case(net1, ctx["dem"], ctx["usage"], ocfg, ocfg["routing"]["objective"], factor, (), with_baseline=False)
    re_view = (_route_view(r["optimized"], r["result"].status, bool(r["check"] and r["check"]["ok"]))
               if r["result"].ok else {"status": r["result"].status, "verified": False})
    return {"baseline": base_view, "scenario": held_view, "reoptimised": re_view, "model_size": r["model_size"]}


# ---------------------------------------------------------------- inventory (live position)

def _stock_metrics(e, sigma, ip, sl, price):
    e, sigma, ip = np.asarray(e, float), np.asarray(sigma, float), np.asarray(ip, float)
    with np.errstate(divide="ignore", invalid="ignore"):
        z = np.where(sigma > 0, (ip - e) / sigma, np.where(ip >= e, np.inf, -np.inf))
    p = np.where(np.isfinite(z), stats.norm.sf(z), (z < 0).astype(float))
    loss = np.where(np.isfinite(z), sigma * (stats.norm.pdf(z) - np.nan_to_num(z) * stats.norm.sf(z)), np.maximum(0, e - ip))
    rop = e + stats.norm.ppf(sl) * sigma
    return {"pairs": int(len(e)), "mean_stockout_probability": round(float(p.mean()), 4) if len(e) else None,
            "pairs_stockout_ge_50pct": int((p >= 0.5).sum()), "expected_units_short": round(float(loss.sum()), 1),
            "lost_sales_value": round(float((loss * price).sum()), 2), "pairs_below_reorder_point": int((ip < rop).sum())}


def inventory(ctx: dict, sh: dict) -> dict:
    d, po = ctx["inv"].copy(), ctx["po"]
    if d.empty:
        return {"note": "no inventory policy rows at the live origin"}
    price = d["product_id"].map(ctx["price"]).fillna(0.0).to_numpy()
    sl = d["service_level"].to_numpy()
    base = _stock_metrics(d["e"], d["sigma"], d["on_hand"] + d["on_order"], sl, price)
    base["phase7_empirical_mean_stockout_probability"] = round(float(d["p_emp"].mean()), 4)
    net1 = sh["net"]
    inb = net1["lanes"][net1["lanes"]["leg"] == "inbound"][["supplier_id", "to_wh", "days"]]
    paths = inb.merge(net1["supplier_products"][["supplier_id", "product_id", "lead_time_days"]], on="supplier_id")
    paths["lead"] = paths["lead_time_days"] + paths["days"]
    best = paths.groupby(["product_id", "to_wh"])["lead"].min()
    prim = paths.set_index(["supplier_id", "product_id", "to_wh"])["lead"]
    lost_po = (po[po["supplier_id"].isin(sh["removed_suppliers"])].groupby(["product_id", "warehouse_id"])["open_units"].sum()
               if sh["removed_suppliers"] else pd.Series(dtype=float))
    E1, S1, IP1, src, P1s = [], [], [], [], []
    rw = ctx["review_weeks"]
    for r in d.itertuples(index=False):
        L = prim.get((r.primary_supplier_id, r.product_id, r.warehouse_id))
        switched = L is None or (isinstance(L, float) and math.isnan(L))
        if switched:
            L = best.get((r.product_id, r.warehouse_id))
        has = L is not None and not (isinstance(L, float) and math.isnan(L))
        if has:
            P1 = int(math.ceil(float(L) / 7)) + rw
            if switched:      # conservative: losing the primary path never shortens the protection period
                P1 = max(P1, int(r.protection_weeks))
        else:                 # no path left: nothing new can arrive within the forecast horizon
            P1 = max(int(r.protection_weeks), ctx["horizon_weeks"])
        scale = (P1 / r.protection_weeks) * sh["factor"]
        E1.append(r.e * scale); S1.append(r.sigma * scale); P1s.append(P1); src.append(has)
        IP1.append(r.on_hand + max(0.0, r.on_order - float(lost_po.get((r.product_id, r.warehouse_id), 0.0))))
    scen = _stock_metrics(E1, S1, IP1, sl, price)
    scen["pairs_without_source"] = int(len(src) - sum(src))
    scen["pairs_with_longer_protection"] = int(sum(p1 > p0 for p1, p0 in zip(P1s, d["protection_weeks"])))
    base["pairs_without_source"] = 0
    return {"baseline": base, "scenario": scen,
            "method": "normal approximation of protection-period demand around the Phase 7 forecast; the same method for both columns"}


# ---------------------------------------------------------------- headline impact table

KPIS = [  # (group, label, section, key, better)
    ("cost", "Procurement cost incl. lost sales", "procurement", "cost_incl_lost_sales", "lower"),
    ("cost", "Routing cost incl. lost sales", "routing", "cost_incl_lost_sales", "lower"),
    ("delivery_time", "Average supply lead time (days)", "procurement", "avg_lead_days", "lower"),
    ("delivery_time", "Average days per delivered unit", "routing", "avg_days_per_delivered_unit", "lower"),
    ("service_level", "Requirement fill rate", "procurement", "fill_rate", "higher"),
    ("service_level", "Customer demand delivered", "routing", "service_level", "higher"),
    ("inventory", "Mean stockout probability (live stock)", "inventory", "mean_stockout_probability", "lower"),
    ("inventory", "Expected units short (live stock)", "inventory", "expected_units_short", "lower"),
    ("inventory", "Live product-warehouse pairs with no supply path", "inventory", "pairs_without_source", "lower"),
    ("supplier_dependency", "Largest supplier's share of units", "procurement", "top_supplier_share", "lower"),
    ("supplier_dependency", "Products bought from one supplier", "procurement", "single_source_products", "lower"),
    ("operational_risk", "Unit-weighted supplier risk score", "procurement", "risk_score_weighted", "lower"),
    ("operational_risk", "Share of units from high/critical-risk suppliers", "procurement", "high_risk_share", "lower"),
]


def impact_table(res: dict) -> list[dict]:
    rows = []
    for grp, label, sec, key, better in KPIS:
        s = res.get(sec, {})
        b, c, o = (s.get(v, {}).get(key) for v in ("baseline", "scenario", "reoptimised"))
        rows.append({"group": grp, "kpi": label, "section": sec, "key": key, "better": better,
                     "baseline": b, "scenario": c, "reoptimised": o,
                     "scenario_change": None if b is None or c is None else round(c - b, 4),
                     "reoptimised_change": None if b is None or o is None else round(o - b, 4)})
    return rows
