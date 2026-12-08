"""Feature building for the shipment delay model (FR-B-1, FR-B-2).

Prediction time is when the order is placed. Every feature is built from values known at that
moment; customer history uses only shipments delivered strictly before the order date.
The synthetic demo target (configs/delay_model.yaml: demo_target) is built here too, kept in its
own column `is_late_demo`, and never touches `is_late`.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from sqlalchemy import Engine, text

ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "configs" / "delay_model.yaml"


def load_config(path: Path = CONFIG_PATH) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def feature_lists(cfg: dict, target: str) -> tuple[list[str], list[str]]:
    """(categorical, numeric) feature names for target 'real' or 'demo'."""
    f = cfg["features"]
    cat, num = list(f["real"]["categorical"]), list(f["real"]["numeric"])
    if target == "demo":
        cat += list(f["demo_extra"]["categorical"])
        num += list(f["demo_extra"]["numeric"])
    return cat, num


_BASE_SQL = """
WITH items AS (
    SELECT oi.order_id, sum(oi.quantity) AS units, count(*) AS order_lines, sum(oi.net_amount) AS order_value,
           avg(oi.discount_rate) AS avg_discount_rate, max(oi.unit_price) AS max_unit_price,
           CASE WHEN count(DISTINCT c.department_id) = 1 THEN min(d.name) ELSE 'Mixed' END AS main_department
    FROM core.order_items oi JOIN core.products p USING (product_id)
    JOIN core.product_categories c USING (category_id) JOIN core.departments d USING (department_id)
    GROUP BY oi.order_id)
SELECT s.shipment_id, s.order_id, o.customer_id, o.order_ts, s.shipping_mode, o.market, o.order_region,
       cu.segment AS customer_segment, o.payment_type, s.promised_transit_days,
       i.units, i.order_lines, i.order_value, i.avg_discount_rate, i.max_unit_price, i.main_department,
       -- outcome columns: used only for the label and for strictly-prior customer history
       s.is_cancelled, s.is_late, s.actual_transit_days, s.actual_date,
       -- synthetic network (demo target only)
       ca.code AS carrier_code, w.code AS warehouse_code, s.route_id, r.distance_km AS route_distance_km,
       r.weekly_capacity_units, s.freight_cost
FROM core.shipments s
JOIN core.orders o USING (order_id)
JOIN core.customers cu ON cu.customer_id = o.customer_id
JOIN items i ON i.order_id = s.order_id
LEFT JOIN core.carriers ca ON ca.carrier_id = s.carrier_id
LEFT JOIN core.warehouses w ON w.warehouse_id = s.warehouse_id
LEFT JOIN core.transportation_routes r ON r.route_id = s.route_id
ORDER BY s.shipment_id
"""


def load_base(engine: Engine) -> pd.DataFrame:
    with engine.connect() as conn:
        df = pd.read_sql(text(_BASE_SQL), conn)
    for c in ("order_value", "avg_discount_rate", "max_unit_price", "route_distance_km", "freight_cost"):
        df[c] = df[c].astype(float)
    df["order_ts"] = pd.to_datetime(df["order_ts"]).astype("datetime64[us]")
    df["actual_date"] = pd.to_datetime(df["actual_date"]).astype("datetime64[us]")
    return df


def add_time_features(df: pd.DataFrame) -> pd.DataFrame:
    df["order_date"] = df["order_ts"].dt.normalize()
    df["order_hour"] = df["order_ts"].dt.hour
    df["order_month"] = df["order_ts"].dt.month
    df["order_dow"] = df["order_ts"].dt.day_name().str[:3]
    df["same_day_after_noon"] = ((df["shipping_mode"] == "Same Day") & (df["order_hour"] >= 12)).astype(int)
    return df


def add_customer_history(df: pd.DataFrame) -> pd.DataFrame:
    """Prior orders (placed strictly earlier) and prior late rate over shipments delivered strictly
    before the order date. Never uses the order's own outcome or any later outcome."""
    df = df.sort_values(["order_ts", "order_id"]).copy()
    # orders placed strictly before: rank by timestamp within customer, ties share the lower count
    df["customer_prior_orders"] = (df.groupby("customer_id")["order_ts"].rank(method="min") - 1).astype(int)

    done = df.loc[~df["is_cancelled"], ["customer_id", "actual_date", "is_late"]].sort_values("actual_date")
    done = done.groupby(["customer_id", "actual_date"], as_index=False).agg(n=("is_late", "size"), late=("is_late", "sum"))
    done[["cum_n", "cum_late"]] = done.groupby("customer_id")[["n", "late"]].cumsum()
    done = done.sort_values("actual_date")
    left = df[["order_id", "customer_id", "order_date"]].sort_values("order_date")
    m = pd.merge_asof(left, done[["customer_id", "actual_date", "cum_n", "cum_late"]].rename(
        columns={"actual_date": "order_date"}), on="order_date", by="customer_id", allow_exact_matches=False)
    m["customer_prior_late_rate"] = m["cum_late"] / m["cum_n"]
    df = df.merge(m[["order_id", "customer_prior_late_rate"]], on="order_id", how="left")
    return df.sort_values("shipment_id").reset_index(drop=True)


def add_route_utilisation(df: pd.DataFrame) -> pd.DataFrame:
    """Previous ISO week's units on the shipment's route divided by its weekly capacity (synthetic
    capacity, real volumes). The order's own week is not used, so no same-week future orders leak in."""
    wk = df["order_ts"].dt.to_period("W-SUN").dt.start_time
    vol = df.assign(week=wk).groupby(["route_id", "week"])["units"].sum().rename("units_week").reset_index()
    vol["week"] = vol["week"] + pd.Timedelta(days=7)          # becomes the "previous week" of the next week
    df = df.assign(week=wk).merge(vol, on=["route_id", "week"], how="left")
    df["route_prev_week_utilisation"] = df["units_week"].fillna(0) / df["weekly_capacity_units"]
    return df.drop(columns=["week", "units_week"]).sort_values("shipment_id").reset_index(drop=True)


def add_demo_target(df: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    """SYNTHETIC demo target: real actual transit days plus a generated extra delay whose probability
    depends on carrier, route distance, previous-week route utilisation and peak season."""
    d = cfg["demo_target"]
    logit = (d["base_logit"]
             + df["carrier_code"].map(d["carrier_effect"]).fillna(0.0)
             + d["per_1000_km"] * df["route_distance_km"] / 1000.0
             + d["per_utilisation"] * df["route_prev_week_utilisation"]
             + np.where(df["order_month"].isin(d["peak_months"]), d["peak_month_effect"], 0.0))
    p = 1 / (1 + np.exp(-logit))
    rng = np.random.default_rng(np.random.SeedSequence([cfg["seed"], 5_001]))   # own stream, order = shipment_id
    order = np.argsort(df["shipment_id"].to_numpy())
    u, extra_pick = np.empty(len(df)), np.empty(len(df), dtype=int)
    u[order] = rng.random(len(df))
    extra_pick[order] = rng.choice(d["extra_days"], size=len(df), p=d["extra_days_p"])
    extra = np.where(u < p, extra_pick, 0)
    df["demo_extra_delay_prob"] = p.round(6)
    df["demo_extra_days"] = extra
    df["is_late_demo"] = ((df["actual_transit_days"] + extra) > df["promised_transit_days"]).astype(int)
    df.loc[df["is_cancelled"], "is_late_demo"] = 0
    return df


def build_dataset(engine: Engine, cfg: dict | None = None) -> pd.DataFrame:
    cfg = cfg or load_config()
    df = load_base(engine)
    df = add_time_features(df)
    df = add_customer_history(df)
    df = add_route_utilisation(df)
    if cfg["demo_target"]["enabled"]:
        df = add_demo_target(df, cfg)
    return df


def split(df: pd.DataFrame, cfg: dict) -> dict[str, pd.DataFrame]:
    """Time-based train / validation / test on delivered shipments (FR-B-3)."""
    d = df[~df["is_cancelled"]]
    t1, t2 = pd.Timestamp(cfg["split"]["train_end"]), pd.Timestamp(cfg["split"]["valid_end"])
    return {"train": d[d["order_ts"] < t1], "valid": d[(d["order_ts"] >= t1) & (d["order_ts"] < t2)],
            "test": d[d["order_ts"] >= t2]}
