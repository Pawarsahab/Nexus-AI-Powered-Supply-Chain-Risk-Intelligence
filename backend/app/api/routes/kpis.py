"""Executive KPIs (Module A) from the Phase 4 KPI engine, with their definitions and data origin."""

from datetime import date

from fastapi import APIRouter, Depends

from backend.app.analytics import kpis as K
from backend.app.api.deps import ALL, Principal, authorize, read_db
from backend.app.api.query import GlobalFilters, Where, apply_filters, envelope, fetch, global_filters
from backend.app.core.api_settings import get_api_settings
from backend.app.core.cache import cache

router = APIRouter(prefix="/kpis", tags=["kpis"])

_KPI_FILTERS = ("date_from", "date_to", "market", "order_region", "shipping_mode", "customer_segment",
                "warehouse_id", "product_id", "supplier_id")


@router.get("", summary="All business KPIs with definitions and data origin")
def kpis(f: GlobalFilters = Depends(global_filters), p: Principal = Depends(authorize(*ALL))) -> dict:
    kf = K.KpiFilters(**{k: getattr(f, k) for k in _KPI_FILTERS})
    as_of = date.fromisoformat(get_api_settings()["as_of"])
    key = ("kpis", kf)

    def build():
        out = K.all_kpis(read_db(), kf)
        # the live delay KPIs describe the as-of date in configs/api.yaml
        return [k.as_dict() for k in out if k.key not in ("high_risk_shipments", "estimated_disruption_exposure")] + \
               [k.as_dict() for k in K.delay_risk_kpis(read_db(), kf, as_of)]
    data = cache.get_or_set(key, build)
    w = Where(applied={k: v for k, v in f.given().items() if k in _KPI_FILTERS},
              ignored=[k for k in f.given() if k not in _KPI_FILTERS])
    origins = sorted({k["data_origin"] for k in data})
    return envelope(data, origin={"kpis": "per item (data_origin field)", "values": origins}, w=w,
                    notes=["Each KPI applies the filters that fit its data; see each definition.",
                           "available=false means the inputs have not been produced; no number is shown."])


@router.get("/monthly", summary="Monthly shipment KPIs (trend)")
def monthly(f: GlobalFilters = Depends(global_filters), p: Principal = Depends(authorize(*ALL))) -> dict:
    w = apply_filters(f, {"date_from": "order_month", "date_to": "order_month"})
    rows = cache.get_or_set(("monthly", tuple(sorted(w.params.items()))), lambda: fetch(
        read_db(), f"SELECT * FROM analytics.v_kpi_monthly WHERE {w.sql} ORDER BY order_month", w.params))
    return envelope(rows, origin={"shipments": "real", "transportation_cost_synthetic": "synthetic"}, w=w,
                    notes=["Monthly view covers all markets; use /kpis for filtered figures."])
