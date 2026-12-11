"""Executive KPIs (Module A) from the Phase 4 KPI engine, with their definitions and data origin."""

from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends

from backend.app.analytics import kpis as K
from backend.app.api.deps import ALL, Principal, authorize, read_db
from backend.app.api.query import GlobalFilters, Where, apply_filters, envelope, fetch, global_filters
from backend.app.core.api_settings import get_api_settings
from backend.app.core.cache import cache
from backend.app.services import runtime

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


_SHIP_FILTERS = {"date_from": "order_date", "date_to": "order_date", "market": "market", "order_region": "order_region",
                 "shipping_mode": "shipping_mode", "customer_segment": "customer_segment", "warehouse_id": "warehouse_id",
                 "shipment_status": "delivery_status"}
_OTD = """count(*) AS shipments, count(*) FILTER (WHERE is_late = 1) AS late_shipments,
          round(100.0 * count(*) FILTER (WHERE NOT is_cancelled AND is_late = 0)
                / nullif(count(*) FILTER (WHERE NOT is_cancelled), 0), 2)::float AS otd_pct,
          round(avg(delay_days) FILTER (WHERE is_late = 1), 3)::float AS avg_delay_days_late,
          round(sum(order_value), 2)::float AS sales_net"""


def _cached(name: str, w: Where, sql: str, extra: tuple = ()) -> list[dict]:
    return cache.get_or_set((name, *extra, tuple(sorted(w.params.items()))), lambda: fetch(read_db(), sql, w.params))


@router.get("/trend", summary="On-time delivery and delay by week or month, with the global filters (FR-A-2)")
def trend(grain: Literal["week", "month"] = "month", f: GlobalFilters = Depends(global_filters),
          p: Principal = Depends(authorize(*ALL))) -> dict:
    w = apply_filters(f, _SHIP_FILTERS)
    rows = _cached("trend", w, f"""SELECT date_trunc('{grain}', order_date)::date AS period, {_OTD}
                                   FROM analytics.v_shipments WHERE {w.sql} GROUP BY 1 ORDER BY 1""", (grain,))
    return envelope(rows, origin="real", w=w,
                    notes=["OTD = delivered on time / delivered; cancelled shipments are excluded.",
                           "The first and last period may be partial."])


@router.get("/regions", summary="Shipments and delay rate by destination region, with map coordinates (FR-A-3)")
def regions(f: GlobalFilters = Depends(global_filters), p: Principal = Depends(authorize(*ALL))) -> dict:
    w = apply_filters(f, _SHIP_FILTERS)
    rows = _cached("regions", w, f"""SELECT order_region, min(market) AS market, {_OTD}
                                     FROM analytics.v_shipments WHERE {w.sql} GROUP BY order_region ORDER BY shipments DESC""")
    G = runtime.network(read_db())["graph"]
    pos = {d["label"]: (d.get("lat"), d.get("lon")) for n, d in G.nodes(data=True) if d["type"] == "region"}
    out = []
    for r in rows:
        lat, lon = pos.get(r["order_region"], (None, None))
        out.append({**r, "late_pct": None if r["otd_pct"] is None else round(100 - r["otd_pct"], 2), "lat": lat, "lon": lon})
    return envelope(out, origin="real", w=w,
                    notes=["Points are approximate region centres (configs/synthetic.yaml), not facilities."])
