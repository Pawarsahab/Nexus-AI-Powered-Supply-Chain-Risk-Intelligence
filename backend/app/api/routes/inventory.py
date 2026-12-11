"""Demand forecasting and inventory (Modules E): forecasts, stock policies, positions and transfers."""

from fastapi import APIRouter, Depends, Query

from backend.app.api.deps import ALL, Principal, authorize, read_db
from backend.app.core.errors import not_found
from backend.app.api.query import GlobalFilters, Page, apply_filters, envelope, fetch, global_filters, order_by, \
    page_params, paged

router = APIRouter(tags=["forecasting and inventory"])


@router.get("/forecasts", summary="Live demand forecasts (weekly, with intervals)")
def forecasts(f: GlobalFilters = Depends(global_filters), page: Page = Depends(page_params),
              p: Principal = Depends(authorize(*ALL))):
    sql = """SELECT f.product_id, pr.name AS product_name, f.warehouse_id, w.code AS warehouse_code, f.forecast_origin,
                    f.forecast_date, f.horizon_days, f.yhat::float AS yhat, f.yhat_lower::float AS yhat_lower,
                    f.yhat_upper::float AS yhat_upper, m.version AS model_version
             FROM ml.inventory_forecasts f JOIN core.products pr USING (product_id)
             LEFT JOIN core.warehouses w USING (warehouse_id) LEFT JOIN ml.model_registry m USING (model_id)
             WHERE f.forecast_origin = (SELECT max(forecast_origin) FROM ml.inventory_forecasts)"""
    w = apply_filters(f, {"product_id": "product_id", "warehouse_id": "warehouse_id", "date_from": "forecast_date",
                          "date_to": "forecast_date"})
    if page.q:
        w.add("product_name ILIKE :q", q=f"%{page.q}%")
    order, label = order_by(page.sort, {k: k for k in ("product_id", "forecast_date", "yhat", "warehouse_code")},
                            "product_id, warehouse_id NULLS FIRST, forecast_date")
    return paged(read_db(), sql, w, page, order, sort_label=label, filename="forecasts",
                 origin="derived from real demand (Phase 7); warehouse split uses synthetic warehouse links",
                 notes=["Accuracy of each model group is in /models (backtest WAPE), not averaged."])


@router.get("/forecasts/products", summary="Forecast demand per product over 30, 60 and 90 days, with its model group (FR-E-3)")
def forecast_products(f: GlobalFilters = Depends(global_filters), page: Page = Depends(page_params),
                      p: Principal = Depends(authorize(*ALL))):
    sql = """WITH f AS (SELECT product_id, forecast_origin,
                               sum(yhat) FILTER (WHERE horizon_days <= 28)::float AS units_30d,
                               sum(yhat) FILTER (WHERE horizon_days <= 63)::float AS units_60d,
                               sum(yhat)::float AS units_90d
                        FROM ml.inventory_forecasts
                        WHERE warehouse_id IS NULL AND forecast_origin = (SELECT max(forecast_origin) FROM ml.inventory_forecasts)
                        GROUP BY 1, 2),
                  g AS (SELECT DISTINCT ON (product_id) product_id, segment, model_name FROM analytics.inventory_policy
                        ORDER BY product_id, as_of_date DESC)
             SELECT f.product_id, pr.name AS product_name, f.forecast_origin, g.segment, g.model_name, f.units_30d,
                    f.units_60d, f.units_90d FROM f JOIN core.products pr USING (product_id) LEFT JOIN g USING (product_id)"""
    w = apply_filters(f, {"product_id": "product_id"})
    if page.q:
        w.add("product_name ILIKE :q", q=f"%{page.q}%")
    order, label = order_by(page.sort, {k: k for k in ("product_name", "units_30d", "units_60d", "units_90d", "segment")},
                            "units_90d DESC, product_id")
    return paged(read_db(), sql, w, page, order, sort_label=label, filename="forecast_products",
                 origin="derived from real demand (Phase 7)",
                 notes=["30, 60 and 90 days are forecast weeks 1-4, 1-9 and 1-13."])


@router.get("/forecasts/{product_id}/series", summary="Weekly demand history (real) and the live forecast for one product")
def forecast_series(product_id: int, weeks: int = Query(52, ge=4, le=160), p: Principal = Depends(authorize(*ALL))) -> dict:
    db = read_db()
    name = fetch(db, "SELECT name FROM core.products WHERE product_id = :p", {"p": product_id})
    if not name:
        raise not_found(f"product {product_id}")
    origin = fetch(db, "SELECT max(forecast_origin) AS o FROM ml.inventory_forecasts", {})[0]["o"]
    history = fetch(db, """SELECT w::date AS week, coalesce(sum(d.units), 0)::int AS units
                           FROM generate_series(CAST(:o AS date) - 7 * CAST(:n AS int), CAST(:o AS date) - 7, interval '7 days') w
                           LEFT JOIN core.demand_history d ON d.product_id = :p AND d.demand_date >= w AND d.demand_date < w + interval '7 days'
                           GROUP BY 1 ORDER BY 1""", {"o": origin, "n": weeks, "p": product_id})
    fc = fetch(db, """SELECT forecast_date AS week, yhat::float AS yhat, yhat_lower::float AS yhat_lower, yhat_upper::float AS yhat_upper
                      FROM ml.inventory_forecasts WHERE product_id = :p AND warehouse_id IS NULL AND forecast_origin = :o
                      ORDER BY forecast_date""", {"p": product_id, "o": origin})
    return envelope({"product_id": product_id, "product_name": name[0]["name"], "forecast_origin": origin,
                     "history": history, "forecast": fc},
                    origin={"history": "real", "forecast": "derived (Phase 7)"},
                    notes=[] if fc else ["No live forecast: this product had no demand in the post-break weeks."])


@router.get("/inventory/policy", summary="Safety stock, reorder point, stockout probability and action per pair")
def policy(f: GlobalFilters = Depends(global_filters), page: Page = Depends(page_params),
           min_stockout_probability: float | None = Query(None, ge=0, le=1), action: str | None = Query(None, max_length=40),
           p: Principal = Depends(authorize(*ALL))):
    sql = """SELECT ip.product_id, pr.name AS product_name, ip.warehouse_id, w.code AS warehouse_code, ip.as_of_date,
                    ip.segment, ip.model_name, ip.protection_weeks::float AS protection_weeks,
                    ip.expected_lt_demand::float AS expected_lt_demand, ip.service_level::float AS service_level,
                    ip.safety_stock::float AS safety_stock, ip.reorder_point::float AS reorder_point, ip.on_hand, ip.on_order,
                    ip.stockout_probability::float AS stockout_probability, ip.days_of_supply::float AS days_of_supply,
                    ip.action, ip.method_version
             FROM analytics.inventory_policy ip JOIN core.products pr USING (product_id) JOIN core.warehouses w USING (warehouse_id)
             WHERE ip.as_of_date = (SELECT max(as_of_date) FROM analytics.inventory_policy)"""
    w = apply_filters(f, {"product_id": "product_id", "warehouse_id": "warehouse_id"})
    if min_stockout_probability is not None:
        w.add("stockout_probability >= :msp", msp=min_stockout_probability); w.applied["min_stockout_probability"] = min_stockout_probability
    if action:
        w.add("action = :act", act=action); w.applied["action"] = action
    if page.q:
        w.add("(product_name ILIKE :q OR warehouse_code ILIKE :q)", q=f"%{page.q}%")
    order, label = order_by(page.sort, {k: k for k in ("stockout_probability", "days_of_supply", "product_id",
                                                        "warehouse_code", "safety_stock", "on_hand")},
                            "stockout_probability DESC NULLS LAST, product_id")
    return paged(read_db(), sql, w, page, order, sort_label=label, filename="inventory_policy",
                 origin={"demand": "real", "stock_on_hand_and_lead_times": "synthetic", "policy": "derived (Phase 7)"})


@router.get("/inventory/positions", summary="Latest stock position per product and warehouse")
def positions(f: GlobalFilters = Depends(global_filters), page: Page = Depends(page_params),
              p: Principal = Depends(authorize(*ALL))):
    sql = """SELECT v.warehouse_id, w.code AS warehouse_code, v.product_id, pr.name AS product_name, v.snapshot_date,
                    v.on_hand, v.on_order, v.avg_daily_demand_8w::float AS avg_daily_demand_8w,
                    v.days_of_supply::float AS days_of_supply, v.data_origin
             FROM analytics.v_inventory_latest v JOIN core.warehouses w USING (warehouse_id) JOIN core.products pr USING (product_id)"""
    w = apply_filters(f, {"product_id": "product_id", "warehouse_id": "warehouse_id"})
    if page.q:
        w.add("(product_name ILIKE :q OR warehouse_code ILIKE :q)", q=f"%{page.q}%")
    order, label = order_by(page.sort, {k: k for k in ("days_of_supply", "on_hand", "product_id", "warehouse_code")},
                            "days_of_supply NULLS LAST, product_id")
    return paged(read_db(), sql, w, page, order, sort_label=label, filename="inventory_positions",
                 origin="synthetic inventory; demand rate from real orders")


@router.get("/inventory/transfers", summary="Proposed stock transfers between warehouses (Phase 7)")
def transfers(f: GlobalFilters = Depends(global_filters), p: Principal = Depends(authorize(*ALL))) -> dict:
    w = apply_filters(f, {"product_id": "c.product_id"})
    rows = fetch(read_db(), f"""SELECT c.candidate_id, c.as_of_date, c.product_id, pr.name AS product_name,
                                      fw.code AS from_warehouse, tw.code AS to_warehouse, c.units, c.route_id,
                                      c.transit_days, c.est_cost::float AS est_cost, c.faster_than_supplier
                               FROM analytics.redistribution_candidates c JOIN core.products pr USING (product_id)
                               JOIN core.warehouses fw ON fw.warehouse_id = c.from_warehouse_id
                               JOIN core.warehouses tw ON tw.warehouse_id = c.to_warehouse_id
                               WHERE {w.sql} ORDER BY c.est_cost""", w.params)
    return envelope(rows, origin="derived from synthetic stock and lanes", w=w)
