"""Inputs for the Phase 9 optimisers, read from the database. Synthetic: suppliers, prices, MOQs,
capacities, lanes, purchase orders and inventory (Phase 3). Real: customer demand and list prices."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from sqlalchemy import Engine, text

ROOT = Path(__file__).resolve().parents[3]


def load_config(path: Path | None = None) -> dict:
    return yaml.safe_load((path or ROOT / "configs" / "optimization.yaml").read_text(encoding="utf-8"))


def _q(engine: Engine, sql: str, **p) -> pd.DataFrame:
    with engine.connect() as conn:
        return pd.read_sql(text(sql), conn, params=p)


def network(engine: Engine) -> dict[str, pd.DataFrame]:
    """Static master data shared by all models."""
    return {
        "suppliers": _q(engine, "SELECT supplier_id, code FROM core.suppliers"),
        "supplier_products": _q(engine, """SELECT supplier_id, product_id, unit_cost::float AS unit_cost, lead_time_days,
                                                  moq, capacity_per_month, is_primary FROM core.supplier_products"""),
        "lanes": _q(engine, """SELECT r.route_id, r.leg, r.origin_supplier_id AS supplier_id, r.origin_warehouse_id AS from_wh,
                                      r.dest_warehouse_id AS to_wh, r.dest_region AS region, c.code AS carrier, r.mode,
                                      r.cost_per_unit::float AS cost, r.transit_days AS days,
                                      r.weekly_capacity_units AS weekly_capacity
                               FROM core.transportation_routes r JOIN core.carriers c USING (carrier_id)
                               WHERE r.is_active"""),
        "warehouses": _q(engine, """SELECT warehouse_id, code, capacity_units, holding_cost_per_unit_week::float AS holding_week
                                    FROM core.warehouses"""),
        "serving": _q(engine, "SELECT order_region AS region, warehouse_id FROM core.warehouse_regions"),
        "products": _q(engine, "SELECT product_id, name, list_price::float AS list_price FROM core.products"),
    }


def supplier_lateness(engine: Engine, start, before) -> pd.DataFrame:
    """Late rate and mean days late per supplier from received purchase orders in [start, before).
    Only history before the plan starts is used (no look-ahead). Suppliers without history get the
    overall figures, flagged."""
    d = _q(engine, """SELECT supplier_id, count(*) AS received,
                             avg((received_date > expected_date)::int)::float AS late_rate,
                             coalesce(avg(received_date - expected_date) FILTER (WHERE received_date > expected_date), 0)::float
                                 AS days_late_when_late
                      FROM core.purchase_orders
                      WHERE received_date IS NOT NULL AND order_date >= :a AND order_date < :b
                      GROUP BY supplier_id""", a=start, b=before)
    sup = _q(engine, "SELECT supplier_id FROM core.suppliers")
    out = sup.merge(d, on="supplier_id", how="left")
    w = d["received"].sum()
    overall_rate = float((d["late_rate"] * d["received"]).sum() / w) if w else 0.0
    overall_days = float(d["days_late_when_late"].mean()) if len(d) else 0.0
    out["imputed"] = out["late_rate"].isna()
    out["late_rate"] = out["late_rate"].fillna(overall_rate)
    out["days_late_when_late"] = out["days_late_when_late"].fillna(overall_days)
    out["received"] = out["received"].fillna(0).astype(int)
    out["expected_days_late"] = out["late_rate"] * out["days_late_when_late"]
    return out


def supplier_risk(engine: Engine, at) -> pd.DataFrame:
    """Latest Phase 6 risk score on or before `at` (no look-ahead)."""
    d = _q(engine, """SELECT DISTINCT ON (supplier_id) supplier_id, risk_score::float AS risk_score, risk_category
                      FROM analytics.supplier_risk_scores WHERE as_of_date <= :a
                      ORDER BY supplier_id, as_of_date DESC""", a=at)
    if d.empty:
        d = pd.DataFrame(columns=["supplier_id", "risk_score", "risk_category"])
    return d


def replan_orders(engine: Engine, start, end) -> pd.DataFrame:
    """Purchase orders placed in the replan window (the baseline), with their inbound lane."""
    d = _q(engine, """SELECT po.po_id, po.supplier_id, po.product_id, po.warehouse_id, po.qty AS units,
                             po.unit_price::float AS unit_price_paid, date_trunc('month', po.order_date)::date AS month,
                             r.route_id
                      FROM core.purchase_orders po
                      JOIN core.transportation_routes r ON r.leg = 'inbound' AND r.origin_supplier_id = po.supplier_id
                           AND r.dest_warehouse_id = po.warehouse_id AND r.is_active
                      WHERE po.order_date >= :a AND po.order_date < :b AND po.status <> 'cancelled'""", a=start, b=end)
    d["month"] = pd.to_datetime(d["month"]).dt.strftime("%Y-%m")
    return d


def requirements_from_orders(orders: pd.DataFrame) -> pd.DataFrame:
    return (orders.groupby(["product_id", "warehouse_id", "month"], as_index=False)["units"].sum()
            .rename(columns={"units": "required"}))


def demand(engine: Engine, start, end) -> pd.DataFrame:
    """Real customer demand per product, region and shipping mode (cancelled orders excluded)."""
    return _q(engine, """SELECT oi.product_id, o.order_region AS region, s.shipping_mode AS mode,
                                sum(oi.quantity)::int AS units
                         FROM core.order_items oi JOIN core.orders o USING (order_id)
                         JOIN core.shipments s USING (order_id)
                         WHERE NOT s.is_cancelled AND o.order_ts >= :a AND o.order_ts < :b
                         GROUP BY 1, 2, 3""", a=start, b=end)


def outbound_usage(engine: Engine, start, end) -> pd.DataFrame:
    """Units shipped per outbound lane in the window (synthetic lane link on real shipments)."""
    return _q(engine, """SELECT s.route_id, sum(oi.quantity)::int AS units
                         FROM core.shipments s JOIN core.orders o USING (order_id) JOIN core.order_items oi USING (order_id)
                         WHERE NOT s.is_cancelled AND o.order_ts >= :a AND o.order_ts < :b AND s.route_id IS NOT NULL
                         GROUP BY 1""", a=start, b=end)


def live_state(engine: Engine, as_of, cycle_weeks: int) -> dict[str, pd.DataFrame]:
    """Phase 7 live policy, forecasts and stock at the live origin."""
    pol = _q(engine, """SELECT product_id, warehouse_id, segment, demand_share::float AS share, reorder_point::float AS rop,
                               expected_lt_demand::float AS e_lt, on_hand, on_order, action,
                               stockout_probability::float AS p_out, (components->>'lead_days')::int AS primary_lead_days
                        FROM analytics.inventory_policy WHERE as_of_date = :a""", a=as_of)
    fc = _q(engine, """SELECT product_id, warehouse_id, horizon_days, yhat::float AS yhat FROM ml.inventory_forecasts
                       WHERE forecast_origin = :a""", a=as_of)
    snap = pd.Timestamp(as_of) - pd.Timedelta(days=1)
    stock = _q(engine, "SELECT warehouse_id, sum(on_hand)::int AS on_hand FROM core.inventory WHERE snapshot_date = :d "
                       "GROUP BY 1", d=snap.date())
    wfc = fc[fc["warehouse_id"].notna()].copy()
    wfc["warehouse_id"] = wfc["warehouse_id"].astype(int)
    cyc = (wfc[wfc["horizon_days"] <= 7 * cycle_weeks].groupby(["product_id", "warehouse_id"])["yhat"].sum()
           .rename("cycle_demand").reset_index())
    pfc = fc[fc["warehouse_id"].isna()].groupby("product_id")["yhat"].sum().rename("horizon_demand").reset_index()
    return {"policy": pol, "cycle": cyc, "product_horizon": pfc, "stock": stock}


def live_requirements(state: dict, as_of) -> pd.DataFrame:
    """Order quantity per reorder pair, up to reorder point + one order cycle of forecast demand, in two
    monthly buckets: the shortfall below the reorder point is urgent (this month's supplier capacity);
    the cycle stock above it can be produced in the following month."""
    pol = state["policy"]
    r = pol[pol["action"] == "reorder"].merge(state["cycle"], on=["product_id", "warehouse_id"], how="left")
    r["cycle_demand"] = r["cycle_demand"].fillna(0.0)
    ip = r["on_hand"] + r["on_order"]
    total = np.ceil(r["rop"] + r["cycle_demand"] - ip).clip(lower=0)
    urgent = np.ceil(r["rop"] - ip).clip(lower=0).clip(upper=total)
    m0 = pd.Timestamp(as_of).strftime("%Y-%m")
    m1 = (pd.Timestamp(as_of) + pd.offsets.MonthBegin(1)).strftime("%Y-%m")
    rows = []
    for _k, x in r.assign(urgent=urgent.astype(int), cycle=(total - urgent).astype(int)).iterrows():
        if x["urgent"] > 0:
            rows.append({"product_id": int(x["product_id"]), "warehouse_id": int(x["warehouse_id"]), "month": m0,
                         "required": int(x["urgent"]), "bucket": "urgent"})
        if x["cycle"] > 0:
            rows.append({"product_id": int(x["product_id"]), "warehouse_id": int(x["warehouse_id"]), "month": m1,
                         "required": int(x["cycle"]), "bucket": "cycle"})
    return pd.DataFrame(rows, columns=["product_id", "warehouse_id", "month", "required", "bucket"])


def greedy_transfers(engine: Engine, as_of) -> pd.DataFrame:
    """Phase 7 redistribution candidates (cheapest lane first), the transfer baseline."""
    return _q(engine, """SELECT product_id, from_warehouse_id AS from_wh, to_warehouse_id AS to_wh, units, route_id
                         FROM analytics.redistribution_candidates WHERE as_of_date = :a""", a=as_of)
