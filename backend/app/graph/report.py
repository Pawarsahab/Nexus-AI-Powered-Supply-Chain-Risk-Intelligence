"""Phase 8 report: reports/phase8/network_report.md, network_results.json, network.json (node-link export),
network.html (filterable network view, FR-D-2) and figures. Every number comes from the run."""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

from backend.app.graph import algorithms as A  # noqa: E402
from backend.app.graph.analysis import export_json  # noqa: E402
from ml.supplier_risk.report import _md  # noqa: E402
from pipelines.eda.charts import BLUE, GREEN, GRID, INK_2, ORANGE, YELLOW, _frame, _save  # noqa: E402

CRIT_COLOURS = {"none": "#c9c9c9", "low": "#9cc4ef", "medium": YELLOW, "high": ORANGE, "critical": "#d6336c"}
TYPE_MARKERS = {"supplier": "^", "warehouse": "s", "dc": "D", "region": "o"}


def chart_map(G, out: Path) -> str:
    fig, ax = _frame("The supply network, coloured by disruption criticality",
                     "SYNTHETIC suppliers, warehouses and lanes; REAL customer regions. Lines = lanes with volume "
                     "in the window", size=(8.4, 4.4))
    for u, v, d in G.edges(data=True):
        if d["kind"] in ("inbound", "transfer", "outbound") and d["units"] > 0:
            a, b = G.nodes[u], G.nodes[v]
            ax.plot([a["lon"], b["lon"]], [a["lat"], b["lat"]], color=GRID, linewidth=0.5 + 1.5 * min(d["units"] / 20000, 1),
                    zorder=1)
    for t, m in TYPE_MARKERS.items():
        ns = [(n, d) for n, d in G.nodes(data=True) if d["type"] == t]
        ax.scatter([d["lon"] for _, d in ns], [d["lat"] for _, d in ns], marker=m, s=46,
                   c=[CRIT_COLOURS[d.get("criticality", "none")] for _, d in ns], edgecolor="white", linewidth=1.2,
                   zorder=3, label=t)
    for n, d in G.nodes(data=True):
        if d["type"] in ("warehouse", "dc") and d.get("criticality") in ("high", "critical"):
            ax.annotate(d["label"], (d["lon"], d["lat"]), xytext=(5, 4), textcoords="offset points", fontsize=7, color=INK_2)
    handles = [plt.Line2D([], [], marker=m, linestyle="", color="#8a8a8a", label=t) for t, m in TYPE_MARKERS.items()]
    handles += [plt.Line2D([], [], marker="o", linestyle="", color=c, label=f"{k}") for k, c in CRIT_COLOURS.items()]
    ax.legend(handles=handles, loc="lower left", fontsize=7, ncol=3)
    ax.set_xlabel("longitude"); ax.set_ylabel("latitude"); ax.set_xlim(-130, 160); ax.set_ylim(-45, 70)
    return _save(fig, out, "01_network_map")


def chart_impact(nodes: pd.DataFrame, out: Path) -> str:
    t = nodes.dropna(subset=["share_units_lost"]).sort_values("share_units_lost", ascending=False).head(15)[::-1]
    col = {"supplier": BLUE, "warehouse": GREEN, "dc": GREEN, "carrier": ORANGE}
    fig, ax = _frame("What is lost if one node fails",
                     "Share of the last 12 months' customer demand (REAL units) that no remaining path can supply. "
                     "Network is SYNTHETIC", size=(7.2, 4.4))
    ax.barh(t["label"], 100 * t["share_units_lost"], color=[col[x] for x in t["type"]], height=0.65)
    for y, v in enumerate(100 * t["share_units_lost"]):
        ax.text(v, y, f" {v:.1f}%", va="center", fontsize=7.5, color=INK_2)
    ax.set_xlabel("% of window units lost"); ax.grid(axis="y", visible=False); ax.tick_params(axis="y", labelsize=7.5)
    ax.set_xlim(0, 100 * t["share_units_lost"].max() * 1.15)
    ax.legend(handles=[plt.Rectangle((0, 0), 1, 1, color=c) for c in (BLUE, GREEN, ORANGE)],
              labels=["supplier", "warehouse / DC", "carrier (all its lanes)"], loc="lower right", fontsize=7.5)
    return _save(fig, out, "02_disruption_impact")


HTML = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>NEXUS supply network</title>
<style>
 body{font:13px system-ui,sans-serif;margin:16px;color:#1f1f1f;background:#fff}
 h1{font-size:17px;margin:0 0 2px} .sub{color:#5c5c5c;margin:0 0 10px}
 .bar{display:flex;flex-wrap:wrap;gap:14px;align-items:center;margin-bottom:8px}
 .bar label{color:#5c5c5c} svg{border:1px solid #e6e6e6;border-radius:6px;background:#fbfbfb;width:100%;height:auto}
 .tip{position:fixed;pointer-events:none;background:#fff;border:1px solid #d0d0d0;border-radius:6px;padding:6px 8px;
      font-size:12px;box-shadow:0 2px 8px rgba(0,0,0,.08);display:none;max-width:320px}
 .legend span{display:inline-flex;align-items:center;gap:4px;margin-right:10px;color:#5c5c5c}
 .sw{width:10px;height:10px;border-radius:50%;display:inline-block}
 @media (prefers-color-scheme: dark){body{background:#161616;color:#eee}.sub,.bar label,.legend span{color:#aaa}
  svg{background:#1d1d1d;border-color:#333}.tip{background:#222;border-color:#444;color:#eee}}
</style></head><body>
<h1>NEXUS supply network</h1>
<p class="sub">Synthetic suppliers, warehouses, carriers and lanes; real customer regions and outbound volumes
(window __WINDOW__). Hover a node for details; click it to highlight its lanes.</p>
<div class="bar" id="types"></div>
<div class="bar" id="kinds"></div>
<div class="bar"><label>Colour by <select id="colour"><option value="criticality">disruption criticality</option>
<option value="risk_category">risk from earlier phases</option></select></label>
<label>Minimum criticality <select id="mincrit"><option>none</option><option>low</option><option>medium</option>
<option>high</option><option>critical</option></select></label>
<label><input type="checkbox" id="vol" checked> only lanes with volume</label></div>
<div class="legend" id="legend"></div>
<svg id="map" viewBox="0 0 1000 480"></svg><div class="tip" id="tip"></div>
<script>
const DATA = __DATA__;
const COL = {none:"#c9c9c9",low:"#9cc4ef",medium:"#f2a600",high:"#f47230",critical:"#d6336c"};
const ORDER = ["none","low","medium","high","critical"];
const TYPES = ["supplier","warehouse","dc","region","carrier"], KINDS = ["inbound","transfer","outbound"];
const on = {}; TYPES.forEach(t=>on[t]= t!=="carrier"); KINDS.forEach(k=>on[k]=k!=="inbound");
let sel = null;
const X = lon => (lon+130)/290*1000, Y = lat => (70-lat)/115*480;
function boxes(id, list){const el=document.getElementById(id); list.forEach(v=>{const l=document.createElement("label");
 l.innerHTML=`<input type="checkbox" ${on[v]?"checked":""}> ${v}`; l.querySelector("input").onchange=e=>{on[v]=e.target.checked;draw()};
 el.appendChild(l)})}
boxes("types",TYPES); boxes("kinds",KINDS);
["colour","mincrit","vol"].forEach(id=>document.getElementById(id).onchange=draw);
const byId = Object.fromEntries(DATA.nodes.map(n=>[n.id,n]));
// carriers have no location: place them on a row at the bottom
DATA.nodes.filter(n=>n.type==="carrier").forEach((n,i)=>{n.lon=-120+i*40;n.lat=-40});
function shape(n,c){const x=X(n.lon),y=Y(n.lat),s=6;
 if(n.type==="supplier")return `<polygon points="${x},${y-s} ${x-s},${y+s} ${x+s},${y+s}" fill="${c}"`;
 if(n.type==="warehouse")return `<rect x="${x-s}" y="${y-s}" width="${2*s}" height="${2*s}" fill="${c}"`;
 if(n.type==="dc")return `<polygon points="${x},${y-s-1} ${x+s+1},${y} ${x},${y+s+1} ${x-s-1},${y}" fill="${c}"`;
 if(n.type==="carrier")return `<rect x="${x-9}" y="${y-5}" width="18" height="10" rx="3" fill="${c}"`;
 return `<circle cx="${x}" cy="${y}" r="${s}" fill="${c}"`}
function draw(){
 const colour=document.getElementById("colour").value, min=ORDER.indexOf(document.getElementById("mincrit").value),
       vol=document.getElementById("vol").checked;
 const show=n=>on[n.type] && ORDER.indexOf(n.criticality||"none")>=min;
 let s="";
 DATA.edges.forEach(e=>{const a=byId[e.source],b=byId[e.target]; if(!on[e.kind]||!show(a)||!show(b)||(vol&&!e.units))return;
  const hi=sel&&(e.source===sel||e.target===sel); if(sel&&!hi)return;
  s+=`<line x1="${X(a.lon)}" y1="${Y(a.lat)}" x2="${X(b.lon)}" y2="${Y(b.lat)}" stroke="${hi?"#257de0":"#b0b0b0"}"
   stroke-opacity="${hi?0.9:0.45}" stroke-width="${0.6+2*Math.min(e.units/20000,1)}"/>`});
 DATA.nodes.forEach(n=>{if(!show(n))return; const c=COL[n[colour]]||"#e0e0e0";
  s+=shape(n,c)+` stroke="#fff" stroke-width="2" data-id="${n.id}" style="cursor:pointer"/>`});
 const svg=document.getElementById("map"); svg.innerHTML=s;
 svg.querySelectorAll("[data-id]").forEach(el=>{const n=byId[el.dataset.id];
  el.onmousemove=ev=>{const t=document.getElementById("tip");t.style.display="block";t.style.left=ev.clientX+12+"px";t.style.top=ev.clientY+12+"px";
   t.innerHTML=`<b>${n.label}</b> (${n.type})<br>${n.name||""}${n.country?" · "+n.country:""}<br>criticality: ${n.criticality||"none"}`+
   (n.share_units_lost!=null?` (${(100*n.share_units_lost).toFixed(1)}% of units lost if removed)`:"")+
   (n.articulation?"<br>articulation point":"")+(n.risk_label?`<br>${n.risk_label}`:"")};
  el.onmouseleave=()=>document.getElementById("tip").style.display="none";
  el.onclick=()=>{sel=sel===n.id?null:n.id;draw()}});
 document.getElementById("legend").innerHTML=ORDER.map(k=>`<span><i class="sw" style="background:${COL[k]}"></i>${k}</span>`).join("")+
  "<span>▲ supplier ■ warehouse ◆ DC ● region ▭ carrier</span>";
}
draw();
</script></body></html>"""


def write(out: Path, cfg: dict, r: dict, examples: dict, scenarios: list[dict], stored: int) -> Path:
    G, nodes, spof, conc = r["graph"], r["nodes"], r["spof"], r["concentration"]
    fig_dir = out / "figures"
    figs = [chart_map(G, fig_dir), chart_impact(nodes, fig_dir)]
    out.mkdir(parents=True, exist_ok=True)
    export = export_json(G)
    (out / "network.json").write_text(json.dumps(export, default=str), encoding="utf-8")
    w = cfg["volume_window"]
    (out / "network.html").write_text(HTML.replace("__DATA__", json.dumps(export, default=str))
                                      .replace("__WINDOW__", f"{w['start']} to {w['end']}"), encoding="utf-8")

    imp = nodes.dropna(subset=["share_units_lost"]).sort_values("share_units_lost", ascending=False).copy()
    imp["share_%"] = (100 * imp["share_units_lost"]).round(2)
    imp_tab = imp[imp["units_lost"] > 0][["label", "type", "criticality", "units_lost", "share_%", "regions_cut",
                                          "customers_cut", "products_affected", "value_lost"]]
    cent = nodes[nodes["type"].isin(["supplier", "warehouse", "dc"])].sort_values("betweenness", ascending=False).head(10)
    cent_tab = cent[["label", "type", "in_degree", "out_degree", "betweenness", "pagerank", "is_articulation_point"]]
    pr_tab = nodes.sort_values("pagerank", ascending=False).head(8)[["label", "type", "pagerank"]]
    crit = nodes["criticality"].value_counts().reindex(["critical", "high", "medium", "low", "none"]).fillna(0).astype(int)
    labels = dict(zip(nodes["node"], nodes["label"]))

    def lab(n):
        return labels.get(n, n.replace("R:", ""))

    def path_line(p):
        if not p:
            return "no path"
        legs = " -> ".join(f"{lab(x['from'])} ({x['kind']}, {x['mode']}, {labels.get(x['carrier'], x['carrier'])})"
                           for x in p["legs"])
        return f"{legs} -> {lab(p['nodes'][-1])}: cost {p['cost_per_unit']:.2f}/unit, {p['transit_days']} days"

    conc_rows = []
    for leg, c in conc.items():
        if c.get("units"):
            top_c = max(c["carrier_share"], key=c["carrier_share"].get)
            conc_rows.append({"leg": leg, "units": c["units"], "lanes_with_volume": f"{c['lanes_with_volume']} of {c['lanes']}",
                              "top10_pair_share_%": round(100 * c["top10_pair_share"], 1),
                              "top_carrier": f"{labels.get(top_c, top_c)} {100 * c['carrier_share'][top_c]:.1f}%",
                              "carrier_hhi": c["carrier_hhi"]})
        else:
            conc_rows.append({"leg": leg, "units": 0, "lanes_with_volume": f"0 of {c.get('lanes', '?')}",
                              "top10_pair_share_%": None, "top_carrier": "-", "carrier_hhi": None})
    top_out = pd.DataFrame(conc["outbound"]["top_pairs"]).assign(
        **{"from": lambda d: d["from"].map(lab), "to": lambda d: d["to"].map(lab),
           "share_%": lambda d: (100 * d["share"]).round(1)}).drop(columns=["share"])
    sc_rows = [{"scenario": s["name"], "regions_cut": ", ".join(s["regions_cut"]) or "none",
                "customers_cut": s["customers_cut"], "products_affected": s["products_affected"],
                "units_lost": s["units_lost"], "share_%": round(100 * s["share_units_lost"], 2),
                "value_lost": s["value_lost"]} for s in scenarios]
    lanes = r["lane_impact"]
    kinds = {G[a][b][k]["kind"] for br in spof["bridges"] for a, b in [(br["a"], br["b"])] if G.has_edge(a, b)
             for k in G[a][b]} | {G[b][a][k]["kind"] for br in spof["bridges"] for a, b in [(br["a"], br["b"])]
                                    if G.has_edge(b, a) for k in G[b][a]}
    n_single = len(spof["single_lane_bridges"])
    bridge_note = (f" ({', '.join(sorted(kinds))} links). " +
                   ("Every one has parallel lanes (other carriers or modes), so no single lane is a point of failure; "
                    "losing the node pair is." if n_single == 0 else f"{n_single} of them rest on a single lane."))
    cent_tab = cent_tab.astype({"in_degree": int, "out_degree": int})

    md = f"""# NEXUS Phase 8: graph analytics and logistics network

Generated by `python scripts/analyse_network.py` (method `{cfg['method_version']}`). **The network is synthetic** (suppliers, warehouses, carriers, lanes; Phase 3). Customer regions and outbound volumes are **real** (DataCo orders); inbound volumes are synthetic purchase orders. Window for volumes: {w['start']} to {w['end']} (exclusive). Every number below is computed at run time.

## 1. The graph (FR-D-1)

{r['summary']['nodes']} nodes and {r['summary']['edges']} edges in one directed multigraph.

| node type | count |
| --- | --- |
""" + "\n".join(f"| {k} | {v} |" for k, v in r["summary"]["node_types"].items()) + """

| edge kind | count | meaning |
| --- | --- | --- |
""" + "\n".join(f"| {k} | {v} | {m} |" for k, v, m in [
        (k, r["summary"]["edge_kinds"].get(k, 0), m) for k, m in [
            ("inbound", "supplier to warehouse lane (one carrier and mode)"),
            ("transfer", "warehouse to warehouse lane"),
            ("outbound", "warehouse to customer region lane"),
            ("supplies", "supplier offers the product (primary or alternative)"),
            ("operates_from", "carrier runs at least one lane from the node")]]) + f"""

![map](figures/{figs[0]})

A filterable view of the network (node types, lane kinds, colour by criticality or by risk from Phases 6 and 7, click to highlight a node's lanes) is `reports/phase8/network.html` (FR-D-2); `network.json` is the same graph as a node-link export for the UI in Phase 14.

## 2. Single points of failure (FR-D-4)

- **Articulation points:** {len(spof['articulation_points'])} ({', '.join(lab(n) for n in spof['articulation_points'])}). Every customer region is served by exactly one warehouse, so each warehouse is the only way into its regions.
- **Bridges:** {len(spof['bridges'])} node pairs whose loss splits the network{bridge_note}
- **Single lanes:** removing any one lane on its own loses {'no demand' if lanes.empty else f'demand on {len(lanes)} lanes'}: every inbound lane has an alternative supplier or a transfer route.

Centrality (flow network, one edge per node pair; betweenness on the combined cost-time weight, PageRank on volume):

{_md(cent_tab, fmt="{:,.4f}")}

Highest PageRank (where volume collects):

{_md(pr_tab, fmt="{:,.4f}")}

## 3. Disruption impact of every node (FR-D-6)

Each supplier, warehouse and carrier is removed in turn (a carrier = all its lanes). A product's demand in a region is lost if no remaining supplier of that product can reach the region. Capacity is not checked here; Phase 9 adds it.

Criticality bands (share of window units lost): low from {cfg['criticality_bands']['low']:.2%}, medium from {cfg['criticality_bands']['medium']:.0%}, high from {cfg['criticality_bands']['high']:.0%}, critical from {cfg['criticality_bands']['critical']:.0%}. Counts: """ + ", ".join(f"{k} {v}" for k, v in crit.items()) + f""".

![impact](figures/{figs[1]})

{_md(imp_tab, fmt="{:,.2f}")}

Scenarios:

{_md(pd.DataFrame(sc_rows), fmt="{:,.2f}")}

## 4. Paths (FR-D-3, FR-D-5)

{examples['title']}

- Cheapest: {path_line(examples['cost'])}
- Fastest: {path_line(examples['days'])}
- Combined (alpha {cfg['paths']['combined_alpha']}): {path_line(examples['combined'])}

{cfg['paths']['k_alternatives']} alternatives avoiding {lab(examples['avoid'])}:

""" + "\n".join(f"{i}. {path_line(p)}" for i, p in enumerate(examples["alternatives"], 1)) + f"""

Avoiding the serving warehouse {lab(examples['avoid_wh'])} instead: {len(examples['alt_no_wh'])} paths (the region has no other warehouse).

## 5. Route concentration (FR-D-7)

{_md(pd.DataFrame(conc_rows), fmt="{:,.4f}")}

Top outbound warehouse-to-region pairs:

{_md(top_out)}

## 6. Stored

{stored} rows in `analytics.network_node_metrics` (as of {w['end']}).
"""
    path = out / "network_report.md"
    path.write_text(md, encoding="utf-8")
    res = {"method_version": cfg["method_version"], "summary": r["summary"],
           "articulation_points": spof["articulation_points"], "bridges": spof["bridges"],
           "single_lane_bridges": spof["single_lane_bridges"], "lane_impact": lanes.to_dict("records"),
           "impact": imp_tab.to_dict("records"), "criticality_counts": crit.to_dict(), "concentration": conc,
           "scenarios": sc_rows, "paths": {k: v for k, v in examples.items() if k != "title"}, "stored": stored}
    (out / "network_results.json").write_text(json.dumps(res, indent=1, default=str), encoding="utf-8")
    return path


def examples(G, cfg) -> dict:
    """Path examples for the largest product into its largest region."""
    a = cfg["paths"]["combined_alpha"]
    src, dst = "P:365", "R:Western Europe"
    base = A.shortest_path(G, src, dst, "combined", a)
    avoid = base["nodes"][0]
    wh = base["nodes"][-2]
    return {"title": f"Product 365 (the largest seller) into {dst[2:]}, from any of its suppliers:",
            "cost": A.shortest_path(G, src, dst, "cost", a), "days": A.shortest_path(G, src, dst, "days", a),
            "combined": base, "avoid": avoid,
            "alternatives": A.alternative_paths(G, src, dst, cfg["paths"]["k_alternatives"], "combined", a, avoid_nodes=[avoid]),
            "avoid_wh": wh, "alt_no_wh": A.alternative_paths(G, src, dst, 3, "combined", a, avoid_nodes=[wh])}
