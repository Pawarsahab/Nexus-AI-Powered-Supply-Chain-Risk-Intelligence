"""Shipment intelligence (Module B): shipments with their stored delay predictions, a shipment's
events, and live scoring by the production delay model (FR-B-7)."""

import logging
from typing import Literal

from fastapi import APIRouter, Depends, Query

from backend.app.api.deps import ALL, Principal, authorize, read_db
from backend.app.api.query import GlobalFilters, Page, apply_filters, envelope, fetch, global_filters, order_by, page_params, paged
from backend.app.core.errors import ApiError, not_found
from backend.app.services import runtime

router = APIRouter(prefix="/shipments", tags=["shipments"])
log = logging.getLogger("nexus.api")

ModelName = Literal["shipment_delay", "shipment_delay_demo"]

_SQL = """
    WITH pred AS (
        SELECT DISTINCT ON (p.shipment_id) p.shipment_id, p.probability::float AS delay_probability, p.risk_band,
               p.predicted_at, m.version AS model_version
        FROM ml.risk_predictions p JOIN ml.model_registry m USING (model_id)
        WHERE m.name = :model AND m.stage = 'production'
        ORDER BY p.shipment_id, p.predicted_at DESC)
    SELECT s.shipment_id, s.order_id, s.order_date, s.market, s.order_region, s.customer_segment, s.shipping_mode,
           s.delivery_status, s.is_late, s.delay_days, s.promised_date, s.actual_date, s.warehouse_id, s.warehouse_code,
           s.carrier_code, s.units, s.order_value::float AS order_value, s.freight_cost::float AS freight_cost,
           pred.delay_probability, pred.risk_band, pred.model_version, s.data_origin, s.link_origin
    FROM analytics.v_shipments s LEFT JOIN pred USING (shipment_id)"""

_FILTERS = {"date_from": "order_date", "date_to": "order_date", "market": "market", "order_region": "order_region",
            "shipping_mode": "shipping_mode", "customer_segment": "customer_segment", "warehouse_id": "warehouse_id",
            "shipment_status": "delivery_status", "risk_category": "risk_band"}
_SORT = {k: k for k in ("shipment_id", "order_date", "delay_days", "order_value", "delay_probability", "market",
                        "shipping_mode", "delivery_status")}
_ORIGIN = {"orders_dates_status": "real (DataCo)", "warehouse_carrier_freight": "synthetic (link_origin)",
           "delay_probability": "derived (Phase 5 model; stored for the replayed January 2018 window only)"}


@router.get("", summary="Shipments with filters, search, sorting, pagination and CSV export")
def list_shipments(f: GlobalFilters = Depends(global_filters), page: Page = Depends(page_params),
                   late: bool | None = None, scored_only: bool = False, model: ModelName = "shipment_delay",
                   p: Principal = Depends(authorize(*ALL))):
    w = apply_filters(f, _FILTERS)
    if f.product_id is not None:
        w.ignored.remove("product_id")
        w.add("order_id IN (SELECT order_id FROM core.order_items WHERE product_id = :pid)", pid=f.product_id)
        w.applied["product_id"] = f.product_id
    if late is not None:
        w.add("is_late = :late", late=late); w.applied["late"] = late
    if scored_only:
        w.add("delay_probability IS NOT NULL"); w.applied["scored_only"] = True
    if page.q:
        if page.q.isdigit():
            w.add("(shipment_id = :qn OR order_id = :qn)", qn=int(page.q))
        else:
            w.add("(warehouse_code ILIKE :q OR carrier_code ILIKE :q OR order_region ILIKE :q)", q=f"%{page.q}%")
    w.params["model"] = model
    order, label = order_by(page.sort, _SORT, "order_date DESC, shipment_id DESC")
    return paged(read_db(), _SQL, w, page, order, origin=_ORIGIN, sort_label=label, filename="shipments",
                 notes=["supplier_id does not apply to customer shipments"] if f.supplier_id else None)


@router.get("/{shipment_id}", summary="One shipment with its events and stored predictions")
def get_shipment(shipment_id: int, p: Principal = Depends(authorize(*ALL))) -> dict:
    db = read_db()
    rows = fetch(db, f"SELECT * FROM ({_SQL}) x WHERE shipment_id = :id", {"id": shipment_id, "model": "shipment_delay"})
    if not rows:
        raise not_found(f"shipment {shipment_id}")
    events = fetch(db, """SELECT event_type, event_ts, location, data_origin FROM core.shipment_events
                          WHERE shipment_id = :id ORDER BY event_ts, event_id""", {"id": shipment_id})
    preds = fetch(db, """SELECT m.name AS model, m.version, p.probability::float AS probability, p.predicted_class,
                                p.risk_band, p.top_features, p.batch_id, p.predicted_at
                         FROM ml.risk_predictions p JOIN ml.model_registry m USING (model_id)
                         WHERE p.shipment_id = :id ORDER BY p.predicted_at DESC""", {"id": shipment_id})
    return envelope({**rows[0], "events": events, "predictions": preds}, origin=_ORIGIN)


@router.get("/{shipment_id}/score", summary="Score one shipment now with the production delay model (FR-B-7)")
def score(shipment_id: int, model: ModelName = Query("shipment_delay"), p: Principal = Depends(authorize(*ALL))) -> dict:
    db = read_db()
    feats = runtime.delay_features(db)
    if shipment_id not in feats.index:
        raise not_found(f"shipment {shipment_id}")
    try:
        model_id, bundle = runtime.delay_model(db, model)
    except (LookupError, OSError):       # no production version, or its file is missing
        log.exception("delay model could not be loaded")
        raise ApiError(503, "the delay model is not available") from None
    row = bundle.score(feats.loc[[shipment_id]]).iloc[0].to_dict()
    meta = fetch(db, "SELECT name, version, stage, trained_at FROM ml.model_registry WHERE model_id = :m", {"m": model_id})[0]
    notes = ["Live score from features known at order time; not stored."]
    if model == "shipment_delay_demo":
        notes.append("Demo model: trained on a synthetic label, shows the method only (ADR 0003).")
    else:
        notes.append("The real model mostly reflects shipping mode (data limitation L1).")
    return envelope({**row, "model": meta, "threshold": float(bundle.threshold)},
                    origin="derived (real order features, synthetic warehouse and carrier features)", notes=notes)
