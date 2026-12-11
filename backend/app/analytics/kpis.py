"""Business KPI engine (Phase 1 section 1.4), computed in SQL from the database.

Used by the Phase 4 EDA report and by the Phase 13 API (Module A).
Every KPI returns its value together with its definition and the origin of the data
behind it, so a figure is never shown without saying whether it rests on real or
synthetic data. KPIs that need a later phase (predictions, risk scores, forecasts)
return available=False with the reason instead of a made-up number.

Filters are whitelisted column names; values are always bound parameters (NFR-SEC-3).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date

from sqlalchemy import Engine, text


@dataclass(frozen=True)
class KpiFilters:
    date_from: date | None = None        # order date, inclusive
    date_to: date | None = None          # order date, inclusive
    market: str | None = None
    order_region: str | None = None
    shipping_mode: str | None = None
    customer_segment: str | None = None
    warehouse_id: int | None = None
    product_id: int | None = None
    supplier_id: int | None = None


@dataclass
class Kpi:
    key: str
    label: str
    value: float | int | None
    unit: str
    definition: str
    data_origin: str                     # real | synthetic | derived | mixed
    available: bool = True
    note: str = ""
    breakdown: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return asdict(self)


# column on analytics.v_shipments for each shipment filter
_SHIPMENT_FILTERS = {
    "market": "market", "order_region": "order_region", "shipping_mode": "shipping_mode",
    "customer_segment": "customer_segment", "warehouse_id": "warehouse_id",
}


def _shipment_where(f: KpiFilters) -> tuple[str, dict]:
    clauses = ["TRUE"]
    params: dict = {}
    if f.date_from:
        clauses.append("order_date >= :date_from"); params["date_from"] = f.date_from
    if f.date_to:
        clauses.append("order_date <= :date_to"); params["date_to"] = f.date_to
    for name, col in _SHIPMENT_FILTERS.items():
        v = getattr(f, name)
        if v is not None:
            clauses.append(f"{col} = :{name}"); params[name] = v
    if f.product_id is not None:
        clauses.append("order_id IN (SELECT order_id FROM core.order_items WHERE product_id = :product_id)")
        params["product_id"] = f.product_id
    return " AND ".join(clauses), params


def _po_where(f: KpiFilters) -> tuple[str, dict]:
    clauses, params = ["TRUE"], {}
    if f.date_from:
        clauses.append("po.order_date >= :date_from"); params["date_from"] = f.date_from
    if f.date_to:
        clauses.append("po.order_date <= :date_to"); params["date_to"] = f.date_to
    for name in ("warehouse_id", "product_id", "supplier_id"):
        v = getattr(f, name)
        if v is not None:
            clauses.append(f"po.{name} = :{name}"); params[name] = v
    return " AND ".join(clauses), params


def shipment_kpis(engine: Engine, f: KpiFilters = KpiFilters()) -> list[Kpi]:
    where, params = _shipment_where(f)
    sql = f"""
        SELECT count(*)                                                     AS total,
               count(*) FILTER (WHERE NOT is_cancelled)                     AS delivered,
               count(*) FILTER (WHERE is_cancelled)                         AS cancelled,
               count(*) FILTER (WHERE is_late = 1)                          AS late,
               count(*) FILTER (WHERE NOT is_cancelled AND is_late = 0)     AS on_time,
               avg(delay_days) FILTER (WHERE is_late = 1)                   AS avg_delay,
               sum(order_value) FILTER (WHERE is_late = 1)                  AS late_value,
               sum(order_value)                                             AS total_value,
               sum(freight_cost)                                            AS freight
        FROM analytics.v_shipments WHERE {where}"""
    with engine.connect() as conn:
        r = conn.execute(text(sql), params).mappings().one()
    delivered = r["delivered"] or 0
    otd = round(100.0 * r["on_time"] / delivered, 2) if delivered else None
    return [
        Kpi("total_shipments", "Total shipments", r["total"], "shipments",
            "Count of shipments whose order date is in the period", "real"),
        Kpi("otd_pct", "On-time delivery", otd, "%",
            "Delivered shipments with actual transit days <= promised, divided by delivered shipments "
            "(cancelled excluded)", "real"),
        Kpi("delayed_shipments", "Delayed shipments", r["late"], "shipments",
            "Delivered shipments with actual transit days > promised (the dataset has no open shipments)", "real"),
        Kpi("cancelled_shipments", "Cancelled shipments", r["cancelled"], "shipments",
            "Shipments with delivery status 'Shipping canceled'", "real"),
        Kpi("avg_delay_days", "Average delay of late shipments",
            round(float(r["avg_delay"]), 3) if r["avg_delay"] is not None else None, "days",
            "Mean of (actual - promised transit days) over late shipments", "real"),
        Kpi("late_order_value", "Order value delivered late", _money(r["late_value"]), "USD",
            "Sum of net order value of late shipments. Realised, not predicted: the predicted "
            "'estimated disruption exposure' needs Phase 5 probabilities", "real"),
        Kpi("late_order_value_share", "Share of order value delivered late",
            round(100.0 * float(r["late_value"] or 0) / float(r["total_value"]), 2) if r["total_value"] else None,
            "%", "Late order value divided by total order value", "real"),
        Kpi("transportation_cost", "Transportation cost", _money(r["freight"]), "USD",
            "Sum of shipment freight cost (synthetic lane cost per unit x units)", "synthetic"),
    ]


def procurement_kpis(engine: Engine, f: KpiFilters = KpiFilters()) -> list[Kpi]:
    where, params = _po_where(f)
    sql = f"""
        SELECT count(*)                                                    AS pos,
               sum(po.qty * po.unit_price)                                 AS spend,
               sum(po.received_qty) FILTER (WHERE po.received_date IS NOT NULL) AS received,
               sum(po.qty) FILTER (WHERE po.received_date IS NOT NULL)     AS ordered_received_pos,
               count(*) FILTER (WHERE po.received_date <= po.expected_date) AS on_time,
               count(*) FILTER (WHERE po.received_date IS NOT NULL)        AS closed,
               sum(po.defect_qty)                                          AS defects
        FROM core.purchase_orders po WHERE {where}"""
    hhi_sql = f"""
        WITH spend AS (
            SELECT c.department_id, po.supplier_id, sum(po.qty * po.unit_price) AS s
            FROM core.purchase_orders po
            JOIN core.products p USING (product_id) JOIN core.product_categories c USING (category_id)
            WHERE {where} GROUP BY 1, 2),
        shares AS (SELECT department_id, s / sum(s) OVER (PARTITION BY department_id) AS share,
                          sum(s) OVER (PARTITION BY department_id) AS dept_spend FROM spend)
        SELECT d.name, round(sum(share * share)::numeric, 4) AS hhi, max(dept_spend) AS spend
        FROM shares JOIN core.departments d USING (department_id) GROUP BY d.name ORDER BY spend DESC"""
    with engine.connect() as conn:
        r = conn.execute(text(sql), params).mappings().one()
        hhi = {row.name: float(row.hhi) for row in conn.execute(text(hhi_sql), params)}
    fill = round(100.0 * r["received"] / r["ordered_received_pos"], 2) if r["ordered_received_pos"] else None
    otd = round(100.0 * r["on_time"] / r["closed"], 2) if r["closed"] else None
    defect = round(100.0 * (r["defects"] or 0) / r["received"], 3) if r["received"] else None
    return [
        Kpi("procurement_cost", "Procurement cost", _money(r["spend"]), "USD",
            "Sum of purchase order quantity x unit price", "synthetic"),
        Kpi("order_fulfilment_rate", "Supplier order fulfilment rate", fill, "%",
            "Units received / units ordered, over received purchase orders", "synthetic"),
        Kpi("supplier_otd_pct", "Supplier on-time delivery", otd, "%",
            "Received purchase orders with received date <= expected date / received purchase orders", "synthetic"),
        Kpi("supplier_defect_rate", "Supplier defect rate", defect, "%",
            "Defective units / received units", "synthetic"),
        Kpi("supplier_concentration_hhi", "Supplier concentration (spend HHI)",
            round(sum(hhi.values()) / len(hhi), 4) if hhi else None, "index 0-1",
            "Herfindahl index of supplier spend shares within each department; value shown is the mean over "
            "departments (1 = single supplier)", "synthetic", breakdown=hhi),
    ]


def inventory_kpis(engine: Engine, f: KpiFilters = KpiFilters()) -> list[Kpi]:
    clauses, params = ["TRUE"], {}
    for name in ("warehouse_id", "product_id"):
        v = getattr(f, name)
        if v is not None:
            clauses.append(f"{name} = :{name}"); params[name] = v
    where = " AND ".join(clauses)
    sql = f"""
        WITH cur AS (SELECT * FROM analytics.v_inventory_latest WHERE {where} AND avg_daily_demand_8w > 0)
        SELECT count(*) AS pairs,
               count(*) FILTER (WHERE on_hand > 0) AS available,
               percentile_cont(0.5) WITHIN GROUP (ORDER BY days_of_supply) AS median_dos,
               (SELECT max(snapshot_date) FROM core.inventory) AS as_of
        FROM cur"""
    hist = f"""SELECT 100.0 * sum(stockout_units) / NULLIF(sum(demand_units), 0) AS stockout_pct
               FROM core.inventory WHERE {where}"""
    with engine.connect() as conn:
        r = conn.execute(text(sql), params).mappings().one()
        so = conn.execute(text(hist), params).scalar_one()
    return [
        Kpi("inventory_availability_pct", "Inventory availability",
            round(100.0 * r["available"] / r["pairs"], 2) if r["pairs"] else None, "%",
            f"Active SKU-warehouse pairs (demand in the last 8 weeks) with on-hand > 0, as of {r['as_of']}",
            "synthetic"),
        Kpi("median_days_of_supply", "Median days of supply",
            round(float(r["median_dos"]), 1) if r["median_dos"] is not None else None, "days",
            "Median over active pairs of on-hand / average daily demand of the last 8 weeks", "synthetic"),
        Kpi("historical_stockout_units_pct", "Units not served from stock",
            round(float(so), 2) if so is not None else None, "%",
            "Stockout units / demanded units over the simulated history", "synthetic"),
        stockout_risk_kpi(engine, f),
    ]


def stockout_risk_kpi(engine: Engine, f: KpiFilters = KpiFilters(), threshold: float = 0.20,
                      method_version: str = "dfc-1.0") -> Kpi:
    """Pairs whose stockout probability over the protection period exceeds the threshold, from the latest
    Phase 7 inventory policy (threshold = configs/demand_forecast.yaml inventory.stockout_risk_threshold)."""
    clauses, params = ["method_version = :v"], {"v": method_version, "t": threshold}
    for name in ("warehouse_id", "product_id"):
        v = getattr(f, name)
        if v is not None:
            clauses.append(f"{name} = :{name}"); params[name] = v
    sql = f"""SELECT count(*) FILTER (WHERE stockout_probability > :t) AS at_risk,
                     count(*) FILTER (WHERE action <> 'not_served') AS served, max(as_of_date) AS as_of
              FROM analytics.inventory_policy
              WHERE {' AND '.join(clauses)}
                AND as_of_date = (SELECT max(as_of_date) FROM analytics.inventory_policy WHERE method_version = :v)"""
    with engine.connect() as conn:
        r = conn.execute(text(sql), params).mappings().one()
    if r["as_of"] is None:
        return Kpi("stockout_risk", "Stockout risk (SKU-warehouse pairs)", None, "pairs",
                   "Pairs whose stockout probability over lead time exceeds the threshold", "derived",
                   available=False, note="Run scripts/forecast_demand.py (Phase 7)")
    return Kpi("stockout_risk", "Stockout risk (SKU-warehouse pairs)", int(r["at_risk"]), "pairs",
               f"Served pairs whose stockout probability over the protection period exceeds {threshold:.0%} "
               f"(as of {r['as_of']}; real demand forecast, synthetic inventory)", "derived",
               note=f"out of {r['served']} served pairs")


def delay_risk_kpis(engine: Engine, f: KpiFilters = KpiFilters(), as_of: date = date(2018, 1, 29),
                    high_threshold: float = 0.60) -> list[Kpi]:
    """Phase 5 predictions on the shipments in flight at `as_of` (created before it, not yet delivered
    or cancelled), scored by the production delay model. High risk = probability at or above the 'high'
    band in configs/delay_model.yaml. Exposure = sum of probability x order value over those shipments."""
    clauses, params = ["ev.created_ts < :t", "(ev.closed_ts IS NULL OR ev.closed_ts >= :t)"], {"t": as_of, "h": high_threshold}
    for name, col in _SHIPMENT_FILTERS.items():
        v = getattr(f, name)
        if v is not None:
            clauses.append(f"s.{col} = :{name}"); params[name] = v
    sql = f"""
        WITH ev AS (
            SELECT shipment_id,
                   min(event_ts) FILTER (WHERE event_type = 'created') AS created_ts,
                   min(event_ts) FILTER (WHERE event_type IN ('delivered', 'cancelled')) AS closed_ts
            FROM core.shipment_events GROUP BY shipment_id),
        pred AS (
            SELECT DISTINCT ON (p.shipment_id) p.shipment_id, p.probability::float AS probability, m.version
            FROM ml.risk_predictions p JOIN ml.model_registry m USING (model_id)
            WHERE m.name = 'shipment_delay' AND m.stage = 'production'
            ORDER BY p.shipment_id, p.predicted_at DESC)
        SELECT count(*) AS in_flight, count(*) FILTER (WHERE pred.probability >= :h) AS high,
               sum(pred.probability * s.order_value) FILTER (WHERE pred.probability >= :h) AS exposure,
               min(pred.version) AS version
        FROM ev JOIN pred USING (shipment_id) JOIN analytics.v_shipments s USING (shipment_id)
        WHERE {' AND '.join(clauses)}"""
    with engine.connect() as conn:
        r = conn.execute(text(sql), params).mappings().one()
    if not r["in_flight"]:
        note = "No scored in-flight shipments; run scripts/train_delay_model.py (Phase 5 replay scoring)"
        return [Kpi("high_risk_shipments", "High-risk shipments", None, "shipments",
                    "In-flight shipments with predicted delay probability at or above the high band", "derived",
                    available=False, note=note),
                Kpi("estimated_disruption_exposure", "Estimated disruption exposure", None, "USD",
                    "Sum over high-risk in-flight shipments of delay probability x order value", "derived",
                    available=False, note=note)]
    return [Kpi("high_risk_shipments", "High-risk shipments", int(r["high"]), "shipments",
                f"Shipments in flight on {as_of} whose predicted delay probability is at least {high_threshold:.2f} "
                f"(production model shipment_delay {r['version']}; real orders)", "derived",
                note=f"out of {r['in_flight']} scored in-flight shipments; the model mostly reflects shipping mode (L1)"),
            Kpi("estimated_disruption_exposure", "Estimated disruption exposure", _money(r["exposure"] or 0), "USD",
                f"Sum over those high-risk shipments of delay probability x order value, as of {as_of}", "derived",
                note="Expected value at risk, not a realised loss; see late_order_value for the realised figure")]


def forecast_accuracy_kpi(engine: Engine) -> Kpi:
    """Backtest WAPE of the production demand forecast. The headline is the high-volume group; the
    other groups are in the breakdown and are never averaged into it (data limitation L11)."""
    with engine.connect() as conn:
        m = conn.execute(text("""SELECT version, metrics FROM ml.model_registry
                                 WHERE name = 'demand_forecast' AND stage = 'production'""")).mappings().first()
    if m is None:
        return Kpi("forecast_accuracy", "Forecast accuracy (WAPE)", None, "%", "WAPE over the backtest window",
                   "derived", available=False, note="Run scripts/forecast_demand.py (Phase 7)")
    chosen = m["metrics"]["chosen"]
    breakdown = {s: round(100 * c["wape"], 2) for s, c in chosen.items() if c.get("wape") is not None}
    hv = chosen.get("high_volume", {})
    return Kpi("forecast_accuracy", "Forecast accuracy (WAPE, high-volume products)", breakdown.get("high_volume"), "%",
               f"Rolling-origin backtest WAPE, weeks 1-13 ahead, of the chosen model ({hv.get('model')}); "
               f"real demand, model {m['version']}", "real", breakdown=breakdown,
               note="Long-tail and short-history groups are in the breakdown, not averaged in")


def supplier_risk_kpis(engine: Engine, f: KpiFilters = KpiFilters(), method_version: str = "srs-1.0") -> list[Kpi]:
    """Spend-weighted mean of the latest supplier risk scores (Phase 6). Spend = last 6 months of POs
    before the score date, taken from the score components."""
    clauses = ["r.method_version = :v"]
    params: dict = {"v": method_version}
    if f.supplier_id is not None:
        clauses.append("r.supplier_id = :supplier_id"); params["supplier_id"] = f.supplier_id
    if f.date_to:
        clauses.append("r.as_of_date <= :date_to"); params["date_to"] = f.date_to
    sql = f"""
        WITH latest AS (
            SELECT DISTINCT ON (r.supplier_id) r.supplier_id, r.as_of_date, r.risk_score, r.risk_category,
                   (r.components->>'spend')::numeric AS spend, r.components->'score_label'->>'risk' AS label
            FROM analytics.supplier_risk_scores r WHERE {' AND '.join(clauses)}
            ORDER BY r.supplier_id, r.as_of_date DESC)
        SELECT sum(risk_score * spend) / NULLIF(sum(spend), 0) AS idx, max(as_of_date) AS as_of,
               count(*) FILTER (WHERE risk_category = 'critical') AS critical, min(label) AS label FROM latest"""
    with engine.connect() as conn:
        r = conn.execute(text(sql), params).mappings().one()
    if r["idx"] is None:
        return [Kpi("supplier_risk_index", "Supplier risk index", None, "index 0-100",
                    "Spend-weighted mean supplier risk score", "synthetic", available=False,
                    note="Run scripts/score_suppliers.py (Phase 6)")]
    return [Kpi("supplier_risk_index", "Supplier risk index", round(float(r["idx"]), 2), "index 0-100",
                f"Spend-weighted mean of the latest supplier risk scores (as of {r['as_of']}); "
                f"score label: {r['label']}", "synthetic", note=f"{r['critical']} supplier(s) at critical risk")]


def network_kpis(engine: Engine, method_version: str = "net-1.0") -> list[Kpi]:
    """Phase 8: nodes whose loss would cut at least 5% of demand, and the largest such loss."""
    sql = """SELECT max(as_of_date) AS as_of,
                    count(*) FILTER (WHERE criticality IN ('high', 'critical')) AS critical_nodes,
                    max(share_units_lost) AS worst, count(*) FILTER (WHERE is_articulation_point) AS articulation
             FROM analytics.network_node_metrics
             WHERE method_version = :v
               AND as_of_date = (SELECT max(as_of_date) FROM analytics.network_node_metrics WHERE method_version = :v)"""
    with engine.connect() as conn:
        r = conn.execute(text(sql), {"v": method_version}).mappings().one()
    if r["as_of"] is None:
        return [Kpi("critical_network_nodes", "Critical network nodes", None, "nodes",
                    "Suppliers, warehouses and carriers whose loss cuts at least 5% of demand", "synthetic",
                    available=False, note="Run scripts/analyse_network.py (Phase 8)")]
    with engine.connect() as conn:
        worst = conn.execute(text("""SELECT label FROM analytics.network_node_metrics
                                     WHERE method_version = :v AND as_of_date = :a
                                     ORDER BY share_units_lost DESC NULLS LAST LIMIT 1"""),
                             {"v": method_version, "a": r["as_of"]}).scalar_one()
    return [Kpi("critical_network_nodes", "Critical network nodes", int(r["critical_nodes"]), "nodes",
                "Suppliers, warehouses and carriers whose loss cuts at least 5% of the last 12 months' demand "
                f"(window ending {r['as_of']})", "synthetic",
                note=f"{r['articulation']} warehouses are articulation points"),
            Kpi("worst_single_node_loss", "Worst single-node loss", round(100 * float(r["worst"]), 2), "%",
                f"Share of window demand lost if the most critical node fails ({worst})", "synthetic")]


def optimization_kpis(engine: Engine) -> list[Kpi]:
    """Phase 9: saving of the latest verified procurement replan, and proposals waiting for approval."""
    with engine.connect() as conn:
        r = conn.execute(text("""SELECT window_start, window_end, (baseline->>'total_cost')::float AS b,
                                        (optimized->>'total_cost')::float AS o
                                 FROM analytics.optimization_runs
                                 WHERE model = 'procurement' AND purpose = 'replan' AND verified
                                 ORDER BY created_at DESC, run_id DESC LIMIT 1""")).mappings().first()
        pend = conn.execute(text("""SELECT rec_type, count(*) AS n FROM analytics.optimization_recommendations
                                    WHERE status = 'proposed' GROUP BY 1""")).mappings().all()
    if r is None:
        return [Kpi("optimization_saving", "Optimised procurement saving", None, "%",
                    "Cost saving of the optimised replan vs the orders actually placed", "synthetic", available=False,
                    note="Run scripts/optimize_supply_chain.py (Phase 9)")]
    by = {x["rec_type"]: int(x["n"]) for x in pend}
    return [Kpi("optimization_saving", "Optimised procurement saving", round(100 * (r["b"] - r["o"]) / r["b"], 3), "%",
                f"Total cost saving of the verified replan vs the purchase orders placed {r['window_start']} to "
                f"{r['window_end']}, same price list", "synthetic"),
            Kpi("proposals_awaiting_approval", "Proposals awaiting approval", sum(by.values()), "recommendations",
                "Optimiser recommendations in status 'proposed' (need an authorised approver)", "derived",
                breakdown=by)]


def all_kpis(engine: Engine, f: KpiFilters = KpiFilters()) -> list[Kpi]:
    return (shipment_kpis(engine, f) + procurement_kpis(engine, f) + inventory_kpis(engine, f)
            + supplier_risk_kpis(engine, f) + [forecast_accuracy_kpi(engine)] + network_kpis(engine)
            + optimization_kpis(engine) + delay_risk_kpis(engine, f))


def _money(v) -> float | None:
    return round(float(v), 2) if v is not None else None
