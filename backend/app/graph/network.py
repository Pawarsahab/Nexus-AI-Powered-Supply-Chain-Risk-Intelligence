"""Supply network graph (FR-D-1).

One directed multigraph with typed nodes and edges:

nodes  S:<supplier_id>   supplier          (synthetic)
       W:<warehouse_id>  warehouse or dc   (synthetic)
       R:<order_region>  customer region   (real region names)
       P:<product_id>    product           (real)
       C:<carrier_id>    carrier           (synthetic)

flow edges (one per route, key = route_id; physical movement of goods)
       S -> W  inbound      W -> W  transfer      W -> R  outbound
relation edges (no flow)
       S -> P  supplies     (supplier_products; is_primary)
       C -> S|W operates_from  (the carrier runs at least one lane from that node)

Flow volume on a lane = units moved in the configured window: real order units for outbound
lanes (shipments.route_id), synthetic purchase-order quantities for inbound lanes. Transfers had
no historical volume (the simulation never transferred stock).
"""

from __future__ import annotations

from pathlib import Path

import networkx as nx
import pandas as pd
import yaml
from sqlalchemy import Engine, text

ROOT = Path(__file__).resolve().parents[3]
FLOW_KINDS = ("inbound", "transfer", "outbound")


def load_config(path: Path | None = None) -> dict:
    return yaml.safe_load((path or ROOT / "configs" / "network.yaml").read_text(encoding="utf-8"))


def load_inputs(engine: Engine, cfg: dict) -> dict[str, pd.DataFrame]:
    w = cfg["volume_window"]
    p = {"a": w["start"], "b": w["end"]}
    sql = {
        "suppliers": """SELECT supplier_id, code, name, country, lat, lon, tier FROM core.suppliers""",
        "warehouses": """SELECT warehouse_id, code, name, warehouse_type, market, city, country, lat, lon,
                                capacity_units FROM core.warehouses""",
        "regions": """SELECT order_region, market, centroid_lat AS lat, centroid_lon AS lon FROM core.order_regions""",
        "carriers": """SELECT carrier_id, code, name FROM core.carriers""",
        "products": """SELECT p.product_id, p.name, d.name AS department FROM core.products p
                       JOIN core.product_categories c USING (category_id)
                       JOIN core.departments d USING (department_id)""",
        "supplier_products": """SELECT supplier_id, product_id, is_primary, unit_cost::float AS unit_cost, lead_time_days,
                                       capacity_per_month FROM core.supplier_products""",
        "routes": """SELECT route_id, leg, origin_supplier_id, origin_warehouse_id, dest_warehouse_id, dest_region,
                            carrier_id, mode, distance_km::float AS distance_km, cost_per_unit::float AS cost_per_unit,
                            transit_days, weekly_capacity_units, is_active
                     FROM core.transportation_routes""",
        # real demand: units per product and destination region in the window (cancelled orders excluded)
        "demand": """SELECT oi.product_id, o.order_region, sum(oi.quantity)::int AS units,
                            sum(oi.net_amount)::float AS value, count(DISTINCT o.customer_id) AS customers
                     FROM core.order_items oi JOIN core.orders o USING (order_id)
                     JOIN core.shipments s USING (order_id)
                     WHERE NOT s.is_cancelled AND o.order_ts >= :a AND o.order_ts < :b
                     GROUP BY 1, 2""",
        "customers_by_region": """SELECT o.order_region, count(DISTINCT o.customer_id) AS customers
                                  FROM core.orders o JOIN core.shipments s USING (order_id)
                                  WHERE NOT s.is_cancelled AND o.order_ts >= :a AND o.order_ts < :b GROUP BY 1""",
        "outbound_volume": """SELECT s.route_id, sum(oi.quantity)::int AS units
                              FROM core.shipments s JOIN core.orders o USING (order_id)
                              JOIN core.order_items oi USING (order_id)
                              WHERE NOT s.is_cancelled AND o.order_ts >= :a AND o.order_ts < :b GROUP BY 1""",
        "inbound_volume": """SELECT supplier_id, warehouse_id, sum(qty)::int AS units FROM core.purchase_orders
                             WHERE order_date >= :a AND order_date < :b GROUP BY 1, 2""",
    }
    with engine.connect() as conn:
        return {k: pd.read_sql(text(q), conn, params=p) for k, q in sql.items()}


def _origin(r) -> str:
    return f"S:{int(r.origin_supplier_id)}" if r.leg == "inbound" else f"W:{int(r.origin_warehouse_id)}"


def _dest(r) -> str:
    return f"R:{r.dest_region}" if r.leg == "outbound" else f"W:{int(r.dest_warehouse_id)}"


def build_graph(inp: dict[str, pd.DataFrame]) -> nx.MultiDiGraph:
    G: nx.MultiDiGraph = nx.MultiDiGraph(name="nexus_supply_network")
    for r in inp["suppliers"].itertuples(index=False):
        G.add_node(f"S:{r.supplier_id}", type="supplier", label=r.code, name=r.name, country=r.country,
                   lat=float(r.lat), lon=float(r.lon), tier=int(r.tier), data_origin="synthetic")
    for r in inp["warehouses"].itertuples(index=False):
        G.add_node(f"W:{r.warehouse_id}", type="dc" if r.warehouse_type == "dc" else "warehouse", label=r.code,
                   name=r.name, market=r.market, country=r.country, lat=float(r.lat), lon=float(r.lon),
                   capacity_units=int(r.capacity_units), data_origin="synthetic")
    for r in inp["regions"].itertuples(index=False):
        G.add_node(f"R:{r.order_region}", type="region", label=r.order_region, market=r.market,
                   lat=float(r.lat), lon=float(r.lon), data_origin="real")
    for r in inp["carriers"].itertuples(index=False):
        G.add_node(f"C:{r.carrier_id}", type="carrier", label=r.code, name=r.name, data_origin="synthetic")
    sold = set(inp["demand"]["product_id"]) | set(inp["supplier_products"]["product_id"])
    for r in inp["products"][inp["products"]["product_id"].isin(sold)].itertuples(index=False):
        G.add_node(f"P:{r.product_id}", type="product", label=str(r.product_id), name=r.name,
                   department=r.department, data_origin="real")

    out_vol = dict(zip(inp["outbound_volume"]["route_id"], inp["outbound_volume"]["units"]))
    in_vol = {(s, w): u for s, w, u in inp["inbound_volume"].itertuples(index=False)}
    for r in inp["routes"].itertuples(index=False):
        if not r.is_active:
            continue
        if r.leg == "outbound":
            vol = out_vol.get(r.route_id, 0)
        elif r.leg == "inbound":
            # PO volume per supplier-warehouse pair; inbound lanes are one per pair
            vol = in_vol.get((int(r.origin_supplier_id), int(r.dest_warehouse_id)), 0)
        else:
            vol = 0
        G.add_edge(_origin(r), _dest(r), key=int(r.route_id), kind=r.leg, route_id=int(r.route_id),
                   carrier=f"C:{r.carrier_id}", mode=r.mode, cost=float(r.cost_per_unit), days=int(r.transit_days),
                   distance_km=float(r.distance_km), capacity=int(r.weekly_capacity_units), units=int(vol),
                   data_origin="synthetic")
    for r in inp["supplier_products"].itertuples(index=False):
        G.add_edge(f"S:{r.supplier_id}", f"P:{r.product_id}", key=f"sp{r.supplier_id}-{r.product_id}",
                   kind="supplies", is_primary=bool(r.is_primary), unit_cost=float(r.unit_cost),
                   lead_time_days=int(r.lead_time_days), capacity_per_month=int(r.capacity_per_month))
    origins = {(r.carrier_id, _origin(r)) for r in inp["routes"].itertuples(index=False) if r.is_active}
    for c, o in sorted(origins):
        G.add_edge(f"C:{c}", o, key=f"op{c}-{o}", kind="operates_from")
    return G


def flow_graph(G: nx.MultiDiGraph, drop_nodes=(), drop_routes=(), drop_carriers=()) -> nx.MultiDiGraph:
    """Flow subgraph (suppliers, warehouses, regions and lanes) with optional removals."""
    drop_nodes, drop_routes, drop_carriers = set(drop_nodes), set(drop_routes), set(drop_carriers)
    F: nx.MultiDiGraph = nx.MultiDiGraph()
    F.add_nodes_from((n, d) for n, d in G.nodes(data=True)
                     if d["type"] in ("supplier", "warehouse", "dc", "region") and n not in drop_nodes)
    for u, v, k, d in G.edges(keys=True, data=True):
        if d["kind"] in FLOW_KINDS and u in F and v in F and k not in drop_routes and d["carrier"] not in drop_carriers:
            F.add_edge(u, v, key=k, **d)
    return F


def collapse(F: nx.MultiDiGraph, weight: str | None = None) -> nx.DiGraph:
    """One edge per node pair: units summed, the cheapest lane under `weight` kept as `best_route`."""
    D: nx.DiGraph = nx.DiGraph()
    D.add_nodes_from(F.nodes(data=True))
    for u, v, k, d in F.edges(keys=True, data=True):
        w = d.get(weight, 0.0) if weight else 0.0
        if D.has_edge(u, v):
            e = D[u][v]
            e["units"] += d["units"]; e["lanes"] += 1
            if weight and w < e["weight"]:
                e.update(weight=w, best_route=k, carrier=d["carrier"], mode=d["mode"], cost=d["cost"], days=d["days"])
        else:
            D.add_edge(u, v, units=d["units"], lanes=1, weight=w, best_route=k, carrier=d["carrier"], mode=d["mode"],
                       cost=d["cost"], days=d["days"], kind=d["kind"])
    return D


def summary(G: nx.MultiDiGraph) -> dict:
    nodes = pd.Series([d["type"] for _, d in G.nodes(data=True)]).value_counts().to_dict()
    edges = pd.Series([d["kind"] for *_, d in G.edges(data=True)]).value_counts().to_dict()
    return {"nodes": int(G.number_of_nodes()), "edges": int(G.number_of_edges()), "node_types": nodes, "edge_kinds": edges}
