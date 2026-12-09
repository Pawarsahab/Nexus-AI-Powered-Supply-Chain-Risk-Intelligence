"""Independent constraint checks (FR-F-6).

These functions read only the input tables and the proposed plan (a DataFrame). They share no code
with the model builders, so a modelling mistake is not repeated by the check. Every check returns
violations (empty when the plan is valid) and the slack of each constraint family, which the report
shows next to the plan (FR-F-5). Baseline plans go through the same checks.
"""

from __future__ import annotations

import pandas as pd


def _v(kind: str, where: str, value: float, limit: float) -> dict:
    return {"constraint": kind, "where": where, "value": round(float(value), 3), "limit": round(float(limit), 3)}


def _slack(name: str, used: pd.Series, cap: pd.Series) -> dict:
    if used.empty:
        return {"family": name, "rows": 0}
    util = used / cap
    i = util.idxmax()
    return {"family": name, "rows": int(len(used)), "max_utilisation": round(float(util.max()), 4),
            "tightest": " ".join(map(str, i)) if isinstance(i, tuple) else str(i), "min_slack_units": round(float((cap - used).min()), 2),
            "binding_rows": int((util >= 0.999).sum())}


def procurement(plan: pd.DataFrame, req: pd.DataFrame, net: dict, params: dict, tol: float = 1e-3,
                lead_ok: pd.DataFrame | None = None, risk: pd.DataFrame | None = None,
                shortfall: pd.DataFrame | None = None) -> dict:
    """params: weeks_per_month, budget (or None), max_high_risk_share (or None), dropped_suppliers.
    shortfall: declared unmet requirement (product_id, warehouse_id, month, units) of a shortfall plan;
    the demand check then requires delivered + declared shortfall >= requirement."""
    viol, slack = [], []
    sp = net["supplier_products"].set_index(["supplier_id", "product_id"])
    lanes = net["lanes"].set_index("route_id")
    p = plan.copy()
    # integrality, sign, existence of the supplier-product link and the lane
    for r in p.itertuples(index=False):
        where = f"s{r.supplier_id} p{r.product_id} w{r.warehouse_id} {r.month}"
        if r.units < 0 or abs(r.units - round(r.units)) > tol:
            viol.append(_v("integer_non_negative", where, r.units, 0))
        if (r.supplier_id, r.product_id) not in sp.index:
            viol.append(_v("supplier_makes_product", where, 0, 1)); continue
        if r.route_id not in lanes.index or lanes.at[r.route_id, "leg"] != "inbound" \
                or lanes.at[r.route_id, "supplier_id"] != r.supplier_id or lanes.at[r.route_id, "to_wh"] != r.warehouse_id:
            viol.append(_v("lane_matches_order", where, 0, 1)); continue
        moq = sp.at[(r.supplier_id, r.product_id), "moq"]
        if 0 < r.units < moq - tol:
            viol.append(_v("moq", where, r.units, moq))
        if r.supplier_id in params.get("dropped_suppliers", ()):
            viol.append(_v("supplier_unavailable", where, r.units, 0))
    # demand, cumulative: received so far (+ declared shortfall) covers the requirement so far
    months = sorted(set(req["month"]) | set(p["month"]))
    got = p.groupby(["product_id", "warehouse_id", "month"])["units"].sum()
    short = (shortfall.groupby(["product_id", "warehouse_id", "month"])["units"].sum()
             if shortfall is not None and len(shortfall) else pd.Series(dtype=float))
    rq = req.groupby(["product_id", "warehouse_id", "month"])["required"].sum()
    for (pr, w) in sorted(set(zip(req["product_id"], req["warehouse_id"]))):
        c_got = c_req = 0.0
        for mo in months:
            c_got += got.get((pr, w, mo), 0) + short.get((pr, w, mo), 0)
            c_req += rq.get((pr, w, mo), 0)
            if c_got < c_req - tol:
                viol.append(_v("demand", f"p{pr} w{w} up to {mo}", c_got, c_req))
    # supplier capacity per month
    used = p.groupby(["supplier_id", "product_id", "month"])["units"].sum()
    cap = pd.Series([sp.at[(s, pr), "capacity_per_month"] for s, pr, _ in used.index], index=used.index, dtype=float)
    for i in used.index[used > cap + tol]:
        viol.append(_v("supplier_capacity", f"s{i[0]} p{i[1]} {i[2]}", used[i], cap[i]))
    slack.append(_slack("supplier_capacity", used, cap))
    # lane capacity per month
    used = p.groupby(["route_id", "month"])["units"].sum()
    cap = pd.Series([lanes.at[rid, "weekly_capacity"] * params["weeks_per_month"] for rid, _ in used.index],
                    index=used.index, dtype=float)
    for i in used.index[used > cap + tol]:
        viol.append(_v("lane_capacity", f"route {i[0]} {i[1]}", used[i], cap[i]))
    slack.append(_slack("lane_capacity", used, cap))
    # lead time rule
    if lead_ok is not None and len(p):
        q = p.merge(lead_ok, on=["supplier_id", "product_id", "warehouse_id"], how="left")
        for r in q[(q["lead_ok"] == False) & (q["units"] > 0)].itertuples(index=False):  # noqa: E712
            viol.append(_v("lead_time", f"s{r.supplier_id} p{r.product_id} w{r.warehouse_id} {r.month}", r.lead_days,
                           r.ref_lead))
    # budget (cash: unit cost + lane cost)
    spend = float(sum(r.units * (sp.at[(r.supplier_id, r.product_id), "unit_cost"] + lanes.at[r.route_id, "cost"])
                      for r in p.itertuples(index=False) if (r.supplier_id, r.product_id) in sp.index
                      and r.route_id in lanes.index))
    if params.get("budget") is not None:
        if spend > params["budget"] + tol:
            viol.append(_v("budget", "total spend", spend, params["budget"]))
        slack.append({"family": "budget", "rows": 1, "max_utilisation": round(spend / params["budget"], 4),
                      "min_slack_units": round(params["budget"] - spend, 2), "binding_rows": int(spend >= 0.999 * params["budget"])})
    # risk cap
    if params.get("max_high_risk_share") is not None and risk is not None and len(p):
        hr = set(risk.loc[risk["risk_category"].isin(["high", "critical"]), "supplier_id"])
        share = p.loc[p["supplier_id"].isin(hr), "units"].sum() / p["units"].sum()
        if share > params["max_high_risk_share"] + 1e-6:
            viol.append(_v("risk_cap", "high-risk share", share, params["max_high_risk_share"]))
    return {"ok": not viol, "violations": viol, "slack": slack, "checked_rows": int(len(p))}


def transfers(plan: pd.DataFrame, need: pd.DataFrame, net: dict, wh_stock: pd.DataFrame, params: dict,
              tol: float = 1e-3) -> dict:
    """need: product_id, warehouse_id, surplus, deficit, primary_lead_days. plan: product_id, route_id, from_wh, to_wh, units."""
    viol, slack = [], []
    lanes = net["lanes"].set_index("route_id")
    n = need.set_index(["product_id", "warehouse_id"])
    for r in plan.itertuples(index=False):
        where = f"p{r.product_id} {r.from_wh}->{r.to_wh}"
        if r.route_id not in lanes.index or lanes.at[r.route_id, "leg"] != "transfer" \
                or lanes.at[r.route_id, "from_wh"] != r.from_wh or lanes.at[r.route_id, "to_wh"] != r.to_wh:
            viol.append(_v("lane_matches_transfer", where, 0, 1)); continue
        if r.units < params["min_units"] - tol:
            viol.append(_v("min_lot", where, r.units, params["min_units"]))
        if params.get("require_faster_than_supplier"):
            lead = n["primary_lead_days"].get((r.product_id, r.to_wh))
            if lead is not None and not pd.isna(lead) and lanes.at[r.route_id, "days"] >= lead:
                viol.append(_v("lead_time", where, lanes.at[r.route_id, "days"], lead))
    out = plan.groupby(["product_id", "from_wh"])["units"].sum()
    av = pd.Series([n["surplus"].get(i, 0) for i in out.index], index=out.index, dtype=float)
    for i in out.index[out > av + tol]:
        viol.append(_v("stock_availability", f"p{i[0]} w{i[1]}", out[i], av[i]))
    slack.append(_slack("stock_availability", out, av.replace(0, 1e-9)))
    inn = plan.groupby(["product_id", "to_wh"])["units"].sum()
    de = pd.Series([n["deficit"].get(i, 0) for i in inn.index], index=inn.index, dtype=float)
    for i in inn.index[inn > de + tol]:
        viol.append(_v("no_overfill", f"p{i[0]} w{i[1]}", inn[i], de[i]))
    room = net["warehouses"].set_index("warehouse_id")["capacity_units"] - \
        wh_stock.set_index("warehouse_id")["on_hand"].reindex(net["warehouses"]["warehouse_id"]).fillna(0).values
    wi = plan.groupby("to_wh")["units"].sum()
    for w in wi.index[wi > room.reindex(wi.index) + tol]:
        viol.append(_v("warehouse_capacity", f"w{w}", wi[w], room[w]))
    slack.append(_slack("warehouse_capacity", wi, room.reindex(wi.index).astype(float)))
    lu = plan.groupby("route_id")["units"].sum()
    lc = pd.Series([lanes.at[i, "weekly_capacity"] * params["planning_weeks"] for i in lu.index], index=lu.index, dtype=float)
    for i in lu.index[lu > lc + tol]:
        viol.append(_v("lane_capacity", f"route {i}", lu[i], lc[i]))
    slack.append(_slack("lane_capacity", lu, lc))
    return {"ok": not viol, "violations": viol, "slack": slack, "checked_rows": int(len(plan))}


def routing(flows: pd.DataFrame, unmet: pd.DataFrame, dem: pd.DataFrame, net: dict, params: dict,
            tol: float = 1e-3) -> dict:
    """flows: product_id, route_id, units (lane flows for the whole window); unmet: product_id, region, mode, units.
    Checks: products only enter from suppliers that make them, flow balance at every warehouse per
    product, shipping mode kept, demand = delivered + unmet, lane and supplier capacity."""
    viol, slack = [], []
    lanes = net["lanes"].set_index("route_id")
    sp = net["supplier_products"].set_index(["supplier_id", "product_id"])
    f = flows.join(lanes[["leg", "supplier_id", "from_wh", "to_wh", "region", "mode", "weekly_capacity", "carrier"]],
                   on="route_id")
    if (f["units"] < -tol).any():
        viol.append(_v("non_negative", "flows", f["units"].min(), 0))
    dropped = set(params.get("dropped_carriers", ()))
    for r in f[f["carrier"].isin(dropped) & (f["units"] > tol)].itertuples(index=False):
        viol.append(_v("carrier_unavailable", f"route {r.route_id}", r.units, 0))
    inb = f[f["leg"] == "inbound"]
    for r in inb.itertuples(index=False):
        if (int(r.supplier_id), r.product_id) not in sp.index and r.units > tol:
            viol.append(_v("supplier_makes_product", f"s{int(r.supplier_id)} p{r.product_id}", r.units, 0))
    # flow balance per product and warehouse
    inflow = pd.concat([inb.groupby(["product_id", "to_wh"])["units"].sum(),
                        f[f["leg"] == "transfer"].groupby(["product_id", "to_wh"])["units"].sum()]).groupby(level=[0, 1]).sum()
    outflow = f[f["leg"].isin(["transfer", "outbound"])].groupby(["product_id", "from_wh"])["units"].sum()
    inflow.index.names = outflow.index.names = ["product_id", "wh"]
    bal = inflow.sub(outflow, fill_value=0)
    for i in bal.index[bal.abs() > tol * 10]:
        viol.append(_v("flow_balance", f"p{i[0]} w{int(i[1])}", bal[i], 0))
    # demand per product, region and mode
    out = f[f["leg"] == "outbound"].groupby(["product_id", "region", "mode"])["units"].sum()
    um = unmet.set_index(["product_id", "region", "mode"])["units"] if len(unmet) else pd.Series(dtype=float)
    d = dem.set_index(["product_id", "region", "mode"])["units"] * params.get("demand_factor", 1.0)
    for i in out.index.difference(d.index):
        if out[i] > tol:
            viol.append(_v("delivers_only_demanded_mode", f"p{i[0]} {i[1]} {i[2]}", out[i], 0))
    tot = out.reindex(d.index).fillna(0) + um.reindex(d.index).fillna(0)
    for i in d.index[(tot - d).abs() > tol * 10]:
        viol.append(_v("demand", f"p{i[0]} {i[1]} {i[2]}", tot[i], d[i]))
    # capacities
    lu = f.groupby("route_id")["units"].sum()
    lc = pd.Series([lanes.at[i, "weekly_capacity"] * params["weeks"] for i in lu.index], index=lu.index, dtype=float)
    for i in lu.index[lu > lc + tol]:
        viol.append(_v("lane_capacity", f"route {i}", lu[i], lc[i]))
    slack.append(_slack("lane_capacity", lu, lc))
    su = inb.groupby(["supplier_id", "product_id"])["units"].sum()
    if len(su):
        su.index = pd.MultiIndex.from_tuples([(int(a), b) for a, b in su.index])
    sc = pd.Series([sp.at[i, "capacity_per_month"] * params["months"] if i in sp.index else 0 for i in su.index],
                   index=su.index, dtype=float)
    for i in su.index[su > sc + tol]:
        viol.append(_v("supplier_capacity", f"s{i[0]} p{i[1]}", su[i], sc[i]))
    slack.append(_slack("supplier_capacity", su, sc.replace(0, 1e-9)))
    return {"ok": not viol, "violations": viol, "slack": slack, "checked_rows": int(len(f))}
