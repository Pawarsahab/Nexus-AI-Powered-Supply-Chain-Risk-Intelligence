"""Logistics network (Module D): the graph for visualisation, node metrics, paths and what-if disruption."""

from typing import Literal

from fastapi import APIRouter, Depends, Query

from backend.app.api.deps import ALL, Principal, authorize, read_db
from backend.app.api.query import Page, Where, envelope, fetch, order_by, page_params, paged
from backend.app.core.errors import ApiError
from backend.app.graph import algorithms as A
from backend.app.services import runtime

router = APIRouter(prefix="/network", tags=["network"])

_ORIGIN = {"suppliers_warehouses_carriers_lanes": "synthetic", "regions_and_outbound_volumes": "real",
           "metrics": "derived (Phase 8)"}
_METRICS = """SELECT node_key, node_type, label, in_degree, out_degree, betweenness::float AS betweenness,
                     pagerank::float AS pagerank, is_articulation_point, units_lost, share_units_lost::float AS share_units_lost,
                     value_lost::float AS value_lost, regions_cut, customers_cut, products_affected, criticality,
                     risk_score::float AS risk_score, risk_label, as_of_date
              FROM analytics.network_node_metrics
              WHERE as_of_date = (SELECT max(as_of_date) FROM analytics.network_node_metrics)"""


def _ids(s: str | None) -> list[str]:
    return [x.strip() for x in (s or "").split(",") if x.strip()][:20]


@router.get("/graph", summary="Nodes and lanes for the network map, with each node's metrics")
def graph(p: Principal = Depends(authorize(*ALL))) -> dict:
    G = runtime.network(read_db())["graph"]
    metrics = {r["node_key"]: r for r in fetch(read_db(), _METRICS, {})}
    keep = {"supplier", "warehouse", "dc", "region", "carrier"}
    nodes = [{"id": n, **{k: d.get(k) for k in ("type", "label", "name", "lat", "lon", "market", "country")},
              "metrics": metrics.get(n)} for n, d in G.nodes(data=True) if d["type"] in keep]
    edges = [{"source": u, "target": v, "route_id": k, **{x: d[x] for x in ("kind", "carrier", "mode", "cost", "days",
                                                                             "capacity", "units")}}
             for u, v, k, d in G.edges(keys=True, data=True) if d["kind"] in ("inbound", "transfer", "outbound")]
    return envelope({"nodes": nodes, "edges": edges}, origin=_ORIGIN,
                    notes=["Node ids: S:<supplier_id>, W:<warehouse_id>, R:<order region>, C:<carrier_id>."])


@router.get("/nodes", summary="Node metrics: centrality, articulation points, impact if lost")
def nodes(page: Page = Depends(page_params), node_type: Literal["supplier", "warehouse", "dc", "region", "carrier"] | None = None,
          criticality: str | None = Query(None, max_length=20), p: Principal = Depends(authorize(*ALL))):
    w = Where()
    if node_type:
        w.add("node_type = :t", t=node_type); w.applied["node_type"] = node_type
    if criticality:
        w.add("criticality = :c", c=criticality); w.applied["criticality"] = criticality
    if page.q:
        w.add("(label ILIKE :q OR node_key ILIKE :q)", q=f"%{page.q}%")
    order, label = order_by(page.sort, {k: k for k in ("share_units_lost", "betweenness", "pagerank", "risk_score", "label")},
                            "share_units_lost DESC NULLS LAST, node_key")
    return paged(read_db(), _METRICS, w, page, order, sort_label=label, origin=_ORIGIN, filename="network_nodes")


@router.get("/paths", summary="Best and alternative paths between two nodes (FR-D-3, FR-D-5)")
def paths(source: str = Query(..., max_length=80, description="e.g. S:12 or P:1004 (any supplier of the product)"),
          target: str = Query(..., max_length=80, description="e.g. R:Western Europe or W:3"),
          by: Literal["cost", "days", "combined"] = "combined", k: int = Query(3, ge=1, le=5),
          avoid_nodes: str | None = Query(None, max_length=400), avoid_carriers: str | None = Query(None, max_length=200),
          p: Principal = Depends(authorize(*ALL))) -> dict:
    net = runtime.network(read_db())
    G, alpha = net["graph"], net["cfg"]["paths"]["combined_alpha"]
    for n in (source, target):
        if n not in G:
            raise ApiError(404, f"node {n} not found")
    try:
        found = A.alternative_paths(G, source, target, k=k, by=by, alpha=alpha, avoid_nodes=_ids(avoid_nodes),
                                    avoid_carriers=_ids(avoid_carriers))
    except KeyError as e:
        raise ApiError(422, str(e).strip("'")) from None
    return envelope({"source": source, "target": target, "by": by, "paths": found}, origin=_ORIGIN,
                    notes=[] if found else ["No path connects these nodes with the given exclusions."])


@router.get("/disruption", summary="What demand is cut if nodes, lanes or carriers are removed (FR-D-6)")
def disruption(nodes: str | None = Query(None, max_length=400, description="Comma separated, e.g. W:3,S:12"),
               routes: str | None = Query(None, max_length=400), carriers: str | None = Query(None, max_length=200),
               p: Principal = Depends(authorize(*ALL))) -> dict:
    net = runtime.network(read_db())
    G = net["graph"]
    drop_n, drop_c = _ids(nodes), _ids(carriers)
    try:
        drop_r = [int(x) for x in _ids(routes)]
    except ValueError:
        raise ApiError(422, "routes must be route ids") from None
    missing = [n for n in drop_n + drop_c if n not in G]
    if missing:
        raise ApiError(404, f"unknown nodes: {', '.join(missing)}")
    if not (drop_n or drop_r or drop_c):
        raise ApiError(422, "give at least one node, route or carrier to remove")
    r = A.disruption(G, net["inputs"], drop_n, drop_r, drop_c)
    top = r.pop("lost_detail").head(20)
    r["largest_lost_flows"] = top.to_dict(orient="records")
    return envelope(r, origin=_ORIGIN, notes=["Capacity is not checked here; /scenarios re-optimises with capacities."])
