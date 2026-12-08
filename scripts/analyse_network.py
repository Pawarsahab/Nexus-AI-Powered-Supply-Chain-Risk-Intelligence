"""Build the supply network graph, compute centrality, single points of failure, disruption impact and
route concentration, store per-node metrics and write reports/phase8.

Usage (repository root, database loaded and migrated to 0004):
    python scripts/analyse_network.py
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.app.database.session import get_engine  # noqa: E402
from backend.app.graph import algorithms as A  # noqa: E402
from backend.app.graph import analysis, report  # noqa: E402
from backend.app.graph.network import load_config  # noqa: E402


def main() -> None:
    t0 = time.time()
    cfg = load_config()
    engine = get_engine()
    r = analysis.run(engine, cfg)
    stored = analysis.store(engine, r["nodes"], cfg)
    G, inp, nodes = r["graph"], r["inputs"], r["nodes"]
    scenarios = []
    for t in ("dc", "warehouse", "supplier", "carrier"):
        top = nodes[nodes["type"] == t].sort_values("units_lost", ascending=False).iloc[0]
        kw = {"drop_carriers": [top["node"]]} if t == "carrier" else {"drop_nodes": [top["node"]]}
        scenarios.append({"name": f"lose {top['label']} ({t})", **A.disruption(G, inp, **kw)})
    two = nodes[nodes["type"].isin(["warehouse", "dc"])].sort_values("units_lost", ascending=False)["node"].head(2).tolist()
    scenarios.append({"name": "lose the two most critical warehouses together",
                      **A.disruption(G, inp, drop_nodes=two)})
    path = report.write(ROOT / "reports" / "phase8", cfg, r, report.examples(G, cfg), scenarios, stored)
    crit = nodes["criticality"].value_counts().to_dict()
    print(f"{r['summary']['nodes']} nodes, {r['summary']['edges']} edges; articulation points "
          f"{len(r['spof']['articulation_points'])}; criticality {crit}; {stored} rows stored; "
          f"done in {time.time() - t0:.0f}s -> {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
