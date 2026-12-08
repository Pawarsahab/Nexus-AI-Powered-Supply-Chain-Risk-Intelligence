# ADR 0006: Supply network graph and disruption model (Phase 8)

Status: accepted, 2026-12-08.

## Context

Module D needs:

- a graph of suppliers, warehouses, distribution centres, products, routes, carriers and customer regions (FR-D-1)
- paths by cost, time or both (FR-D-3)
- centrality and single points of failure (FR-D-4)
- alternative paths (FR-D-5)
- disruption propagation (FR-D-6)
- route concentration (FR-D-7)
- a view with node types, risk colouring and filters (FR-D-2)

The network is synthetic (Phase 3). Customer regions and outbound volumes are real.

## Decision

1. **One NetworkX `MultiDiGraph`, with typed nodes and edges.**
   - Physical flow runs on `inbound`, `transfer` and `outbound` lanes. There is one edge per route, keyed by `route_id`, so parallel carriers and modes stay separate.
   - Products hang off suppliers on `supplies` edges.
   - Carriers link to the nodes they operate from on `operates_from` edges.
   - The algorithms work on the flow subgraph. Where they need one edge per node pair, they collapse it and keep the best lane under the chosen weight.
2. **Weights.**
   - `cost` is cost per unit, and `days` is transit days.
   - `combined` = α × cost / median cost + (1 − α) × days / median days, with α in config.
   - A product can be a path source, meaning "from any of its suppliers".
3. **Disruption is measured as demand that can no longer be supplied.** Demand for a product in a region counts as served when some remaining supplier of that product reaches the region through remaining lanes. Removing a carrier removes all its lanes. The impact is measured in real order units and value over the last 12 months. Capacity is deliberately not checked, because rerouting under capacity belongs to the Phase 9 optimiser.
4. **Criticality bands** come from the share of units lost, with thresholds in config. Articulation points and bridges are computed on the undirected collapsed graph. A bridge is a single-lane failure only if one lane carries it.
5. **Risk colouring reuses earlier phases.** Suppliers use the Phase 6 risk score, and warehouses use the share of product pairs above 20% stockout risk from Phase 7. Regions and carriers use the real late rate, split into relative terciles. Nothing new is invented for the colouring.
6. **Visualisation.** The visualisation is a self-contained `network.html` with filters, colour-by and highlighting, plus a `network.json` node-link export for the Phase 14 frontend. Per-node metrics are stored in `analytics.network_node_metrics` (migration 0004).

## Consequences

- The synthetic design maps each customer region to exactly one warehouse, so all 15 warehouses are articulation points. Phase 12 scenarios and Phase 9 optimisation should test backup outbound lanes.
- One carrier, CR-OCEAN, carries most of the inbound volume. Removing it cuts about two thirds of demand. That is a property of the synthetic route design, and the report states it as such.
- Running the ETL again clears the metrics. Run `python scripts/analyse_network.py` afterwards.
