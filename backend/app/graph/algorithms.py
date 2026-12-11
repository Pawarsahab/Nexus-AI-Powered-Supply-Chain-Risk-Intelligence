"""Graph algorithms on the supply network: shortest and alternative paths (FR-D-3, FR-D-5),
centrality and single points of failure (FR-D-4), disruption propagation (FR-D-6) and route
concentration (FR-D-7). Everything is deterministic: same graph, same answer."""

from __future__ import annotations

from itertools import islice

import networkx as nx
import numpy as np
import pandas as pd

from backend.app.graph.network import FLOW_KINDS, collapse, flow_graph

WEIGHTS = ("cost", "days", "combined")


def add_weights(F: nx.MultiDiGraph, alpha: float) -> nx.MultiDiGraph:
    """Adds `combined` = alpha x cost / median cost + (1 - alpha) x days / median days to every lane."""
    costs = np.array([d["cost"] for *_, d in F.edges(data=True)])
    days = np.array([d["days"] for *_, d in F.edges(data=True)])
    mc = float(np.median(costs)) if costs.size else 1.0
    md = float(np.median(days)) if days.size and np.median(days) > 0 else 1.0
    for *_, d in F.edges(data=True):
        d["combined"] = alpha * d["cost"] / mc + (1 - alpha) * d["days"] / md
    return F


def _routing_graph(G, by, alpha, avoid_nodes=(), avoid_routes=(), avoid_carriers=()) -> nx.DiGraph:
    if by not in WEIGHTS:
        raise ValueError(f"weight must be one of {WEIGHTS}")
    F = add_weights(flow_graph(G, avoid_nodes, avoid_routes, avoid_carriers), alpha)
    return collapse(F, weight=by)


def _source(D: nx.DiGraph, G: nx.MultiDiGraph, src: str) -> str:
    """A product as source means 'from any of its suppliers': a virtual node linked to them at zero weight."""
    if not src.startswith("P:"):
        if src not in D:
            raise KeyError(f"{src} is not in the flow network (or was removed)")
        return src
    v = f"src:{src}"
    D.add_node(v, type="virtual")
    for s, _, d in G.in_edges(src, data=True):
        if d["kind"] == "supplies" and s in D:
            D.add_edge(v, s, weight=0.0, units=0, lanes=0, best_route=None, carrier=None, mode=None, cost=0.0,
                       days=0, kind="virtual")
    return v


def _describe(D: nx.DiGraph, path: list[str]) -> dict:
    legs = [{"from": u, "to": v, "route_id": D[u][v]["best_route"], "kind": D[u][v]["kind"], "carrier": D[u][v]["carrier"],
             "mode": D[u][v]["mode"], "cost_per_unit": D[u][v]["cost"], "transit_days": D[u][v]["days"]}
            for u, v in zip(path, path[1:]) if D[u][v]["kind"] != "virtual"]
    return {"nodes": [n for n in path if not n.startswith("src:")], "legs": legs,
            "cost_per_unit": round(sum(x["cost_per_unit"] for x in legs), 4),
            "transit_days": int(sum(x["transit_days"] for x in legs)),
            "weight": round(sum(D[u][v]["weight"] for u, v in zip(path, path[1:])), 4)}


def shortest_path(G: nx.MultiDiGraph, src: str, dst: str, by: str = "combined", alpha: float = 0.5,
                  avoid_nodes=(), avoid_routes=(), avoid_carriers=()) -> dict | None:
    """Cheapest path by cost per unit, transit days or the combined weight (FR-D-3). None if unreachable."""
    D = _routing_graph(G, by, alpha, avoid_nodes, avoid_routes, avoid_carriers)
    s = _source(D, G, src)
    if dst not in D:
        return None
    try:
        return _describe(D, nx.shortest_path(D, s, dst, weight="weight"))
    except nx.NetworkXNoPath:
        return None


def alternative_paths(G: nx.MultiDiGraph, src: str, dst: str, k: int = 3, by: str = "combined", alpha: float = 0.5,
                      avoid_nodes=(), avoid_routes=(), avoid_carriers=()) -> list[dict]:
    """Up to k loop-free paths in order of weight that avoid the given nodes, lanes or carriers (FR-D-5)."""
    D = _routing_graph(G, by, alpha, avoid_nodes, avoid_routes, avoid_carriers)
    s = _source(D, G, src)
    if dst not in D:
        return []
    try:
        return [_describe(D, p) for p in islice(nx.shortest_simple_paths(D, s, dst, weight="weight"), k)]
    except nx.NetworkXNoPath:
        return []


def centrality(G: nx.MultiDiGraph, alpha: float = 0.5) -> pd.DataFrame:
    """Degree (distinct neighbours), betweenness on the combined lane weight and PageRank on flow volume."""
    F = add_weights(flow_graph(G), alpha)
    D = collapse(F, weight="combined")
    bt = nx.betweenness_centrality(D, weight="weight", normalized=True)
    for _, _, d in D.edges(data=True):
        d["pr_weight"] = d["units"] + 1.0               # lanes without history still carry a little weight
    pr = nx.pagerank(D, weight="pr_weight")
    rows = [{"node": n, "type": d["type"], "label": d["label"], "in_degree": D.in_degree(n),
             "out_degree": D.out_degree(n), "betweenness": bt[n], "pagerank": pr[n]} for n, d in D.nodes(data=True)]
    return pd.DataFrame(rows)


def single_points_of_failure(G: nx.MultiDiGraph) -> dict:
    """Articulation points and bridges of the undirected flow network. A bridge served by a single lane
    (one carrier and mode) is a single lane of failure; one with parallel lanes fails only if the whole
    node pair is lost."""
    D = collapse(flow_graph(G))
    U: nx.Graph = nx.Graph()
    U.add_nodes_from(D.nodes(data=True))
    for u, v, d in D.edges(data=True):
        if U.has_edge(u, v):
            U[u][v]["lanes"] += d["lanes"]
        else:
            U.add_edge(u, v, lanes=d["lanes"])
    arts = sorted(nx.articulation_points(U))
    bridges = [{"a": u, "b": v, "lanes": U[u][v]["lanes"]} for u, v in nx.bridges(U)]
    return {"articulation_points": arts, "bridges": bridges,
            "single_lane_bridges": [b for b in bridges if b["lanes"] == 1]}


def disruption(G: nx.MultiDiGraph, inp: dict, drop_nodes=(), drop_routes=(), drop_carriers=()) -> dict:
    """Remove nodes, lanes or carriers and report what can no longer be supplied (FR-D-6).

    A (product, region) demand is served if some remaining supplier of the product reaches the region
    through remaining lanes. Volumes are the window's real order units and values. Capacity is not
    checked here (rerouted flow may exceed lane capacity; Phase 9 optimises with capacities)."""
    F = flow_graph(G, drop_nodes, drop_routes, drop_carriers)
    reach = {s: nx.descendants(F, s) for s, d in F.nodes(data=True) if d["type"] == "supplier"}
    sp = inp["supplier_products"]
    prod_reach: dict[int, set] = {}
    for pid, g in sp.groupby("product_id"):
        r = set()
        for s in g["supplier_id"]:
            r |= reach.get(f"S:{s}", set())
        prod_reach[pid] = r
    dem = inp["demand"]
    served = np.array([f"R:{reg}" in prod_reach.get(p, set()) for p, reg in zip(dem["product_id"], dem["order_region"])])
    lost = dem[~served]
    all_regions = set(inp["regions"]["order_region"])
    any_reach = set().union(*reach.values()) if reach else set()
    regions_cut = sorted(r for r in all_regions if f"R:{r}" not in any_reach)
    cust = inp["customers_by_region"].set_index("order_region")["customers"]
    total = dem["units"].sum()
    return {"removed": {"nodes": list(drop_nodes), "routes": list(drop_routes), "carriers": list(drop_carriers)},
            "regions_cut": regions_cut, "customers_cut": int(cust.reindex(regions_cut).fillna(0).sum()),
            "product_region_pairs_lost": int(len(lost)), "products_affected": int(lost["product_id"].nunique()),
            "units_lost": int(lost["units"].sum()), "value_lost": round(float(lost["value"].sum()), 2),
            "share_units_lost": round(float(lost["units"].sum() / total), 6) if total else 0.0,
            "lost_detail": lost.sort_values("units", ascending=False)}


def criticality_band(share: float, bands: dict) -> str:
    out = "none"
    for name in ("low", "medium", "high", "critical"):
        if share >= bands[name]:
            out = name
    return out


def impact_all(G: nx.MultiDiGraph, inp: dict, bands: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Disruption impact of removing each supplier, warehouse and carrier, and of each single lane."""
    rows = []
    for n, d in G.nodes(data=True):
        if d["type"] in ("supplier", "warehouse", "dc"):
            r = disruption(G, inp, drop_nodes=[n])
        elif d["type"] == "carrier":
            r = disruption(G, inp, drop_carriers=[n])
        else:
            continue
        rows.append({"node": n, "type": d["type"], "label": d["label"], "units_lost": r["units_lost"],
                     "share_units_lost": r["share_units_lost"], "value_lost": r["value_lost"],
                     "regions_cut": len(r["regions_cut"]), "customers_cut": r["customers_cut"],
                     "products_affected": r["products_affected"],
                     "criticality": criticality_band(r["share_units_lost"], bands)})
    nodes = pd.DataFrame(rows).sort_values("units_lost", ascending=False)
    lanes = []
    for u, v, k, d in G.edges(keys=True, data=True):
        if d["kind"] in FLOW_KINDS:
            r = disruption(G, inp, drop_routes=[k])
            if r["units_lost"] > 0:
                lanes.append({"route_id": k, "from": u, "to": v, "kind": d["kind"], "carrier": d["carrier"],
                              "mode": d["mode"], "units_lost": r["units_lost"], "share_units_lost": r["share_units_lost"]})
    return nodes, pd.DataFrame(lanes, columns=["route_id", "from", "to", "kind", "carrier", "mode", "units_lost",
                                                "share_units_lost"])


def concentration(G: nx.MultiDiGraph, top: int = 10) -> dict:
    """Share of window volume on the top lanes and carriers, per leg (FR-D-7). HHI in [0, 1]."""
    rows = [{"route_id": k, "from": u, "to": v, "kind": d["kind"], "carrier": d["carrier"], "mode": d["mode"],
             "units": d["units"]} for u, v, k, d in G.edges(keys=True, data=True) if d["kind"] in FLOW_KINDS]
    e = pd.DataFrame(rows)
    out = {}
    for leg, g in e.groupby("kind"):
        tot = g["units"].sum()
        if tot == 0:
            out[leg] = {"units": 0, "lanes": int(len(g)), "lanes_with_volume": 0, "note": "no volume in the window"}
            continue
        pairs = g.groupby(["from", "to"])["units"].sum().sort_values(ascending=False)
        carriers = g.groupby("carrier")["units"].sum().sort_values(ascending=False)
        cs = carriers / tot
        out[leg] = {"units": int(tot), "lanes": int(len(g)), "lanes_with_volume": int((g["units"] > 0).sum()),
                    "node_pairs": int(len(pairs)),
                    f"top{top}_pair_share": round(float(pairs.head(top).sum() / tot), 4),
                    "top_pairs": [{"from": a, "to": b, "units": int(u), "share": round(float(u / tot), 4)}
                                  for (a, b), u in pairs.head(top).items()],
                    "carrier_share": {c: round(float(s), 4) for c, s in cs.items()},
                    "carrier_hhi": round(float((cs ** 2).sum()), 4)}
    return out
