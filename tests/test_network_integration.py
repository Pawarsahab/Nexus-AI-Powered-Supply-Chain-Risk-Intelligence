"""Integration tests for the Phase 8 network (skipped until scripts/analyse_network.py has run)."""

import json
from pathlib import Path

import networkx as nx
import pytest
from sqlalchemy import text

try:
    from backend.app.database.session import get_engine

    _engine = get_engine()
    with _engine.connect() as _c:
        _ready = _c.execute(text("SELECT count(*) FROM analytics.network_node_metrics")).scalar_one() > 0
except Exception:
    _engine, _ready = None, False

pytestmark = pytest.mark.skipif(not _ready, reason="no network metrics (run scripts/analyse_network.py)")

from backend.app.analytics.kpis import network_kpis  # noqa: E402
from backend.app.graph import algorithms as A  # noqa: E402
from backend.app.graph.network import build_graph, flow_graph, load_config, load_inputs  # noqa: E402

OUT = Path(__file__).resolve().parents[1] / "reports" / "phase8"


@pytest.fixture(scope="module")
def net():
    cfg = load_config()
    inp = load_inputs(_engine, cfg)
    return build_graph(inp), inp


def q(sql):
    with _engine.connect() as c:
        return c.execute(text(sql)).all()


def test_graph_matches_the_database(net):
    G, _ = net
    types = [d["type"] for _, d in G.nodes(data=True)]
    assert types.count("supplier") == q("SELECT count(*) FROM core.suppliers")[0][0]
    assert types.count("region") == q("SELECT count(*) FROM core.order_regions")[0][0]
    flow = sum(1 for *_, d in G.edges(data=True) if d["kind"] in ("inbound", "transfer", "outbound"))
    assert flow == q("SELECT count(*) FROM core.transportation_routes WHERE is_active")[0][0]


def test_every_demanded_product_region_is_served_in_the_intact_network(net):
    G, inp = net
    assert A.disruption(G, inp)["units_lost"] == 0
    F = flow_graph(G)
    sources = [n for n, d in F.nodes(data=True) if d["type"] == "supplier"]
    reach = set().union(*(nx.descendants(F, s) for s in sources))
    assert all(f"R:{r}" in reach for r in inp["regions"]["order_region"])


def test_stored_metrics_cover_flow_nodes_and_are_consistent():
    rows = q("""SELECT node_type, share_units_lost, criticality, is_articulation_point FROM analytics.network_node_metrics""")
    types = {r[0] for r in rows}
    assert types == {"supplier", "warehouse", "dc", "region", "carrier"}
    for t, share, crit, art in rows:
        if t == "region":
            assert share is None and crit == "none"
        else:
            assert 0 <= share <= 1
            assert (crit == "none") == (share < 0.0001)
        if art:
            assert t in ("warehouse", "dc")


def test_exports_and_kpis():
    data = json.loads((OUT / "network.json").read_text(encoding="utf-8"))
    ids = {n["id"] for n in data["nodes"]}
    assert all(e["source"] in ids and e["target"] in ids for e in data["edges"])
    assert "DATA" not in (OUT / "network.html").read_text(encoding="utf-8").split("const DATA = ")[1][:20]
    k = {x.key: x for x in network_kpis(_engine)}
    assert k["critical_network_nodes"].available and k["worst_single_node_loss"].value > 0
