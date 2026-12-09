"""Route selection on the supply network with lane capacities (FR-F-3).

A multi-commodity flow over the Phase 8 network for one planning window (default: the replan quarter).
Commodity = product. Each product enters from the suppliers that make it, through inbound lanes to a
warehouse, optionally a transfer, and an outbound lane to the customer region. Outbound flow must use
the shipping mode the customer chose (real), so the optimiser picks carriers within a mode, not a
cheaper mode. Warehouses pass flow through (inventory change over the window is not modelled).

Variables f[p,lane] >= 0 (continuous) and u[p,region,mode] >= 0 (unmet demand).

minimise  sum f x lane cost (+ unit cost on inbound lanes when procurement is included)
          or sum f x transit days (+ supplier lead days)    when objective = time
          + sum u x list price x penalty factor
subject to
    flow_balance       inflow[p,w] = outflow[p,w]
    demand             sum outbound f[p, lanes to (region, mode)] + u = demand[p, region, mode]
    lane_capacity      sum_p f[p,lane] <= weekly capacity x weeks
    supplier_capacity  sum_w f[p, inbound lanes of s] <= capacity_per_month x months
"""

from __future__ import annotations

import pandas as pd

from backend.app.optimization.solver import Model


def arcs(dem: pd.DataFrame, net: dict, drop_carriers=()) -> pd.DataFrame:
    """The lanes each product may use. Inbound only from its suppliers; outbound only to (region, mode)
    pairs it has demand in; every transfer lane."""
    lanes = net["lanes"][~net["lanes"]["carrier"].isin(drop_carriers)]
    sp = net["supplier_products"]
    prods = sorted(dem["product_id"].unique())
    inb = lanes[lanes["leg"] == "inbound"].merge(sp[sp["product_id"].isin(prods)], on="supplier_id")
    tr = lanes[lanes["leg"] == "transfer"].merge(pd.DataFrame({"product_id": prods}), how="cross")
    rm = dem[["product_id", "region", "mode"]].drop_duplicates()
    out = lanes[lanes["leg"] == "outbound"].merge(rm, on=["region", "mode"])
    a = pd.concat([inb, tr, out], ignore_index=True)
    a["arc"] = [f"{r.product_id}_{r.route_id}" for r in a.itertuples(index=False)]
    return a


def build(dem: pd.DataFrame, a: pd.DataFrame, net: dict, rcfg: dict, objective: str = "cost",
          demand_factor: float = 1.0, capacities: bool = True) -> Model:
    m = Model("routing")
    price = net["products"].set_index("product_id")["list_price"]
    months = rcfg["weeks"] / 4.345
    f = {}
    for r in a.itertuples(index=False):
        if objective == "time":
            c = float(r.days) + (float(r.lead_time_days) if r.leg == "inbound" else 0.0)
        else:
            c = float(r.cost) + (float(r.unit_cost) if r.leg == "inbound" and rcfg["include_procurement_cost"] else 0.0)
        f[r.arc] = m.var(f"f|{r.arc}", cost=c)
    by_p = {p: g for p, g in a.groupby("product_id")}
    for p, g in by_p.items():
        whs = set(g["to_wh"].dropna().astype(int)) | set(g["from_wh"].dropna().astype(int))
        for w in sorted(whs):
            inn = g[(g["to_wh"] == w) & g["leg"].isin(["inbound", "transfer"])]["arc"]
            out = g[(g["from_wh"] == w) & g["leg"].isin(["transfer", "outbound"])]["arc"]
            coefs = {f[x]: 1.0 for x in inn}
            for x in out:
                coefs[f[x]] = coefs.get(f[x], 0.0) - 1.0
            m.add("flow_balance", f"p{p} w{w}", coefs, lb=0, ub=0)
    penalty = rcfg["unmet_penalty_factor"] if objective == "cost" else None
    for r in dem.itertuples(index=False):
        g = by_p[r.product_id]
        out = g[(g["leg"] == "outbound") & (g["region"] == r.region) & (g["mode"] == r.mode)]["arc"]
        # time objective: unmet demand must cost more than any path, so it is priced at a large number of days
        pen = float(price.get(r.product_id, 0.0)) * penalty if penalty is not None else 10_000.0
        u = m.var(f"u|{r.product_id}|{r.region}|{r.mode}", cost=pen)
        m.add("demand", f"p{r.product_id} {r.region} {r.mode}", {**{f[x]: 1.0 for x in out}, u: 1.0},
              lb=r.units * demand_factor, ub=r.units * demand_factor)
    if capacities:
        for rid, g in a.groupby("route_id"):
            m.add("lane_capacity", f"route {rid}", {f[x]: 1.0 for x in g["arc"]},
                  ub=float(g["weekly_capacity"].iloc[0]) * rcfg["weeks"])
        inb = a[a["leg"] == "inbound"]
        for (s, p), g in inb.groupby(["supplier_id", "product_id"]):
            m.add("supplier_capacity", f"s{int(s)} p{p}", {f[x]: 1.0 for x in g["arc"]},
                  ub=float(g["capacity_per_month"].iloc[0]) * months)
    return m


def solution(values: dict, a: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    meta = a.set_index("arc")
    fl = [{"product_id": int(meta.at[k[2:], "product_id"]), "route_id": int(meta.at[k[2:], "route_id"]), "units": v}
          for k, v in values.items() if k.startswith("f|") and v > 1e-6]
    um = []
    for k, v in values.items():
        if k.startswith("u|") and v > 1e-6:
            _, p, reg, mode = k.split("|")
            um.append({"product_id": int(p), "region": reg, "mode": mode, "units": v})
    return (pd.DataFrame(fl, columns=["product_id", "route_id", "units"]),
            pd.DataFrame(um, columns=["product_id", "region", "mode", "units"]))


def baseline(dem: pd.DataFrame, net: dict, usage: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Current routing rules applied to the same demand, ignoring capacity: the region's serving
    warehouse; outbound carriers in the proportions actually used for that region and mode in the
    window (cheapest lane if unused); inbound from the primary supplier's lane to that warehouse, else
    the primary's cheapest lane to any warehouse plus the cheapest transfer; else the cheapest supplier."""
    lanes, sp = net["lanes"], net["supplier_products"]
    serve = net["serving"].set_index("region")["warehouse_id"]
    out_l = lanes[lanes["leg"] == "outbound"].merge(usage, on="route_id", how="left").fillna({"units": 0})
    inb = lanes[lanes["leg"] == "inbound"]
    tr = lanes[lanes["leg"] == "transfer"]
    flows, unmet = [], []
    need_wh: dict[tuple, float] = {}
    for r in dem.itertuples(index=False):
        g = out_l[(out_l["region"] == r.region) & (out_l["mode"] == r.mode)]
        if g.empty:
            unmet.append({"product_id": r.product_id, "region": r.region, "mode": r.mode, "units": float(r.units)}); continue
        share = g["units"] / g["units"].sum() if g["units"].sum() > 0 else (g["cost"] == g["cost"].min()).astype(float)
        share = share / share.sum()
        for rid, s in zip(g["route_id"], share):
            if s > 0:
                flows.append({"product_id": r.product_id, "route_id": int(rid), "units": r.units * s})
        w = int(g["from_wh"].iloc[0]) if r.region not in serve.index else int(serve[r.region])
        need_wh[(r.product_id, w)] = need_wh.get((r.product_id, w), 0.0) + r.units
    for (p, w), u in need_wh.items():
        sups = sp[sp["product_id"] == p]
        prim = sups[sups["is_primary"]]["supplier_id"].tolist()
        order = prim + sups.sort_values("unit_cost")["supplier_id"].tolist()
        done = False
        for s in order:
            direct = inb[(inb["supplier_id"] == s) & (inb["to_wh"] == w)].sort_values("cost")
            if len(direct):
                flows.append({"product_id": p, "route_id": int(direct["route_id"].iloc[0]), "units": u}); done = True; break
            via = inb[inb["supplier_id"] == s].merge(tr[tr["to_wh"] == w], left_on="to_wh", right_on="from_wh",
                                                     suffixes=("_i", "_t"))
            if len(via):
                v = via.assign(c=via["cost_i"] + via["cost_t"]).sort_values("c").iloc[0]
                flows.append({"product_id": p, "route_id": int(v["route_id_i"]), "units": u})
                flows.append({"product_id": p, "route_id": int(v["route_id_t"]), "units": u}); done = True; break
        if not done:
            for rr in dem[(dem["product_id"] == p)].itertuples(index=False):
                if serve.get(rr.region) == w:
                    unmet.append({"product_id": p, "region": rr.region, "mode": rr.mode, "units": float(rr.units)})
            flows = [x for x in flows if not (x["product_id"] == p and _to_wh(x["route_id"], lanes) is None
                                              and _from_wh(x["route_id"], lanes) == w)]
    f = pd.DataFrame(flows, columns=["product_id", "route_id", "units"]).groupby(["product_id", "route_id"], as_index=False)["units"].sum()
    return f, pd.DataFrame(unmet, columns=["product_id", "region", "mode", "units"])


def _to_wh(rid, lanes):
    v = lanes.loc[lanes["route_id"] == rid, "to_wh"]
    return None if v.empty or pd.isna(v.iloc[0]) else int(v.iloc[0])


def _from_wh(rid, lanes):
    v = lanes.loc[lanes["route_id"] == rid, "from_wh"]
    return None if v.empty or pd.isna(v.iloc[0]) else int(v.iloc[0])


def evaluate(flows: pd.DataFrame, unmet: pd.DataFrame, dem: pd.DataFrame, net: dict, rcfg: dict,
             demand_factor: float = 1.0) -> dict:
    lanes = net["lanes"].set_index("route_id")
    sp = net["supplier_products"].set_index(["supplier_id", "product_id"])
    price = net["products"].set_index("product_id")["list_price"]
    f = flows.join(lanes[["leg", "supplier_id", "cost", "days"]], on="route_id")
    inb = f[f["leg"] == "inbound"]
    proc = float(sum(r.units * sp.at[(int(r.supplier_id), r.product_id), "unit_cost"] for r in inb.itertuples(index=False)))
    lead = float(sum(r.units * sp.at[(int(r.supplier_id), r.product_id), "lead_time_days"] for r in inb.itertuples(index=False)))
    transport = {leg: round(float((g["units"] * g["cost"]).sum()), 2) for leg, g in f.groupby("leg")}
    total_dem = float(dem["units"].sum() * demand_factor)
    um = float(unmet["units"].sum()) if len(unmet) else 0.0
    delivered = total_dem - um
    unit_days = float((f["units"] * f["days"]).sum()) + lead
    return {"demand_units": round(total_dem, 1), "delivered_units": round(delivered, 1), "unmet_units": round(um, 1),
            "service_level": round(delivered / total_dem, 4) if total_dem else None,
            "procurement_cost": round(proc, 2), "transport_cost": round(sum(transport.values()), 2),
            "transport_by_leg": transport, "total_cost": round(proc + sum(transport.values()), 2),
            "unmet_value": round(float(sum(r.units * price.get(r.product_id, 0.0) for r in unmet.itertuples(index=False))), 2)
            if len(unmet) else 0.0,
            "avg_days_per_delivered_unit": round(unit_days / delivered, 2) if delivered else None,
            "lanes_used": int((flows.groupby("route_id")["units"].sum() > 1e-6).sum()) if len(flows) else 0}
