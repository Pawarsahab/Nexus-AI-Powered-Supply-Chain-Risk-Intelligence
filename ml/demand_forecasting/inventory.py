"""Inventory policy (FR-E-6), stockout probability (FR-E-7) and redistribution candidates (FR-E-8).

Per product-warehouse pair currently served (share of the product's recent demand > 0):
- protection period P = ceil((supplier lead time + inbound transit days) / 7) + review period, in weeks
  (the same lead time the Phase 3 inventory simulation uses)
- expected lead-time demand E = share x sum of the product forecast over P weeks
- sigma of lead-time demand = E x std of the backtest ratio actual / forecast for P-week demand
- safety stock = z x sigma, reorder point = E + safety stock (z from the service level)
- stockout probability = P(lead-time demand > on hand + on order), from the empirical backtest
  distribution of actual / forecast (not a normal assumption)
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
from scipy import stats
from sqlalchemy import Engine, text


def lead_times(engine: Engine, review_weeks: int) -> pd.DataFrame:
    sql = """SELECT sp.product_id, r.dest_warehouse_id AS warehouse_id, sp.supplier_id,
                    sp.lead_time_days + r.transit_days AS lead_days
             FROM core.supplier_products sp
             JOIN core.transportation_routes r ON r.leg = 'inbound' AND r.origin_supplier_id = sp.supplier_id
             WHERE sp.is_primary"""
    with engine.connect() as conn:
        lt = pd.read_sql(text(sql), conn)
    lt["lead_weeks"] = np.ceil(lt["lead_days"] / 7).astype(int)
    lt["protection_weeks"] = lt["lead_weeks"] + review_weeks
    return lt


def inventory_at(engine: Engine, snapshot_date) -> pd.DataFrame:
    with engine.connect() as conn:
        return pd.read_sql(text("""SELECT product_id, warehouse_id, on_hand, on_order FROM core.inventory
                                   WHERE snapshot_date = :d"""), conn, params={"d": snapshot_date})


def cum_forecast(yhat: np.ndarray, P: int) -> float:
    """Sum of the weekly forecast over P weeks; beyond the horizon, the mean of the last 4 weeks repeats."""
    if P <= yhat.size:
        return float(yhat[:P].sum())
    return float(yhat.sum() + (P - yhat.size) * yhat[-4:].mean())


def policy(product_fc: dict, segments: dict, models: dict, sh: pd.DataFrame, lt: pd.DataFrame, inv: pd.DataFrame,
           dists: dict, cfg: dict, horizon: int) -> pd.DataFrame:
    """product_fc: product_id -> weekly forecast array; sh: product_id, warehouse_id, share."""
    icfg = cfg["inventory"]
    z = float(stats.norm.ppf(icfg["service_level"]))
    d = sh.merge(lt, on=["product_id", "warehouse_id"], how="left").merge(inv, on=["product_id", "warehouse_id"], how="left")
    d[["on_hand", "on_order"]] = d[["on_hand", "on_order"]].fillna(0).astype(int)
    rows = []
    for r in d.itertuples(index=False):
        if r.product_id not in product_fc:
            continue
        seg = segments[r.product_id]
        P = int(r.protection_weeks) if not pd.isna(r.protection_weeks) else None
        ip = r.on_hand + r.on_order
        if r.share <= 0 or P is None:
            if r.on_hand > 0:
                rows.append({"product_id": r.product_id, "warehouse_id": r.warehouse_id, "segment": seg,
                             "model_name": models[seg], "protection_weeks": P or 1, "demand_share": 0.0,
                             "expected_lt_demand": 0.0, "sigma_lt_demand": 0.0, "safety_stock": 0.0,
                             "reorder_point": 0.0, "on_hand": r.on_hand, "on_order": r.on_order,
                             "stockout_probability": None, "days_of_supply": None, "action": "not_served"})
            continue
        E = r.share * cum_forecast(product_fc[r.product_id], P)
        ratios = dists.get((seg, min(P, horizon)))
        if ratios is None or ratios.size < 20:
            ratios = dists.get(("long_tail", min(P, horizon)), np.array([1.0]))
        sigma = float(np.std(ratios)) * E
        ss = z * sigma
        rop = E + ss
        p_out = float(np.mean(ratios * E > ip)) if E > 0 else 0.0
        daily = E / (P * 7)
        rows.append({"product_id": r.product_id, "warehouse_id": r.warehouse_id, "segment": seg,
                     "model_name": models[seg], "protection_weeks": P, "demand_share": round(float(r.share), 4),
                     "expected_lt_demand": E, "sigma_lt_demand": sigma, "safety_stock": ss, "reorder_point": rop,
                     "on_hand": r.on_hand, "on_order": r.on_order, "stockout_probability": p_out,
                     "days_of_supply": (r.on_hand / daily) if daily > 0 else None,
                     "action": "reorder" if ip <= rop else "ok"})
    out = pd.DataFrame(rows)
    out["service_level"] = icfg["service_level"]
    return out


def calibration(chosen_fc: pd.DataFrame, PW: pd.DataFrame, lt: pd.DataFrame, engine: Engine, dists: dict,
                cfg: dict, eval_origins, shares_fn) -> tuple[pd.DataFrame, dict]:
    """Out-of-sample check at backtest origins: predicted stockout probability vs whether demand over the
    protection period actually exceeded the inventory position, and the cycle service level the
    reorder point would have achieved."""
    H = cfg["horizon_weeks"]
    rows = []
    for o in eval_origins:
        g = chosen_fc[chosen_fc["origin"] == o]
        fc = {p: x.sort_values("h")["yhat"].to_numpy() for p, x in g.groupby("product_id")}
        segs = g.drop_duplicates("product_id").set_index("product_id")["segment"].to_dict()
        t = PW.columns.get_loc(o)
        sh = shares_fn(PW, t, cfg["inventory"]["allocation_weeks"])
        inv = inventory_at(engine, (o - pd.Timedelta(days=1)).date())
        pol = policy(fc, segs, {s: "" for s in set(segs.values())}, sh, lt, inv, dists, cfg, H)
        pol = pol[pol["action"] != "not_served"]
        act = PW.iloc[:, t:t + H].to_numpy().cumsum(axis=1)
        idx = {k: i for i, k in enumerate(PW.index)}
        for r in pol.itertuples(index=False):
            P = min(int(r.protection_weeks), H)
            a = act[idx[(r.product_id, r.warehouse_id)], P - 1]
            rows.append({"origin": o, "product_id": r.product_id, "warehouse_id": r.warehouse_id, "segment": r.segment,
                         "p": r.stockout_probability, "event": int(a > r.on_hand + r.on_order),
                         "covered_by_rop": int(a <= r.reorder_point), "expected": r.expected_lt_demand, "actual": a})
    c = pd.DataFrame(rows)
    bins = cfg["inventory"]["calibration_bins"]
    c["bin"] = pd.cut(c["p"], bins, right=False)
    table = c.groupby("bin", observed=True).agg(pairs=("p", "size"), mean_predicted=("p", "mean"),
                                                 observed_rate=("event", "mean")).reset_index()
    table["bin"] = table["bin"].astype(str)
    summary = {"pairs": int(len(c)), "brier": float(((c["p"] - c["event"]) ** 2).mean()),
               "brier_base_rate": float(((c["event"].mean() - c["event"]) ** 2).mean()),
               "mean_predicted": float(c["p"].mean()), "observed_rate": float(c["event"].mean()),
               "cycle_service_level_achieved": float(c["covered_by_rop"].mean()),
               "target_service_level": cfg["inventory"]["service_level"]}
    return table, summary


def redistribution(pol: pd.DataFrame, product_fc: dict, routes: pd.DataFrame, lt: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    """Surplus-to-deficit transfer candidates per product (FR-E-8). Deficit = reorder point minus inventory
    position. Surplus = on hand above max(reorder point, expected demand over the whole horizon);
    stock at warehouses no longer served is all surplus. Cheapest lane first; Phase 9 optimises."""
    rcfg = cfg["redistribution"]
    rows = []
    for pid, g in pol.groupby("product_id"):
        fc13 = product_fc[pid].sum()
        surplus = {}
        for r in g.itertuples(index=False):
            keep = 0.0 if r.action == "not_served" else max(r.reorder_point, r.demand_share * fc13)
            s = int(math.floor(r.on_hand - keep))
            if s >= rcfg["min_units"]:
                surplus[r.warehouse_id] = s
        deficits = {r.warehouse_id: int(math.ceil(r.reorder_point - r.on_hand - r.on_order))
                    for r in g.itertuples(index=False) if r.action == "reorder"}
        deficits = {w: v for w, v in deficits.items() if v >= rcfg["min_units"]}
        if not surplus or not deficits:
            continue
        lanes = routes[routes["origin_warehouse_id"].isin(surplus) & routes["dest_warehouse_id"].isin(deficits)]
        n = 0
        for lane in lanes.sort_values(["cost_per_unit", "transit_days"]).itertuples(index=False):
            f, t = lane.origin_warehouse_id, lane.dest_warehouse_id
            u = min(surplus.get(f, 0), deficits.get(t, 0))
            if u < rcfg["min_units"]:
                continue
            surplus[f] -= u; deficits[t] -= u
            sup_days = lt.loc[(lt["product_id"] == pid) & (lt["warehouse_id"] == t), "lead_days"]
            rows.append({"product_id": pid, "from_warehouse_id": f, "to_warehouse_id": t, "units": u,
                         "route_id": lane.route_id, "transit_days": int(lane.transit_days),
                         "est_cost": round(u * float(lane.cost_per_unit), 2),
                         "faster_than_supplier": bool(len(sup_days) and lane.transit_days < sup_days.iloc[0])})
            n += 1
            if n >= rcfg["max_candidates_per_product"]:
                break
    return pd.DataFrame(rows)


def transfer_routes(engine: Engine) -> pd.DataFrame:
    with engine.connect() as conn:
        return pd.read_sql(text("""SELECT route_id, origin_warehouse_id, dest_warehouse_id, transit_days,
                                          cost_per_unit::float AS cost_per_unit
                                   FROM core.transportation_routes WHERE leg = 'transfer' AND is_active"""), conn)
