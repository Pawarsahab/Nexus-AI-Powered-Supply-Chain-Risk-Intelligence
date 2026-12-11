"""Supplier risk intelligence (Module C): latest risk scores, history and purchase-order performance."""

from datetime import date

from fastapi import APIRouter, Depends, Query

from backend.app.analytics import supplier_risk as SR
from backend.app.api.deps import ALL, Principal, authorize, read_db
from backend.app.api.query import GlobalFilters, Page, apply_filters, envelope, fetch, global_filters, order_by, \
    page_params, paged
from backend.app.core.errors import ApiError, not_found
from backend.app.services import runtime

router = APIRouter(prefix="/suppliers", tags=["suppliers"])

_LATEST = """
    WITH latest AS (
        SELECT DISTINCT ON (supplier_id) supplier_id, as_of_date, reliability_score::float AS reliability_score,
               risk_score::float AS risk_score, risk_category, components, method_version
        FROM analytics.supplier_risk_scores WHERE as_of_date <= COALESCE(CAST(:as_of AS date), as_of_date)
        ORDER BY supplier_id, as_of_date DESC)
    SELECT s.supplier_id, s.code, s.name, s.country, s.region, s.tier, s.status, l.as_of_date, l.reliability_score,
           l.risk_score, l.risk_category, (l.components->>'spend')::float AS spend_6m,
           (l.components->>'deteriorating')::boolean AS deteriorating, l.method_version, s.data_origin
    FROM core.suppliers s LEFT JOIN latest l USING (supplier_id)"""

_ORIGIN = {"suppliers": "synthetic", "scores": "derived from synthetic purchase orders (Phase 6, heuristic risk score)"}
_SORT = {k: k for k in ("code", "risk_score", "reliability_score", "spend_6m", "country", "tier")}


@router.get("", summary="Suppliers with their latest risk score (date_to picks the score date)")
def list_suppliers(f: GlobalFilters = Depends(global_filters), page: Page = Depends(page_params),
                   p: Principal = Depends(authorize(*ALL))):
    w = apply_filters(f, {"supplier_id": "supplier_id", "risk_category": "risk_category"})
    w.params["as_of"] = f.date_to
    if f.date_to:
        w.ignored.remove("date_to"); w.applied["date_to"] = f.date_to
    if f.product_id is not None:
        w.ignored.remove("product_id")
        w.add("supplier_id IN (SELECT supplier_id FROM core.supplier_products WHERE product_id = :pid)", pid=f.product_id)
        w.applied["product_id"] = f.product_id
    if page.q:
        w.add("(code ILIKE :q OR name ILIKE :q OR country ILIKE :q)", q=f"%{page.q}%")
    order, label = order_by(page.sort, _SORT, "risk_score DESC NULLS LAST, code")
    return paged(read_db(), _LATEST, w, page, order, origin=_ORIGIN, sort_label=label, filename="suppliers")


@router.get("/method", summary="How the scores are built: weights, bounds and category cut-offs (FR-C-2)")
def method(p: Principal = Depends(authorize(*ALL))) -> dict:
    c = runtime.config("supplier_risk.yaml")
    return envelope({k: c[k] for k in ("method_version", "window_months", "reliability", "risk", "deterioration")},
                    origin="config")


@router.get("/compare", summary="Up to 4 suppliers side by side (FR-C-6)")
def compare(ids: list[int] = Query(..., description="Repeat the parameter: ids=1&ids=2"),
            p: Principal = Depends(authorize(*ALL))) -> dict:
    ids = list(dict.fromkeys(ids))
    if not 1 <= len(ids) <= 4:
        raise ApiError(422, "compare between 1 and 4 suppliers")
    keys = ("otd", "mean_delay_days", "fill_rate", "defect_rate", "price_cv", "spend_share", "sole_source_share",
            "lead_time_days", "disruptions", "deteriorating")
    rows = fetch(read_db(), f"""SELECT x.*, (SELECT components FROM analytics.supplier_risk_scores z
                                             WHERE z.supplier_id = x.supplier_id ORDER BY as_of_date DESC LIMIT 1) AS c
                                FROM ({_LATEST}) x WHERE supplier_id = ANY(:ids)""", {"ids": ids, "as_of": None})
    missing = set(ids) - {r["supplier_id"] for r in rows}
    if missing:
        raise not_found(f"supplier {min(missing)}")
    out = [{**{k: v for k, v in r.items() if k != "c"}, "kpis": {k: (r["c"] or {}).get(k) for k in keys}} for r in rows]
    return envelope(sorted(out, key=lambda r: ids.index(r["supplier_id"])), origin=_ORIGIN)


@router.get("/alternatives/{product_id}", summary="Suppliers of one product ranked by risk, cost and lead time, with capacity (FR-C-7)")
def alternatives(product_id: int, p: Principal = Depends(authorize(*ALL))) -> dict:
    if not fetch(read_db(), "SELECT 1 AS x FROM core.products WHERE product_id = :p", {"p": product_id}):
        raise not_found(f"product {product_id}")
    df = SR.alternatives(read_db(), product_id)
    rows = df.astype(object).where(df.notna(), None).to_dict(orient="records")
    return envelope(rows, origin=_ORIGIN, notes=["Only one supplier can make this product."] if len(rows) == 1 else None)


@router.get("/{supplier_id}", summary="One supplier: latest score with components, products and score history")
def get_supplier(supplier_id: int, p: Principal = Depends(authorize(*ALL))) -> dict:
    db = read_db()
    rows = fetch(db, f"SELECT * FROM ({_LATEST}) x WHERE supplier_id = :id", {"id": supplier_id, "as_of": None})
    if not rows:
        raise not_found(f"supplier {supplier_id}")
    latest = fetch(db, """SELECT components FROM analytics.supplier_risk_scores WHERE supplier_id = :id
                          ORDER BY as_of_date DESC LIMIT 1""", {"id": supplier_id})
    history = fetch(db, """SELECT as_of_date, reliability_score::float AS reliability_score, risk_score::float AS risk_score,
                                  risk_category FROM analytics.supplier_risk_scores WHERE supplier_id = :id
                           ORDER BY as_of_date""", {"id": supplier_id})
    products = fetch(db, """SELECT sp.product_id, pr.name, sp.is_primary, sp.unit_cost::float AS unit_cost, sp.lead_time_days,
                                   sp.capacity_per_month FROM core.supplier_products sp JOIN core.products pr USING (product_id)
                            WHERE sp.supplier_id = :id ORDER BY sp.is_primary DESC, pr.name""", {"id": supplier_id})
    return envelope({**rows[0], "components": latest[0]["components"] if latest else None, "history": history,
                     "products": products}, origin=_ORIGIN)


@router.get("/{supplier_id}/performance", summary="Monthly purchase-order performance of one supplier")
def performance(supplier_id: int, date_from: date | None = None, date_to: date | None = None,
                p: Principal = Depends(authorize(*ALL))) -> dict:
    w = apply_filters(GlobalFilters(date_from=date_from, date_to=date_to), {"date_from": "po_month", "date_to": "po_month"})
    w.add("supplier_id = :id", id=supplier_id)
    rows = fetch(read_db(), f"SELECT * FROM analytics.v_supplier_po_performance WHERE {w.sql} ORDER BY po_month", w.params)
    if not rows and not fetch(read_db(), "SELECT 1 AS x FROM core.suppliers WHERE supplier_id = :id", {"id": supplier_id}):
        raise not_found(f"supplier {supplier_id}")
    return envelope(rows, origin="synthetic purchase orders", w=w)
