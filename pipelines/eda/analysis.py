"""Phase 4 exploratory analysis. Every function reads the database and returns plain results
(DataFrames and dicts) so the report, the charts and the tests use the same numbers.

Each section states the origin of its data: shipment and demand analyses use real DataCo data;
supplier, logistics-cost and inventory analyses use synthetic data and are labelled so.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from scipy import stats
from sqlalchemy import Engine, text
from statsmodels.tsa.seasonal import STL

BREAK_MONTH = "2017-10-01"   # structural break found in Phase 2 (limitation L4)


def read(engine: Engine, sql: str, **params) -> pd.DataFrame:
    with engine.connect() as conn:
        return pd.read_sql(text(sql), conn, params=params)


# --------------------------------------------------------------------------- helpers

def cramers_v(x: pd.Series, y: pd.Series) -> tuple[float, float, int]:
    """Cramér's V (bias-uncorrected) and chi-square p-value for two categorical series."""
    t = pd.crosstab(x, y)
    if t.shape[0] < 2 or t.shape[1] < 2:
        return float("nan"), float("nan"), int(t.shape[0])
    chi2, p, _, _ = stats.chi2_contingency(t)
    v = float(np.sqrt(chi2 / (t.values.sum() * (min(t.shape) - 1))))
    return v, float(p), int(t.shape[0])


def wilson_ci(k: np.ndarray, n: np.ndarray, z: float = 1.96) -> tuple[np.ndarray, np.ndarray]:
    k, n = np.asarray(k, float), np.asarray(n, float)
    p = k / n
    den = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / den
    half = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return centre - half, centre + half


# --------------------------------------------------------------------------- shipments (real)

def load_shipments(engine: Engine) -> pd.DataFrame:
    s = read(engine, """
        SELECT v.*, extract(hour FROM order_ts)::int AS order_hour, extract(isodow FROM order_ts)::int AS order_dow
        FROM analytics.v_shipments v""")
    dept = read(engine, """
        SELECT oi.order_id, CASE WHEN count(DISTINCT c.department_id) = 1 THEN min(d.name) ELSE 'Mixed' END AS department
        FROM core.order_items oi JOIN core.products p USING (product_id)
        JOIN core.product_categories c USING (category_id) JOIN core.departments d USING (department_id)
        GROUP BY oi.order_id""")
    return s.merge(dept, on="order_id", how="left")


def univariate(s: pd.DataFrame, items: pd.DataFrame) -> dict:
    num = pd.DataFrame({
        "order value (USD, net)": s["order_value"].astype(float),
        "units per order": s["units"].astype(float),
        "lines per order": items.groupby("order_id").size().reindex(s["order_id"]).to_numpy(dtype=float),
        "actual transit days": s["actual_transit_days"].astype(float),
    })
    desc = num.describe(percentiles=[0.05, 0.25, 0.5, 0.75, 0.95]).T
    desc["skew"] = num.skew()
    cats = {}
    for col in ["shipping_mode", "market", "customer_segment", "payment_type", "department", "delivery_status"]:
        vc = s[col].value_counts()
        cats[col] = pd.DataFrame({"shipments": vc, "share_pct": (100 * vc / vc.sum()).round(2)})
    return {"numeric": desc.round(3), "categorical": cats}


FEATURES_AT_ORDER_TIME = ["shipping_mode", "market", "order_region", "customer_segment", "payment_type",
                          "department", "order_dow", "order_hour", "order_month"]


def late_associations(s: pd.DataFrame) -> pd.DataFrame:
    """Strength of association between each order-time feature and the late flag, overall and within
    each shipping mode (delivered shipments only)."""
    d = s[~s["is_cancelled"]].copy()
    d["order_month"] = d["order_month"].astype(str)
    rows = []
    for f in FEATURES_AT_ORDER_TIME:
        v, p, k = cramers_v(d[f].astype(str), d["is_late"])
        row = {"feature": f, "levels": k, "cramers_v_overall": round(v, 4), "p_overall": p}
        for mode, g in d.groupby("shipping_mode"):
            if f == "shipping_mode":
                continue
            vm, pm, _ = cramers_v(g[f].astype(str), g["is_late"])
            row[f"v_within_{mode}"] = None if np.isnan(vm) else round(vm, 4)
            row[f"p_within_{mode}"] = None if np.isnan(pm) else pm
        rows.append(row)
    return pd.DataFrame(rows).sort_values("cramers_v_overall", ascending=False).reset_index(drop=True)


def late_by(s: pd.DataFrame, col: str) -> pd.DataFrame:
    d = s[~s["is_cancelled"]]
    g = d.groupby(col)["is_late"].agg(["sum", "count"])
    lo, hi = wilson_ci(g["sum"], g["count"])
    return pd.DataFrame({"delivered": g["count"], "late": g["sum"], "late_rate": (g["sum"] / g["count"]).round(4),
                         "ci_low": lo.round(4), "ci_high": hi.round(4)})


def baseline_rules(s: pd.DataFrame) -> pd.DataFrame:
    """Accuracy of simple rules that use only order-time information. These are the baselines
    every Phase 5 model must beat."""
    d = s[~s["is_cancelled"]].copy()
    y = d["is_late"].to_numpy()
    majority = int(y.mean() >= 0.5)
    mode_rule = d.groupby("shipping_mode")["is_late"].transform(lambda x: int(x.mean() >= 0.5))
    sameday_pm = (d["shipping_mode"] == "Same Day") & (d["order_hour"] >= 12)
    mode_hour_rule = np.where(d["shipping_mode"] == "Same Day", sameday_pm.astype(int), mode_rule)
    out = []
    for name, pred in [("always predict the majority class", np.full_like(y, majority)),
                       ("shipping mode only", mode_rule.to_numpy()),
                       ("shipping mode + Same Day order hour >= 12", mode_hour_rule)]:
        tp = int(((pred == 1) & (y == 1)).sum()); fp = int(((pred == 1) & (y == 0)).sum())
        fn = int(((pred == 0) & (y == 1)).sum())
        prec = tp / (tp + fp) if tp + fp else float("nan")
        rec = tp / (tp + fn) if tp + fn else float("nan")
        f1 = 2 * prec * rec / (prec + rec) if prec + rec else float("nan")
        out.append({"rule": name, "accuracy": round(float((pred == y).mean()), 4), "precision_late": round(prec, 4),
                    "recall_late": round(rec, 4), "f1_late": round(f1, 4)})
    return pd.DataFrame(out)


def same_day_hour(s: pd.DataFrame) -> pd.DataFrame:
    return late_by(s[s["shipping_mode"] == "Same Day"], "order_hour")


def order_arrival(s: pd.DataFrame) -> dict:
    gaps = s.sort_values("order_ts")["order_ts"].diff().dt.total_seconds().dropna() / 60
    vc = gaps.round().value_counts()
    return {"median_gap_minutes": float(gaps.median()), "most_common_gap_minutes": float(vc.index[0]),
            "share_with_most_common_gap": round(float(vc.iloc[0] / len(gaps)), 4),
            "min_gap_minutes": float(gaps.min())}


def value_vs_late(s: pd.DataFrame) -> dict:
    d = s[~s["is_cancelled"]]
    a, b = d.loc[d["is_late"] == 1, "order_value"].astype(float), d.loc[d["is_late"] == 0, "order_value"].astype(float)
    u = stats.mannwhitneyu(a, b)
    return {"median_value_late": round(float(a.median()), 2), "median_value_on_time": round(float(b.median()), 2),
            "mann_whitney_p": float(u.pvalue)}


def monthly_performance(s: pd.DataFrame) -> pd.DataFrame:
    d = s[~s["is_cancelled"]]
    g = d.groupby("order_month").agg(delivered=("is_late", "size"), late=("is_late", "sum"),
                                     order_value=("order_value", "sum"))
    lo, hi = wilson_ci(g["delivered"] - g["late"], g["delivered"])
    g["otd_pct"] = (100 * (g["delivered"] - g["late"]) / g["delivered"]).round(2)
    g["otd_ci_low"], g["otd_ci_high"] = (100 * lo).round(2), (100 * hi).round(2)
    late_months = stats.chi2_contingency(np.c_[g["late"], g["delivered"] - g["late"]])
    g.attrs["chi2_p_months_equal"] = float(late_months[1])
    return g


def financial_exposure(s: pd.DataFrame) -> pd.DataFrame:
    d = s[~s["is_cancelled"]]
    g = d.groupby("shipping_mode").apply(lambda x: pd.Series({
        "order_value": float(x["order_value"].sum()),
        "late_order_value": float(x.loc[x["is_late"] == 1, "order_value"].sum()),
        "freight_cost_synthetic": float(x["freight_cost"].sum()),
        "units": int(x["units"].sum())}), include_groups=False)
    g["late_value_share_pct"] = (100 * g["late_order_value"] / g["order_value"]).round(2)
    g["freight_per_unit_synthetic"] = (g["freight_cost_synthetic"] / g["units"]).round(3)
    return g.round(2)


# --------------------------------------------------------------------------- suppliers (synthetic)

def supplier_scorecard(engine: Engine) -> pd.DataFrame:
    sc = read(engine, """
        WITH po AS (
            SELECT po.*, s.code, d.name AS department
            FROM core.purchase_orders po JOIN core.suppliers s USING (supplier_id)
            JOIN core.departments d ON d.department_id = s.department_id),
        price AS (
            SELECT supplier_id, product_id, stddev_samp(unit_price) / NULLIF(avg(unit_price), 0) AS cv
            FROM core.purchase_orders GROUP BY 1, 2 HAVING count(*) >= 3)
        SELECT po.supplier_id, min(code) AS supplier, min(department) AS department,
               count(*) AS purchase_orders,
               round(100.0 * count(*) FILTER (WHERE received_date <= expected_date)
                     / NULLIF(count(received_date), 0), 2) AS otd_pct,
               round(avg(received_date - expected_date) FILTER (WHERE received_date > expected_date), 2)
                     AS avg_delay_days,
               round(100.0 * sum(received_qty) / NULLIF(sum(qty) FILTER (WHERE received_date IS NOT NULL), 0), 2)
                     AS fill_rate_pct,
               round(100.0 * sum(defect_qty) / NULLIF(sum(received_qty), 0), 3) AS defect_rate_pct,
               round(sum(qty * unit_price), 2) AS spend,
               (SELECT round(avg(cv)::numeric * 100, 3) FROM price WHERE price.supplier_id = po.supplier_id)
                     AS price_cv_pct
        FROM po GROUP BY po.supplier_id ORDER BY po.supplier_id""")
    sc["spend_share_in_department_pct"] = (100 * sc["spend"] / sc.groupby("department")["spend"].transform("sum")).round(2)
    sp = read(engine, """SELECT supplier_id, count(*) AS products, count(*) FILTER (WHERE is_primary) AS primary_for,
                                count(*) FILTER (WHERE is_primary AND product_id IN (
                                    SELECT product_id FROM core.supplier_products GROUP BY 1 HAVING count(*) = 1))
                                    AS sole_source_for
                         FROM core.supplier_products GROUP BY 1""")
    return sc.merge(sp, on="supplier_id", how="left")


def supplier_monthly_otd(engine: Engine) -> pd.DataFrame:
    return read(engine, """SELECT supplier_code, po_month, received_orders, otd_pct
                           FROM analytics.v_supplier_po_performance ORDER BY supplier_code, po_month""")


def concentration(engine: Engine) -> pd.DataFrame:
    return read(engine, """
        WITH sp AS (SELECT product_id, count(*) AS suppliers FROM core.supplier_products GROUP BY 1),
             dem AS (SELECT product_id, sum(units) AS units FROM core.demand_history GROUP BY 1),
             spend AS (SELECT c.department_id, po.supplier_id, sum(po.qty * po.unit_price) AS s
                       FROM core.purchase_orders po JOIN core.products p USING (product_id)
                       JOIN core.product_categories c USING (category_id) GROUP BY 1, 2),
             shares AS (SELECT department_id, s / sum(s) OVER (PARTITION BY department_id) AS share FROM spend),
             hhi AS (SELECT department_id, power(share, 2) AS h FROM shares)
        SELECT d.name AS department,
               count(DISTINCT p.product_id) AS products,
               count(DISTINCT p.product_id) FILTER (WHERE sp.suppliers = 1) AS single_sourced,
               round(100.0 * sum(dem.units) FILTER (WHERE sp.suppliers = 1) / NULLIF(sum(dem.units), 0), 2)
                   AS single_sourced_units_pct,
               (SELECT round(sum(h)::numeric, 4) FROM hhi WHERE hhi.department_id = d.department_id) AS spend_hhi
        FROM core.products p JOIN core.product_categories c USING (category_id)
        JOIN core.departments d USING (department_id)
        LEFT JOIN sp USING (product_id) LEFT JOIN dem USING (product_id)
        GROUP BY d.department_id, d.name ORDER BY products DESC""")


def generator_sanity(engine: Engine, scorecard: pd.DataFrame) -> dict:
    """Check that the synthetic supplier data carries the signal it was generated with.
    Reads synthetic_truth on purpose: this is a test of the generator, not an analysis input."""
    truth = read(engine, "SELECT supplier_id, late_prob, defect_rate, deterioration_start FROM synthetic_truth.supplier_profiles")
    m = scorecard.merge(truth, on="supplier_id")
    r_late = stats.spearmanr(100 - m["otd_pct"], m["late_prob"])
    r_def = stats.spearmanr(m["defect_rate_pct"], m["defect_rate"])
    return {"spearman_observed_late_vs_hidden_late_prob": round(float(r_late.statistic), 4),
            "p_late": float(r_late.pvalue),
            "spearman_observed_defects_vs_hidden_defect_rate": round(float(r_def.statistic), 4),
            "p_defects": float(r_def.pvalue),
            "deteriorating_suppliers": int(truth["deterioration_start"].notna().sum())}


# --------------------------------------------------------------------------- logistics (synthetic links on real flows)

def logistics(engine: Engine, s: pd.DataFrame) -> dict:
    d = s[~s["is_cancelled"]]
    lanes = d.groupby(["warehouse_code", "order_region"])["units"].sum().sort_values(ascending=False)
    lane_share = (100 * lanes / lanes.sum()).round(2)
    wh = d.groupby("warehouse_code").agg(shipments=("shipment_id", "size"), units=("units", "sum"),
                                         late_rate=("is_late", "mean")).sort_values("units", ascending=False)
    wh["unit_share_pct"] = (100 * wh["units"] / wh["units"].sum()).round(2)
    wh["late_rate"] = wh["late_rate"].round(4)
    carrier = d.groupby(["shipping_mode", "carrier_code"]).agg(shipments=("shipment_id", "size"),
                                                               late_rate=("is_late", "mean")).round(4)
    carrier_tests = {}
    for mode, g in d.groupby("shipping_mode"):
        v, p, k = cramers_v(g["carrier_code"], g["is_late"])
        carrier_tests[mode] = {"carriers": k, "cramers_v": None if np.isnan(v) else round(v, 4),
                               "p_value": None if np.isnan(p) else p}
    util = read(engine, """
        WITH wk AS (SELECT s.route_id, date_trunc('week', o.order_ts) AS w, sum(v.units) AS units
                    FROM core.shipments s JOIN core.orders o USING (order_id)
                    JOIN analytics.v_order_value v USING (order_id) GROUP BY 1, 2)
        SELECT r.route_id, w.code AS warehouse, r.dest_region, r.mode, c.code AS carrier,
               r.weekly_capacity_units, max(wk.units) AS peak_week_units,
               round(100.0 * max(wk.units) / r.weekly_capacity_units, 1) AS peak_utilisation_pct,
               round(100.0 * avg(wk.units) / r.weekly_capacity_units, 1) AS avg_utilisation_pct
        FROM core.transportation_routes r JOIN wk USING (route_id)
        JOIN core.warehouses w ON w.warehouse_id = r.origin_warehouse_id
        JOIN core.carriers c ON c.carrier_id = r.carrier_id
        WHERE r.leg = 'outbound' GROUP BY r.route_id, w.code, c.code
        ORDER BY peak_utilisation_pct DESC""")
    return {"top_lanes": lane_share.head(10).rename("unit_share_pct").reset_index(),
            "top10_lane_share_pct": round(float(lane_share.head(10).sum()), 2),
            "lanes": int(len(lanes)), "warehouses": wh, "carriers": carrier,
            "carrier_within_mode_tests": carrier_tests, "route_utilisation": util}


# --------------------------------------------------------------------------- demand (derived from real)

def demand(engine: Engine) -> dict:
    dh = read(engine, """SELECT dh.product_id, p.name, dh.demand_date, sum(dh.units) AS units
                         FROM core.demand_history dh JOIN core.products p USING (product_id)
                         GROUP BY 1, 2, 3""")
    dh["demand_date"] = pd.to_datetime(dh["demand_date"])
    weekly_total = dh.set_index("demand_date")["units"].resample("W-SUN").sum()
    weekly_total = weekly_total[weekly_total.index > weekly_total.index.min()]  # drop partial first week
    weekly_total = weekly_total.iloc[:-1]                                         # and partial last week
    pre = weekly_total[weekly_total.index < BREAK_MONTH]

    stl = STL(pre, period=52, robust=True).fit()
    var_r = np.var(stl.resid)
    seasonal_strength = max(0.0, 1 - var_r / np.var(stl.seasonal + stl.resid))
    trend_strength = max(0.0, 1 - var_r / np.var(stl.trend + stl.resid))
    slope = stats.linregress(np.arange(len(pre)), pre.to_numpy())

    by_product = dh.groupby(["product_id", "name"])["units"].sum().sort_values(ascending=False).reset_index()
    by_product["cum_share_pct"] = (100 * by_product["units"].cumsum() / by_product["units"].sum()).round(2)
    by_product["abc"] = np.where(by_product["cum_share_pct"] <= 80, "A",
                                 np.where(by_product["cum_share_pct"] <= 95, "B", "C"))
    # the product that crosses 80% belongs to A
    first_b = by_product.index[by_product["abc"] != "A"]
    if len(first_b):
        by_product.loc[first_b[0], "abc"] = "A"

    pw = dh.set_index("demand_date").groupby("product_id")["units"].resample("W-SUN").sum()
    stats_pw = pw.groupby(level=0).agg(["mean", "std", "count"])
    stats_pw["cv"] = (stats_pw["std"] / stats_pw["mean"]).round(3)
    stats_pw["xyz"] = pd.cut(stats_pw["cv"], [-np.inf, 0.5, 1.0, np.inf], labels=["X", "Y", "Z"])
    by_product = by_product.merge(stats_pw[["cv", "xyz", "count"]].rename(columns={"count": "weeks_active"}),
                                  left_on="product_id", right_index=True)
    abc_xyz = pd.crosstab(by_product["abc"], by_product["xyz"])

    daily = dh.groupby("demand_date")["units"].sum()
    daily = daily[daily.index < BREAK_MONTH]
    dow = daily.groupby(daily.index.day_of_week).mean()
    dow_test = stats.kruskal(*[g.to_numpy() for _, g in daily.groupby(daily.index.day_of_week)])
    month = daily.groupby(daily.index.month).mean()
    return {"weekly_total": weekly_total, "pre_break_weeks": int(len(pre)),
            "stl": {"seasonal_strength": round(float(seasonal_strength), 4),
                    "trend_strength": round(float(trend_strength), 4),
                    "linear_trend_units_per_week": round(float(slope.slope), 3),
                    "linear_trend_p": float(slope.pvalue)},
            "stl_components": pd.DataFrame({"observed": pre, "trend": stl.trend, "seasonal": stl.seasonal}),
            "products": by_product, "abc_xyz": abc_xyz,
            "dow_index": (dow / dow.mean()).round(4), "dow_kruskal_p": float(dow_test.pvalue),
            "month_index": (month / month.mean()).round(4)}


# --------------------------------------------------------------------------- inventory (synthetic)

def inventory(engine: Engine) -> dict:
    wh = read(engine, """
        SELECT w.code AS warehouse, w.capacity_units,
               round(100.0 * sum(i.stockout_units) / NULLIF(sum(i.demand_units), 0), 2) AS stockout_units_pct,
               round(100.0 * count(*) FILTER (WHERE i.stockout_units > 0)
                     / NULLIF(count(*) FILTER (WHERE i.demand_units > 0), 0), 2) AS stockout_weeks_pct,
               round(avg(t.oh)::numeric, 0) AS avg_on_hand,
               round(100.0 * max(t.oh) / w.capacity_units, 1) AS peak_capacity_use_pct
        FROM core.inventory i JOIN core.warehouses w USING (warehouse_id)
        JOIN (SELECT warehouse_id, snapshot_date, sum(on_hand) AS oh FROM core.inventory GROUP BY 1, 2) t
          ON t.warehouse_id = i.warehouse_id AND t.snapshot_date = i.snapshot_date
        GROUP BY w.code, w.capacity_units ORDER BY stockout_units_pct DESC""")
    turns_sql = """
        WITH cost AS (SELECT product_id, unit_cost FROM core.supplier_products WHERE is_primary),
             snap AS (SELECT i.warehouse_id, i.snapshot_date,
                             sum(i.shipped_units * c.unit_cost) AS cogs, sum(i.on_hand * c.unit_cost) AS stock_value
                      FROM core.inventory i JOIN cost c USING (product_id)
                      WHERE i.snapshot_date < :until GROUP BY 1, 2),
             x AS (SELECT warehouse_id, sum(cogs) AS cogs, avg(stock_value) AS avg_stock_value,
                          (count(*) * 7) / 365.0 AS years
                   FROM snap GROUP BY 1)
        SELECT w.code AS warehouse, round(avg_stock_value::numeric, 0) AS avg_stock_value_at_cost,
               round((cogs / years / NULLIF(avg_stock_value, 0))::numeric, 2) AS annual_turns
        FROM x JOIN core.warehouses w USING (warehouse_id)"""
    full = read(engine, turns_sql, until="9999-12-31")
    pre = read(engine, turns_sql, until=BREAK_MONTH)
    turns = full.merge(pre[["warehouse", "annual_turns"]].rename(columns={"annual_turns": "annual_turns_pre_break"}),
                       on="warehouse").sort_values("annual_turns").reset_index(drop=True)
    dead = read(engine, """
        WITH last12 AS (SELECT warehouse_id, product_id, sum(demand_units) AS d
                        FROM core.inventory WHERE snapshot_date > (SELECT max(snapshot_date) - 84 FROM core.inventory)
                        GROUP BY 1, 2),
             cost AS (SELECT product_id, unit_cost FROM core.supplier_products WHERE is_primary)
        SELECT count(*) AS pairs, sum(l.on_hand) AS units, round(sum(l.on_hand * c.unit_cost), 2) AS value_at_cost
        FROM analytics.v_inventory_latest l JOIN last12 USING (warehouse_id, product_id) JOIN cost c USING (product_id)
        WHERE last12.d = 0 AND l.on_hand > 0""").iloc[0].to_dict()
    dos = read(engine, "SELECT days_of_supply FROM analytics.v_inventory_latest WHERE avg_daily_demand_8w > 0")
    return {"warehouses": wh, "turns": turns, "dead_stock": dead,
            "days_of_supply": dos["days_of_supply"].astype(float).describe(percentiles=[.1, .25, .5, .75, .9]).round(1)}
