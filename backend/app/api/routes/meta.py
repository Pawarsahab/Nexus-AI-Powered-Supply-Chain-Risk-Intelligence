"""Values for the global filters and the role permissions of every endpoint."""

from fastapi import APIRouter, Depends, Request

from backend.app.api.deps import ALL, Principal, api_routes, authorize, read_db
from backend.app.api.query import envelope, fetch
from backend.app.core.cache import cache

router = APIRouter(prefix="/meta", tags=["meta"])


@router.get("/filters", summary="Allowed values for the global filters (FR-P-3)")
def filters(p: Principal = Depends(authorize(*ALL))) -> dict:
    def build():
        db = read_db()
        col = lambda sql: [r["v"] for r in fetch(db, sql, {})]
        return {
            "market": col("SELECT DISTINCT market AS v FROM analytics.v_shipments ORDER BY 1"),
            "order_region": col("SELECT DISTINCT order_region AS v FROM analytics.v_shipments ORDER BY 1"),
            "shipping_mode": col("SELECT DISTINCT shipping_mode AS v FROM analytics.v_shipments ORDER BY 1"),
            "customer_segment": col("SELECT DISTINCT customer_segment AS v FROM analytics.v_shipments ORDER BY 1"),
            "shipment_status": col("SELECT DISTINCT delivery_status AS v FROM analytics.v_shipments ORDER BY 1"),
            "risk_category": ["low", "medium", "high", "critical"],
            "warehouses": fetch(db, "SELECT warehouse_id, code, name, warehouse_type, market FROM core.warehouses ORDER BY code", {}),
            "suppliers": fetch(db, "SELECT supplier_id, code, name, country FROM core.suppliers ORDER BY code", {}),
            "products": fetch(db, "SELECT product_id, name FROM core.products ORDER BY name", {}),
            "order_dates": fetch(db, "SELECT min(order_date) AS min, max(order_date) AS max FROM analytics.v_shipments", {})[0],
        }
    return envelope(cache.get_or_set("meta_filters", build),
                    origin={"markets_regions_modes_segments_products": "real", "warehouses_suppliers": "synthetic"})


@router.get("/permissions", summary="Which roles may call each endpoint (NFR-SEC-2)")
def permissions(request: Request, p: Principal = Depends(authorize(*ALL))) -> dict:
    out = [{"method": m, "path": path, "roles": list(roles) if roles else "public",
            "allowed_for_you": roles is None or p.role in roles} for m, path, roles in api_routes(request.app)]
    return envelope(sorted(out, key=lambda x: (x["path"], x["method"])), origin="derived")
