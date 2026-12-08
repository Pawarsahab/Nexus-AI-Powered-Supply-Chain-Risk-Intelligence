"""Unit tests for the supply network graph and its algorithms on a small hand-built network (no database).

    S1 --(C1 road, cost 1, 2 days)--> W1 --(C3)--> R:A
    S1 --(C2 ocean, cost 0.5, 20 days)--> W2 --(C3)--> R:B
    S2 --(C1 road)--> W2        W1 <-> W2 transfers (C2)
    product 10: S1 only (sole source); product 20: S1 and S2
"""

import pandas as pd
import pytest

from backend.app.graph import algorithms as A
from backend.app.graph.network import build_graph, collapse, flow_graph

BANDS = {"low": 0.0001, "medium": 0.01, "high": 0.05, "critical": 0.10}


def _inputs():
    sup = pd.DataFrame({"supplier_id": [1, 2], "code": ["S1", "S2"], "name": ["s1", "s2"], "country": ["X", "Y"],
                        "lat": [0.0, 1.0], "lon": [0.0, 1.0], "tier": [1, 1]})
    wh = pd.DataFrame({"warehouse_id": [1, 2], "code": ["W1", "W2"], "name": ["w1", "w2"], "warehouse_type": ["dc", "warehouse"],
                       "market": ["M", "M"], "city": ["a", "b"], "country": ["X", "Y"], "lat": [5.0, 6.0], "lon": [5.0, 6.0],
                       "capacity_units": [100, 100]})
    reg = pd.DataFrame({"order_region": ["A", "B"], "market": ["M", "M"], "lat": [9.0, 9.5], "lon": [9.0, 9.5]})
    car = pd.DataFrame({"carrier_id": [1, 2, 3], "code": ["C1", "C2", "C3"], "name": ["c1", "c2", "c3"]})
    prod = pd.DataFrame({"product_id": [10, 20], "name": ["p10", "p20"], "department": ["D", "D"]})
    sp = pd.DataFrame({"supplier_id": [1, 1, 2], "product_id": [10, 20, 20], "is_primary": [True, True, False],
                       "unit_cost": [1.0, 1.0, 1.2], "lead_time_days": [10, 10, 12], "capacity_per_month": [50, 50, 50]})
    cols = ["route_id", "leg", "origin_supplier_id", "origin_warehouse_id", "dest_warehouse_id", "dest_region", "carrier_id",
            "mode", "distance_km", "cost_per_unit", "transit_days", "weekly_capacity_units", "is_active"]
    routes = pd.DataFrame([
        (1, "inbound", 1, None, 1, None, 1, "road", 100.0, 1.0, 2, 100, True),
        (2, "inbound", 1, None, 2, None, 2, "ocean", 900.0, 0.5, 20, 100, True),
        (3, "inbound", 2, None, 2, None, 1, "road", 100.0, 1.0, 3, 100, True),
        (4, "transfer", None, 1, 2, None, 2, "road", 50.0, 0.3, 1, 100, True),
        (5, "transfer", None, 2, 1, None, 2, "road", 50.0, 0.3, 1, 100, True),
        (6, "outbound", None, 1, None, "A", 3, "Standard Class", 10.0, 2.0, 4, 100, True),
        (7, "outbound", None, 2, None, "B", 3, "Standard Class", 10.0, 2.0, 4, 100, True),
    ], columns=cols)
    demand = pd.DataFrame({"product_id": [10, 20, 20], "order_region": ["A", "A", "B"], "units": [30, 50, 20],
                           "value": [300.0, 500.0, 200.0], "customers": [3, 5, 2]})
    return {"suppliers": sup, "warehouses": wh, "regions": reg, "carriers": car, "products": prod,
            "supplier_products": sp, "routes": routes, "demand": demand,
            "customers_by_region": pd.DataFrame({"order_region": ["A", "B"], "customers": [8, 2]}),
            "outbound_volume": pd.DataFrame({"route_id": [6, 7], "units": [80, 20]}),
            "inbound_volume": pd.DataFrame({"supplier_id": [1, 1, 2], "warehouse_id": [1, 2, 2], "units": [60, 30, 10]})}


@pytest.fixture
def G():
    return build_graph(_inputs())


def test_graph_has_typed_nodes_and_edges(G):
    types = {d["type"] for _, d in G.nodes(data=True)}
    assert types == {"supplier", "dc", "warehouse", "region", "carrier", "product"}
    kinds = {d["kind"] for *_, d in G.edges(data=True)}
    assert kinds == {"inbound", "transfer", "outbound", "supplies", "operates_from"}
    F = flow_graph(G)
    assert all(d["type"] in ("supplier", "warehouse", "dc", "region") for _, d in F.nodes(data=True))
    assert F.number_of_edges() == 7 and G["W:1"]["R:A"][6]["units"] == 80


def test_shortest_path_by_cost_and_by_time(G):
    cheap = A.shortest_path(G, "S:1", "R:B", "cost")
    fast = A.shortest_path(G, "S:1", "R:B", "days")
    assert cheap["nodes"] == ["S:1", "W:2", "R:B"] and cheap["cost_per_unit"] == pytest.approx(2.5)
    assert fast["nodes"] == ["S:1", "W:1", "W:2", "R:B"] and fast["transit_days"] == 7
    assert A.shortest_path(G, "S:2", "R:A", "cost")["nodes"] == ["S:2", "W:2", "W:1", "R:A"]


def test_product_source_and_alternatives_avoid_nodes(G):
    p = A.shortest_path(G, "P:10", "R:A", "cost")
    assert p["nodes"][0] == "S:1"
    alts = A.alternative_paths(G, "P:20", "R:A", k=5, by="cost", avoid_nodes=["S:1"])
    assert alts and all("S:1" not in a["nodes"] for a in alts)
    assert A.alternative_paths(G, "P:20", "R:A", k=3, avoid_nodes=["W:1"]) == []       # A has one warehouse
    assert [a["weight"] for a in alts] == sorted(a["weight"] for a in alts)


def test_disruption_sole_source_supplier_and_warehouse(G):
    inp = _inputs()
    base = A.disruption(G, inp)
    assert base["units_lost"] == 0 and base["regions_cut"] == []
    s1 = A.disruption(G, inp, drop_nodes=["S:1"])          # product 10 is sole-sourced from S1
    assert s1["units_lost"] == 30 and s1["products_affected"] == 1 and s1["regions_cut"] == []
    w1 = A.disruption(G, inp, drop_nodes=["W:1"])          # region A has only W1
    assert w1["regions_cut"] == ["A"] and w1["units_lost"] == 80 and w1["customers_cut"] == 8
    c3 = A.disruption(G, inp, drop_carriers=["C:3"])       # all outbound lanes
    assert c3["share_units_lost"] == 1.0


def test_single_points_of_failure_and_impact(G):
    s = A.single_points_of_failure(G)
    assert set(s["articulation_points"]) == {"W:1", "W:2"}
    assert {(b["a"], b["b"]) for b in s["bridges"]} | {(b["b"], b["a"]) for b in s["bridges"]} >= {("W:1", "R:A")}
    nodes, lanes = A.impact_all(G, _inputs(), BANDS)
    assert nodes.set_index("node").loc["W:1", "criticality"] == "critical"
    assert set(lanes["route_id"]) == {6, 7}                  # each region has a single outbound lane here


def test_concentration_and_centrality(G):
    c = A.concentration(G)
    assert sum(c["outbound"]["carrier_share"].values()) == pytest.approx(1)
    assert c["outbound"]["top10_pair_share"] == pytest.approx(1) and c["transfer"]["units"] == 0
    cent = A.centrality(G).set_index("node")
    assert cent["pagerank"].sum() == pytest.approx(1)
    assert cent.loc["W:2", "in_degree"] == 3                # S1, S2 and W1


def test_collapse_keeps_cheapest_lane(G):
    F = flow_graph(G)
    F.add_edge("S:1", "W:1", key=99, kind="inbound", carrier="C:2", mode="ocean", cost=0.1, days=30, units=5,
               capacity=1, distance_km=1.0, route_id=99, data_origin="synthetic")
    D = collapse(F, weight="cost")
    assert D["S:1"]["W:1"]["best_route"] == 99 and D["S:1"]["W:1"]["units"] == 65 and D["S:1"]["W:1"]["lanes"] == 2
