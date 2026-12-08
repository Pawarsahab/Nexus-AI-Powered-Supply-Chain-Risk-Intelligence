"""Phase 8 run: build the network, compute centrality, single points of failure, disruption impact,
concentration and the risk overlay, then store per-node metrics."""

from __future__ import annotations

import json

import networkx as nx
import pandas as pd
from sqlalchemy import Engine, text

from backend.app.graph import algorithms as A
from backend.app.graph.network import build_graph, load_inputs, summary


def risk_overlay(engine: Engine, cfg: dict) -> pd.DataFrame:
    """Risk per node from earlier phases, for colouring (FR-D-2):
    supplier  = latest Phase 6 risk score (0-100) and category
    warehouse = share of served product pairs with stockout probability > 20% (Phase 7)
    region    = real late-delivery rate of shipments in the window
    carrier   = late rate of the shipments it carried in the window (real outcome, synthetic carrier link)
    Region and carrier categories are terciles within their type (relative, not absolute)."""
    w = cfg["volume_window"]
    with engine.connect() as conn:
        sup = pd.read_sql(text("""SELECT DISTINCT ON (supplier_id) 'S:' || supplier_id AS node, risk_score::float AS risk_score,
                                         risk_category, components->'score_label'->>'risk' AS label
                                  FROM analytics.supplier_risk_scores ORDER BY supplier_id, as_of_date DESC"""), conn)
        wh = pd.read_sql(text("""SELECT 'W:' || warehouse_id AS node,
                                        count(*) FILTER (WHERE stockout_probability > 0.2) AS at_risk,
                                        count(*) FILTER (WHERE action <> 'not_served') AS served
                                 FROM analytics.inventory_policy
                                 WHERE as_of_date = (SELECT max(as_of_date) FROM analytics.inventory_policy)
                                 GROUP BY warehouse_id"""), conn)
        late = pd.read_sql(text("""SELECT order_region, carrier_id, avg(is_late::int)::float AS late, count(*) AS n
                                   FROM analytics.v_shipments
                                   WHERE NOT is_cancelled AND order_ts >= :a AND order_ts < :b
                                   GROUP BY GROUPING SETS ((order_region), (carrier_id))"""), conn,
                           params={"a": w["start"], "b": w["end"]})
    rows = [{"node": r.node, "risk_score": r.risk_score, "risk_category": r.risk_category,
             "risk_label": f"supplier risk {r.risk_score:.0f} ({r.label})"} for r in sup.itertuples(index=False)]
    for r in wh.itertuples(index=False):
        if not r.served:
            continue
        share = r.at_risk / r.served
        rows.append({"node": r.node, "risk_score": round(100 * share, 2),
                     "risk_category": "high" if share > 0.25 else "medium" if share > 0 else "low",
                     "risk_label": f"{r.at_risk} of {r.served} served product pairs above 20% stockout risk"})
    for key, prefix in (("order_region", "R:"), ("carrier_id", "C:")):
        g = late[late[key].notna()].copy()
        if g.empty:
            continue
        g["cat"] = pd.qcut(g["late"].rank(method="first"), 3, labels=["low", "medium", "high"]).astype(str)
        for r in g.itertuples(index=False):
            k = getattr(r, key)
            rows.append({"node": f"{prefix}{int(k) if key == 'carrier_id' else k}", "risk_score": round(100 * r.late, 2),
                         "risk_category": r.cat, "risk_label": f"late rate {r.late:.1%} of {r.n} shipments (relative tercile)"})
    return pd.DataFrame(rows)


def run(engine: Engine, cfg: dict) -> dict:
    inp = load_inputs(engine, cfg)
    G = build_graph(inp)
    alpha = cfg["paths"]["combined_alpha"]
    cent = A.centrality(G, alpha)
    spof = A.single_points_of_failure(G)
    impact, lanes = A.impact_all(G, inp, cfg["criticality_bands"])
    conc = A.concentration(G)
    risk = risk_overlay(engine, cfg)
    nodes = (pd.DataFrame([{"node": n, "type": d["type"], "label": d["label"]} for n, d in G.nodes(data=True)
                           if d["type"] in ("supplier", "warehouse", "dc", "region", "carrier")])
             .merge(cent.drop(columns=["type", "label"]), on="node", how="left")
             .merge(impact.drop(columns=["type", "label"]), on="node", how="left")
             .merge(risk, on="node", how="left"))
    no_policy = nodes["type"].isin(["warehouse", "dc"]) & nodes["risk_label"].isna()
    nodes.loc[no_policy, "risk_label"] = "no current stock policy: no demand for its products since the October 2017 break"
    nodes["is_articulation_point"] = nodes["node"].isin(spof["articulation_points"])
    nodes["criticality"] = nodes["criticality"].fillna("none")
    for n, d in G.nodes(data=True):                     # node attributes for the export / visualisation
        r = nodes[nodes["node"] == n]
        if len(r):
            r = r.iloc[0]
            d.update(criticality=r["criticality"], share_units_lost=None if pd.isna(r["share_units_lost"]) else float(r["share_units_lost"]),
                     risk_score=None if pd.isna(r["risk_score"]) else float(r["risk_score"]),
                     risk_category=None if pd.isna(r["risk_category"]) else r["risk_category"],
                     risk_label=None if pd.isna(r["risk_label"]) else r["risk_label"],
                     articulation=bool(r["is_articulation_point"]))
    return {"inputs": inp, "graph": G, "summary": summary(G), "nodes": nodes, "spof": spof, "lane_impact": lanes,
            "concentration": conc}


def store(engine: Engine, nodes: pd.DataFrame, cfg: dict) -> int:
    as_of = pd.Timestamp(cfg["volume_window"]["end"]).date()

    def num(v):
        return None if pd.isna(v) else float(v)

    def integer(v):
        return None if pd.isna(v) else int(v)

    rows = [{"a": as_of, "k": r.node, "t": r.type, "l": r.label, "i": integer(r.in_degree), "o": integer(r.out_degree),
             "b": num(r.betweenness), "p": num(r.pagerank), "ap": bool(r.is_articulation_point),
             "ul": integer(r.units_lost), "su": num(r.share_units_lost), "vl": num(r.value_lost),
             "rc": integer(r.regions_cut), "cc": integer(r.customers_cut), "pa": integer(r.products_affected),
             "c": r.criticality, "rs": num(r.risk_score), "rl": None if pd.isna(r.risk_label) else r.risk_label,
             "comp": json.dumps({"risk_category": None if pd.isna(r.risk_category) else r.risk_category,
                                 "data_origin": "synthetic network; real outbound volumes, synthetic inbound volumes",
                                 "volume_window": cfg["volume_window"]}),
             "v": cfg["method_version"]} for r in nodes.itertuples(index=False)]
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM analytics.network_node_metrics WHERE as_of_date = :a AND method_version = :v"),
                     {"a": as_of, "v": cfg["method_version"]})
        conn.execute(text("""INSERT INTO analytics.network_node_metrics (as_of_date, node_key, node_type, label, in_degree,
                out_degree, betweenness, pagerank, is_articulation_point, units_lost, share_units_lost, value_lost,
                regions_cut, customers_cut, products_affected, criticality, risk_score, risk_label, components,
                method_version)
                VALUES (:a, :k, :t, :l, :i, :o, :b, :p, :ap, :ul, :su, :vl, :rc, :cc, :pa, :c, :rs, :rl, CAST(:comp AS jsonb), :v)"""),
                     rows)
    return len(rows)


def export_json(G: nx.MultiDiGraph) -> dict:
    """Node-link export for the UI (Phase 14) and the HTML view: flow nodes and lanes, plus product supply links."""
    keep = {"supplier", "warehouse", "dc", "region", "carrier"}
    nodes = [{"id": n, **{k: v for k, v in d.items() if k in ("type", "label", "name", "lat", "lon", "market", "country",
                                                               "criticality", "share_units_lost", "risk_score",
                                                               "risk_category", "risk_label", "articulation")}}
             for n, d in G.nodes(data=True) if d["type"] in keep]
    edges = [{"source": u, "target": v, "route_id": k, **{x: d[x] for x in ("kind", "carrier", "mode", "cost", "days",
                                                                             "capacity", "units")}}
             for u, v, k, d in G.edges(keys=True, data=True) if d["kind"] in ("inbound", "transfer", "outbound")]
    return {"nodes": nodes, "edges": edges}
