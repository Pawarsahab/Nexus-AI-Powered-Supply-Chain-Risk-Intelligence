"""Inventory allocation and transfers between warehouses (FR-F-2), at the live as-of date.

Surplus and deficit use the Phase 7 definitions:
    deficit[p,w] = reorder point - (on hand + on order)       for pairs flagged "reorder"
    surplus[p,w] = on hand - max(reorder point, share x 13-week forecast); all stock at a warehouse whose
                   products no longer sell there is surplus

Decision: t[p,lane] units moved (integer), z[p,lane] = 1 if the lane is used, u[p,w] deficit left uncovered.

minimise   sum t x lane cost per unit + sum u x stockout penalty (list price x factor)
subject to
    stock_availability  sum_out t[p,.] <= surplus[p,from]
    deficit             sum_in t[p,.] + u[p,w] >= deficit[p,w]
    no_overfill         sum_in t[p,.] <= deficit[p,w]
    warehouse_capacity  sum_p sum_in t <= capacity - current stock of the destination
    lane_capacity       sum_p t[p,lane] <= weekly capacity x planning weeks
    min_lot             t >= min_units x z,  t <= big x z
    lead_time           t = 0 on lanes no faster than the destination's supplier lead time
Uncovered deficit is left to the purchase-order plan.
"""

from __future__ import annotations

import math

import pandas as pd

from backend.app.optimization.solver import Model


def needs(state: dict, min_units: int) -> pd.DataFrame:
    pol = state["policy"].merge(state["product_horizon"], on="product_id", how="left")
    pol["horizon_demand"] = pol["horizon_demand"].fillna(0.0)
    keep = pol.apply(lambda r: 0.0 if r["action"] == "not_served" else max(r["rop"], r["share"] * r["horizon_demand"]),
                     axis=1)
    pol["surplus"] = [s if s >= min_units else 0 for s in (pol["on_hand"] - keep).apply(lambda v: int(math.floor(v)))]
    de = (pol["rop"] - pol["on_hand"] - pol["on_order"]).apply(lambda v: int(math.ceil(v)))
    pol["deficit"] = [d if (a == "reorder" and d >= min_units) else 0 for d, a in zip(de, pol["action"])]
    return pol[["product_id", "warehouse_id", "surplus", "deficit", "primary_lead_days", "action"]]


def candidate_lanes(need: pd.DataFrame, net: dict, tcfg: dict) -> pd.DataFrame:
    lanes = net["lanes"]
    tr = lanes[lanes["leg"] == "transfer"][["route_id", "from_wh", "to_wh", "carrier", "mode", "cost", "days",
                                            "weekly_capacity"]]
    src = need.loc[need["surplus"] > 0, ["product_id", "warehouse_id", "surplus"]].rename(columns={"warehouse_id": "from_wh"})
    dst = need.loc[need["deficit"] > 0, ["product_id", "warehouse_id", "deficit", "primary_lead_days"]] \
        .rename(columns={"warehouse_id": "to_wh"})
    c = src.merge(dst, on="product_id").merge(tr, on=["from_wh", "to_wh"])
    c["faster"] = c["days"] < c["primary_lead_days"].fillna(10 ** 6)
    c["lead_ok"] = c["faster"] | (not tcfg["require_faster_than_supplier"])
    c["arc"] = [f"{r.product_id}_{r.route_id}" for r in c.itertuples(index=False)]
    return c.sort_values(["product_id", "route_id"]).reset_index(drop=True)


def build(need: pd.DataFrame, cand: pd.DataFrame, net: dict, stock: pd.DataFrame, tcfg: dict) -> Model:
    m = Model("transfers")
    price = net["products"].set_index("product_id")["list_price"]
    t = {}
    for r in cand.itertuples(index=False):
        big = int(min(r.surplus, r.deficit))
        tv = m.var(f"t|{r.arc}", ub=big, integer=True, cost=r.cost)
        zv = m.var(f"z|{r.arc}", ub=1, integer=True)
        t[r.arc] = tv
        m.add("min_lot", f"min {r.arc}", {tv: 1, zv: -tcfg["min_units"]}, lb=0)
        m.add("min_lot", f"link {r.arc}", {tv: 1, zv: -big}, ub=0)
        if not r.lead_ok:
            m.add("lead_time", r.arc, {tv: 1}, ub=0)
    for (p, f), g in cand.groupby(["product_id", "from_wh"]):
        m.add("stock_availability", f"p{p} w{f}", {t[a]: 1 for a in g["arc"]}, ub=int(g["surplus"].iloc[0]))
    for r in need[need["deficit"] > 0].itertuples(index=False):
        g = cand[(cand["product_id"] == r.product_id) & (cand["to_wh"] == r.warehouse_id)]
        uv = m.var(f"u|{r.product_id}|{r.warehouse_id}", cost=float(price.get(r.product_id, 0.0)) * tcfg["stockout_penalty_factor"])
        m.add("deficit", f"p{r.product_id} w{r.warehouse_id}", {**{t[a]: 1 for a in g["arc"]}, uv: 1}, lb=r.deficit)
        if len(g):
            m.add("no_overfill", f"p{r.product_id} w{r.warehouse_id}", {t[a]: 1 for a in g["arc"]}, ub=r.deficit)
    room = (net["warehouses"].set_index("warehouse_id")["capacity_units"]
            - stock.set_index("warehouse_id")["on_hand"].reindex(net["warehouses"]["warehouse_id"]).fillna(0).values)
    for w, g in cand.groupby("to_wh"):
        m.add("warehouse_capacity", f"w{w}", {t[a]: 1 for a in g["arc"]}, ub=float(room[w]))
    for rid, g in cand.groupby("route_id"):
        m.add("lane_capacity", f"route {rid}", {t[a]: 1 for a in g["arc"]},
              ub=float(g["weekly_capacity"].iloc[0]) * tcfg["planning_weeks"])
    return m


def plan_from(values: dict, cand: pd.DataFrame) -> pd.DataFrame:
    meta = cand.set_index("arc")
    rows = [{"product_id": int(meta.at[k[2:], "product_id"]), "route_id": int(meta.at[k[2:], "route_id"]),
             "from_wh": int(meta.at[k[2:], "from_wh"]), "to_wh": int(meta.at[k[2:], "to_wh"]), "units": int(round(v))}
            for k, v in values.items() if k.startswith("t|") and v > 0.5]
    return pd.DataFrame(rows, columns=["product_id", "route_id", "from_wh", "to_wh", "units"])


def evaluate(plan: pd.DataFrame, need: pd.DataFrame, net: dict, tcfg: dict) -> dict:
    lanes = net["lanes"].set_index("route_id")
    price = net["products"].set_index("product_id")["list_price"]
    d = need[need["deficit"] > 0].set_index(["product_id", "warehouse_id"])["deficit"]
    got = plan.groupby(["product_id", "to_wh"])["units"].sum() if len(plan) else pd.Series(dtype=float)
    covered = pd.concat([d, got.reindex(d.index).fillna(0)], axis=1, keys=["d", "g"]).min(axis=1)
    left = d - covered
    pen = float(sum(left[i] * price.get(i[0], 0.0) * tcfg["stockout_penalty_factor"] for i in left.index))
    cost = float(sum(r.units * lanes.at[r.route_id, "cost"] for r in plan.itertuples(index=False)))
    days = (float(sum(r.units * lanes.at[r.route_id, "days"] for r in plan.itertuples(index=False)) / plan["units"].sum())
            if len(plan) else None)
    return {"transfers": int(len(plan)), "units_moved": int(plan["units"].sum()) if len(plan) else 0,
            "transfer_cost": round(cost, 2), "deficit_units": int(d.sum()), "deficit_covered": int(covered.sum()),
            "coverage": round(float(covered.sum() / d.sum()), 4) if d.sum() else None,
            "uncovered_penalty": round(pen, 2), "total_cost": round(cost + pen, 2),
            "avg_transit_days": round(days, 2) if days is not None else None}
