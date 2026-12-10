"""The seven alert rules of FR-H-1. Each takes the engine, its thresholds and the as-of date, reads only
data dated before the as-of date, and returns candidate alerts. A candidate is a plain dict:

    alert_type, entity_type, entity_id, title, condition, severity, exposure_value, evidence,
    recommended_action

`condition` names the firing rule (not the severity), so the fingerprint stays the same while an
alert's severity moves. Evidence always carries the observed values next to the thresholds used.

Data origin: shipment predictions and customer demand are derived from the real DataCo orders;
suppliers, purchase orders, inventory, warehouses and lanes are synthetic (Phase 3).
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from scipy import stats
from sqlalchemy import Engine, text

ROOT = Path(__file__).resolve().parents[3]
SEVERITIES = ("low", "medium", "high", "critical")


def _q(engine: Engine, sql: str, **p) -> pd.DataFrame:
    with engine.connect() as conn:
        return pd.read_sql(text(sql), conn, params=p)


def _r(v, n=4):
    return None if v is None or (isinstance(v, float) and not np.isfinite(v)) else round(float(v), n)


def _tier(value: float, cuts: list[tuple[float, str]], default: str) -> str:
    """cuts in descending order: the first threshold the value reaches gives the severity."""
    for t, sev in cuts:
        if value >= t:
            return sev
    return default


def shipment_delay(engine: Engine, p: dict, as_of: date) -> list[dict]:
    """In-flight shipments (created before the as-of date, neither delivered nor cancelled by then) that
    the production delay model scores at or above min_probability, grouped by warehouse and shipping
    mode."""
    d = _q(engine, """
        WITH ev AS (
            SELECT shipment_id,
                   min(event_ts) FILTER (WHERE event_type = 'created')   AS created_ts,
                   min(event_ts) FILTER (WHERE event_type IN ('delivered', 'cancelled')) AS closed_ts
            FROM core.shipment_events GROUP BY shipment_id),
        pred AS (
            SELECT DISTINCT ON (p.shipment_id) p.shipment_id, p.probability::float AS probability, p.top_features
            FROM ml.risk_predictions p JOIN ml.model_registry m USING (model_id)
            WHERE m.name = 'shipment_delay' AND m.stage = 'production'
            ORDER BY p.shipment_id, p.predicted_at DESC)
        SELECT s.shipment_id, s.warehouse_code, s.shipping_mode, s.order_value::float AS order_value,
               s.promised_date, pred.probability, pred.top_features
        FROM ev JOIN pred USING (shipment_id) JOIN analytics.v_shipments s USING (shipment_id)
        WHERE ev.created_ts < :t AND (ev.closed_ts IS NULL OR ev.closed_ts >= :t)""", t=as_of)
    d = d[d["probability"] >= p["min_probability"]]
    out = []
    for (wh, mode), g in d.groupby(["warehouse_code", "shipping_mode"]):
        n = len(g)
        if n < p["min_shipments"]:
            continue
        sev = _tier(n, [(p["critical_shipments"], "critical"), (p["high_shipments"], "high")], "medium")
        tips = [f.get("intervention") for tf in g["top_features"] for f in (tf or []) if isinstance(f, dict) and f.get("intervention")]
        tip = pd.Series(tips).mode().iloc[0] if tips else None
        top = g.sort_values(["probability", "shipment_id"], ascending=[False, True]).head(10)
        out.append({
            "alert_type": "shipment_delay", "entity_type": "warehouse_mode", "entity_id": f"{wh}/{mode}",
            "title": f"{n} in-flight {mode} shipments from {wh} are likely to be late",
            "condition": f"p>={p['min_probability']}", "severity": sev,
            "exposure_value": float(g["order_value"].sum()),
            "evidence": {"shipments_at_risk": n, "mean_probability": _r(g["probability"].mean()),
                         "max_probability": _r(g["probability"].max()),
                         "order_value_at_risk": _r(g["order_value"].sum(), 2),
                         "earliest_promised_date": str(g["promised_date"].min()),
                         "top_shipment_ids": [int(x) for x in top["shipment_id"]],
                         "model": "shipment_delay (production, Phase 5)", "common_intervention": tip,
                         "thresholds": {k: p[k] for k in ("min_probability", "min_shipments", "high_shipments", "critical_shipments")},
                         "data_origin": "derived: real orders, model scores; warehouse link synthetic"},
            "recommended_action": (f"Review the {n} shipments: re-quote the promised dates with the customers or "
                                   f"book a faster service." + (f" Model note: {tip}" if tip else "")),
        })
    return out


def supplier_deterioration(engine: Engine, p: dict, as_of: date) -> list[dict]:
    d = _q(engine, """
        WITH cur AS (SELECT max(as_of_date) AS d FROM analytics.supplier_risk_scores WHERE as_of_date <= :a)
        SELECT r.supplier_id, s.code, s.name, r.as_of_date, r.risk_score::float AS risk_score, r.risk_category,
               r.components, prev.risk_score::float AS prev_score, prev.as_of_date AS prev_date,
               (SELECT coalesce(sum(qty * unit_price), 0)::float FROM core.purchase_orders po
                 WHERE po.supplier_id = r.supplier_id AND po.order_date >= :a - 365 AND po.order_date < :a) AS spend_12m
        FROM analytics.supplier_risk_scores r JOIN cur ON r.as_of_date = cur.d
        JOIN core.suppliers s USING (supplier_id)
        LEFT JOIN analytics.supplier_risk_scores prev
               ON prev.supplier_id = r.supplier_id
              AND prev.as_of_date = (cur.d - make_interval(months => :m))::date""", a=as_of, m=int(p["lookback_months"]))
    out = []
    for r in d.itertuples(index=False):
        c = r.components or {}
        inc = None if pd.isna(r.prev_score) else r.risk_score - r.prev_score
        trend = bool(c.get("deteriorating"))
        if not (trend or (inc is not None and inc >= p["min_risk_increase"])):
            continue
        sev = {"critical": "critical", "high": "high"}.get(r.risk_category, "medium")   # Phase 6 category
        why = []
        if trend:
            why.append("on-time rate trend flagged by the Phase 6 deterioration test")
        if inc is not None and inc >= p["min_risk_increase"]:
            why.append(f"risk score up {inc:.1f} points in {int(p['lookback_months'])} months")
        out.append({
            "alert_type": "supplier_deterioration", "entity_type": "supplier", "entity_id": r.code,
            "title": f"Supplier {r.code} is deteriorating ({'; '.join(why)})",
            "condition": "deteriorating", "severity": sev, "exposure_value": float(r.spend_12m),
            "evidence": {"scored_at": str(r.as_of_date), "risk_score": _r(r.risk_score, 2), "risk_category": r.risk_category,
                         "risk_score_before": _r(r.prev_score, 2), "compared_with": str(r.prev_date) if pd.notna(r.prev_date) else None,
                         "risk_increase": _r(inc, 2), "trend_flag": trend, "trend_p_value": _r(c.get("p_value")),
                         "recent_on_time_rate": _r(c.get("recent_otd")), "on_time_rate": _r(c.get("otd")),
                         "spend_last_12_months": _r(r.spend_12m, 2),
                         "thresholds": {k: p[k] for k in ("min_risk_increase", "lookback_months")},
                         "severity_rule": "the Phase 6 risk category (low and medium give medium)",
                         "data_origin": "synthetic suppliers and purchase orders; score is heuristic (Phase 6)"},
            "recommended_action": f"Review {r.code}'s open orders and qualify or shift volume to an alternative supplier.",
        })
    return out


def _break_week() -> pd.Timestamp:
    cfg = yaml.safe_load((ROOT / "configs" / "demand_forecast.yaml").read_text(encoding="utf-8"))
    return pd.Timestamp(cfg["window"]["break"])


def demand_spike(engine: Engine, p: dict, as_of: date) -> list[dict]:
    """Last full Monday week before the as-of date against the trailing weeks of the same regime."""
    t = pd.Timestamp(as_of)
    last = t - pd.Timedelta(days=t.weekday()) - pd.Timedelta(weeks=1)        # its 7 days end on or before as_of
    first = max(last - pd.Timedelta(weeks=int(p["baseline_weeks"])), _break_week())
    nweeks = int((last - first).days // 7)
    if nweeks < 4:
        return []
    d = _q(engine, """SELECT product_id, date_trunc('week', demand_date)::date AS week, sum(units)::float AS units
                      FROM core.demand_history WHERE demand_date >= :a AND demand_date < :b GROUP BY 1, 2""",
           a=first.date(), b=(last + pd.Timedelta(weeks=1)).date())
    if d.empty:
        return []
    d["week"] = pd.to_datetime(d["week"])
    weeks = pd.date_range(first, last, freq="7D")
    M = d.pivot_table(index="product_id", columns="week", values="units", aggfunc="sum").reindex(columns=weeks).fillna(0.0)
    prod = _q(engine, "SELECT product_id, name, list_price::float AS price FROM core.products").set_index("product_id")
    out = []
    for pid, row in M.iterrows():
        x, base = float(row.iloc[-1]), row.iloc[:-1].to_numpy()
        mu, sd = float(base.mean()), float(base.std(ddof=1))
        if x < p["min_units"] or x <= mu:
            continue
        ratio = x / mu if mu > 0 else float("inf")
        z = (x - mu) / sd if sd > 0 else float("inf")
        if ratio < p["min_ratio"] or z < p["min_z"]:
            continue
        sev = _tier(ratio, [(p["critical_ratio"], "critical"), (p["high_ratio"], "high")], "medium")
        name = prod.at[pid, "name"] if pid in prod.index else str(pid)
        price = float(prod.at[pid, "price"]) if pid in prod.index else 0.0
        out.append({
            "alert_type": "demand_spike", "entity_type": "product", "entity_id": str(int(pid)),
            "title": f"Demand for {name} jumped to {x:.0f} units in the week of {last.date()} ({ratio:.1f}x normal)",
            "condition": "weekly_spike", "severity": sev, "exposure_value": max(0.0, x - mu) * price,
            "evidence": {"product_name": name, "week": str(last.date()), "units": _r(x, 1), "baseline_mean": _r(mu, 2),
                         "baseline_std": _r(sd, 2), "baseline_weeks": len(base), "ratio": _r(ratio, 2), "z_score": _r(z, 2),
                         "excess_value": _r(max(0.0, x - mu) * price, 2),
                         "thresholds": {k: p[k] for k in ("baseline_weeks", "min_ratio", "min_z", "min_units", "high_ratio", "critical_ratio")},
                         "data_origin": "real customer demand (DataCo), post-break weeks only (L4)"},
            "recommended_action": f"Check stock cover for {name} at the warehouses that serve it and confirm the spike with sales before reordering.",
        })
    return out


def stockout_risk(engine: Engine, p: dict, as_of: date) -> list[dict]:
    d = _q(engine, """
        WITH cur AS (SELECT max(as_of_date) AS d FROM analytics.inventory_policy WHERE as_of_date <= :a)
        SELECT ip.product_id, pr.name, pr.list_price::float AS price, w.code AS wh, ip.as_of_date,
               ip.stockout_probability::float AS p_out, ip.expected_lt_demand::float AS e_demand,
               ip.reorder_point::float AS rop, ip.on_hand, ip.on_order, ip.protection_weeks, ip.days_of_supply::float AS dos,
               (SELECT json_agg(json_build_object('from', fw.code, 'units', rc.units, 'transit_days', rc.transit_days))
                  FROM analytics.redistribution_candidates rc JOIN core.warehouses fw ON fw.warehouse_id = rc.from_warehouse_id
                 WHERE rc.product_id = ip.product_id AND rc.to_warehouse_id = ip.warehouse_id
                   AND rc.as_of_date = ip.as_of_date) AS transfers
        FROM analytics.inventory_policy ip JOIN cur ON ip.as_of_date = cur.d
        JOIN core.products pr USING (product_id) JOIN core.warehouses w USING (warehouse_id)
        WHERE ip.stockout_probability IS NOT NULL""", a=as_of)
    out = []
    for r in d.itertuples(index=False):
        if r.p_out < p["medium_probability"]:
            continue
        sev = _tier(r.p_out, [(p["critical_probability"], "critical"), (p["high_probability"], "high")], "medium")
        short = max(0.0, r.e_demand - (r.on_hand + r.on_order))
        tr = r.transfers or []
        act = f"Reorder {r.name} for {r.wh} now (inventory position {r.on_hand + r.on_order} vs reorder point {r.rop:.0f})."
        if tr:
            act += f" A transfer of {tr[0]['units']} units from {tr[0]['from']} ({tr[0]['transit_days']} days) is faster than the supplier."
        out.append({
            "alert_type": "stockout_risk", "entity_type": "product_warehouse", "entity_id": f"{int(r.product_id)}@{r.wh}",
            "title": f"{r.name} at {r.wh} has a {r.p_out:.0%} chance of running out before new stock arrives",
            "condition": "stockout_probability", "severity": sev,
            "exposure_value": r.p_out * r.e_demand * r.price,
            "evidence": {"product_name": r.name, "warehouse": r.wh, "policy_as_of": str(r.as_of_date),
                         "stockout_probability": _r(r.p_out), "expected_demand_over_protection": _r(r.e_demand, 1),
                         "protection_weeks": int(r.protection_weeks), "on_hand": int(r.on_hand), "on_order": int(r.on_order),
                         "reorder_point": _r(r.rop, 1), "expected_units_short": _r(short, 1),
                         "days_of_supply": _r(r.dos, 1), "transfer_options": tr,
                         "thresholds": {k: p[k] for k in ("medium_probability", "high_probability", "critical_probability")},
                         "data_origin": "derived: real demand forecast, synthetic inventory and lead times (Phase 7)"},
            "recommended_action": act,
        })
    return out


def warehouse_capacity(engine: Engine, p: dict, as_of: date) -> list[dict]:
    d = _q(engine, """
        WITH cur AS (SELECT max(snapshot_date) AS d FROM core.inventory WHERE snapshot_date < :a)
        SELECT w.code, w.capacity_units, i.snapshot_date, sum(i.on_hand)::float AS on_hand, sum(i.on_order)::float AS on_order,
               sum(i.on_hand * pr.list_price)::float AS stock_value
        FROM core.inventory i JOIN cur ON i.snapshot_date = cur.d JOIN core.warehouses w USING (warehouse_id)
        JOIN core.products pr USING (product_id)
        GROUP BY w.code, w.capacity_units, i.snapshot_date""", a=as_of)
    out = []
    for r in d.itertuples(index=False):
        u = (r.on_hand + r.on_order) / r.capacity_units
        if u < p["medium_utilisation"]:
            continue
        sev = _tier(u, [(p["critical_utilisation"], "critical"), (p["high_utilisation"], "high")], "medium")
        out.append({
            "alert_type": "warehouse_capacity", "entity_type": "warehouse", "entity_id": r.code,
            "title": f"{r.code} will be {u:.0%} full once open orders arrive",
            "condition": "utilisation", "severity": sev, "exposure_value": r.stock_value,
            "evidence": {"snapshot_date": str(r.snapshot_date), "capacity_units": int(r.capacity_units),
                         "on_hand": int(r.on_hand), "on_order": int(r.on_order), "utilisation": _r(u),
                         "stock_value": _r(r.stock_value, 2),
                         "thresholds": {k: p[k] for k in ("medium_utilisation", "high_utilisation", "critical_utilisation")},
                         "data_origin": "synthetic inventory and capacities (Phase 3)"},
            "recommended_action": f"Delay or redirect inbound orders for {r.code}, or move slow stock to a warehouse with room.",
        })
    return out


def _bh(pv: np.ndarray) -> np.ndarray:
    """Benjamini-Hochberg adjusted p-values (q-values)."""
    n = pv.size
    if n == 0:
        return pv
    order = np.argsort(pv)
    q = pv[order] * n / np.arange(1, n + 1)
    q = np.minimum.accumulate(q[::-1])[::-1]
    out = np.empty(n)
    out[order] = np.minimum(q, 1.0)
    return out


def route_disruption(engine: Engine, p: dict, as_of: date) -> list[dict]:
    """A lane whose recent deliveries are late much more often than in its own history (one-sided
    two-proportion z test, Benjamini-Hochberg across all lanes tested)."""
    rd, bd = int(p["recent_days"]), int(p["baseline_days"])
    d = _q(engine, """
        SELECT s.route_id, c.code AS carrier, w.code AS wh, r.dest_region, r.mode,
               count(*) FILTER (WHERE s.actual_date >= :r0) AS n_recent,
               sum(s.is_late) FILTER (WHERE s.actual_date >= :r0) AS late_recent,
               coalesce(sum(s.order_value) FILTER (WHERE s.actual_date >= :r0), 0)::float AS value_recent,
               count(*) FILTER (WHERE s.actual_date < :r0) AS n_base,
               sum(s.is_late) FILTER (WHERE s.actual_date < :r0) AS late_base
        FROM analytics.v_shipments s JOIN core.transportation_routes r USING (route_id)
        JOIN core.carriers c ON c.carrier_id = r.carrier_id JOIN core.warehouses w ON w.warehouse_id = r.origin_warehouse_id
        WHERE NOT s.is_cancelled AND s.actual_date >= :b0 AND s.actual_date < :a
        GROUP BY 1, 2, 3, 4, 5""", a=as_of, r0=as_of - timedelta(days=rd), b0=as_of - timedelta(days=rd + bd))
    d = d[(d["n_recent"] >= p["min_recent_shipments"]) & (d["n_base"] >= p["min_recent_shipments"])].copy()
    if d.empty:
        return []
    d[["late_recent", "late_base"]] = d[["late_recent", "late_base"]].fillna(0)
    p1, p0 = d["late_recent"] / d["n_recent"], d["late_base"] / d["n_base"]
    pool = (d["late_recent"] + d["late_base"]) / (d["n_recent"] + d["n_base"])
    se = np.sqrt(pool * (1 - pool) * (1 / d["n_recent"] + 1 / d["n_base"]))
    z = np.where(se > 0, (p1 - p0) / se.replace(0, np.nan), 0.0)
    d["p1"], d["p0"], d["z"] = p1, p0, z
    d["p_value"] = stats.norm.sf(d["z"].fillna(0))
    d["q_value"] = _bh(d["p_value"].to_numpy())
    out = []
    for r in d.itertuples(index=False):
        inc = r.p1 - r.p0
        if inc < p["min_increase"] or r.q_value > p["max_q_value"]:
            continue
        sev = _tier(inc, [(p["critical_increase"], "critical"), (p["high_increase"], "high")], "medium")
        lane = f"{r.wh} to {r.dest_region} by {r.carrier} ({r.mode})"
        out.append({
            "alert_type": "route_disruption", "entity_type": "route", "entity_id": str(int(r.route_id)),
            "title": f"Lane {lane}: {r.p1:.0%} of recent deliveries late vs {r.p0:.0%} before",
            "condition": "late_rate_increase", "severity": sev, "exposure_value": r.value_recent,
            "evidence": {"lane": lane, "recent_window_days": rd, "recent_shipments": int(r.n_recent),
                         "recent_late_rate": _r(r.p1), "baseline_shipments": int(r.n_base), "baseline_late_rate": _r(r.p0),
                         "increase": _r(inc), "z": _r(r.z, 2), "p_value": _r(r.p_value, 6), "q_value": _r(r.q_value, 6),
                         "lanes_tested": int(len(d)), "recent_order_value": _r(r.value_recent, 2),
                         "thresholds": {k: p[k] for k in ("recent_days", "baseline_days", "min_recent_shipments", "min_increase",
                                                          "max_q_value", "high_increase", "critical_increase")},
                         "data_origin": "real delivery outcomes (DataCo); lane assignment synthetic"},
            "recommended_action": f"Ask {r.carrier} about the lane and move urgent orders to another carrier or mode until it recovers.",
        })
    return out


def supplier_concentration(engine: Engine, p: dict, as_of: date) -> list[dict]:
    d = _q(engine, """
        WITH sole AS (SELECT product_id FROM core.supplier_products GROUP BY product_id HAVING count(*) = 1),
        dem AS (SELECT product_id, sum(units)::float AS units FROM core.demand_history
                WHERE demand_date >= :a - :w AND demand_date < :a GROUP BY 1)
        SELECT s.code, sp.product_id, pr.name, coalesce(dem.units, 0) AS units,
               coalesce(dem.units, 0) * pr.list_price::float AS value,
               (SELECT risk_category FROM analytics.supplier_risk_scores r
                 WHERE r.supplier_id = sp.supplier_id AND r.as_of_date <= :a ORDER BY as_of_date DESC LIMIT 1) AS risk_category
        FROM core.supplier_products sp JOIN sole USING (product_id) JOIN core.suppliers s USING (supplier_id)
        JOIN core.products pr USING (product_id) LEFT JOIN dem USING (product_id)""", a=as_of, w=int(p["window_days"]))
    out = []
    total = _q(engine, """SELECT coalesce(sum(d.units * pr.list_price), 0)::float AS v FROM core.demand_history d
                          JOIN core.products pr USING (product_id) WHERE demand_date >= :a - :w AND demand_date < :a""",
               a=as_of, w=int(p["window_days"]))["v"].iloc[0]
    for code, g in d.groupby("code"):
        v = float(g["value"].sum())
        if v < p["min_exposure_value"]:
            continue
        sev = _tier(v, [(p["critical_exposure_value"], "critical"), (p["high_exposure_value"], "high")], "medium")
        g = g.sort_values("value", ascending=False)
        out.append({
            "alert_type": "supplier_concentration", "entity_type": "supplier", "entity_id": code,
            "title": f"{code} is the only source of {len(g)} product{'s' if len(g) > 1 else ''} worth {v:,.0f} in yearly sales",
            "condition": "sole_source", "severity": sev, "exposure_value": v,
            "evidence": {"sole_source_products": [{"product_id": int(r.product_id), "name": r.name, "units_12m": _r(r.units, 0),
                                                   "value_12m": _r(r.value, 2)} for r in g.itertuples(index=False)],
                         "sole_source_value": _r(v, 2), "share_of_all_sales": _r(v / total) if total else None,
                         "supplier_risk_category": g["risk_category"].iloc[0],
                         "thresholds": {k: p[k] for k in ("window_days", "min_exposure_value", "high_exposure_value", "critical_exposure_value")},
                         "data_origin": "real demand value; synthetic supplier catalogue (Phase 3)"},
            "recommended_action": f"Qualify a second supplier for {code}'s sole-sourced products, starting with {g['name'].iloc[0]}.",
        })
    return out


RULES = {
    "shipment_delay": shipment_delay,
    "supplier_deterioration": supplier_deterioration,
    "demand_spike": demand_spike,
    "stockout_risk": stockout_risk,
    "warehouse_capacity": warehouse_capacity,
    "route_disruption": route_disruption,
    "supplier_concentration": supplier_concentration,
}
