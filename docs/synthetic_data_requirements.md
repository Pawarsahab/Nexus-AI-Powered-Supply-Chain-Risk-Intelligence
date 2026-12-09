# Synthetic data requirements (Phase 2 specification, built in Phase 3)

DataCo has no supply-side entities (limitation L7). This document specifies the synthetic data NEXUS needs, how it is tied to the real data, and the rules that keep it honest.

**Phase 3 status:** implemented in `pipelines/etl/synthetic.py` with parameters in `configs/synthetic.yaml`. Generated sizes with seed 42: 37 suppliers, 286 supplier-product links, 15 warehouses, 7 carriers, 702 routes, 257,298 shipment events, 101,152 weekly inventory rows, 3,509 purchase orders. Two sizes differ from the ranges below: 37 suppliers (within range) and 15 warehouses instead of 10 to 12, so that each of the 23 regions is served from its own market (ADR 0002). S9 (scenario templates) and S10 (documents) are built in Phases 12 and 10.

## 1. Rules for all synthetic data

1. **Labelled.** Every row has `data_origin = 'synthetic'`, `source_dataset = 'nexus_synthetic'` and `generator_version`. The UI shows a "synthetic" badge (FR-P-4).
2. **Separate.** Generated files live in `data/synthetic/`, never in `data/raw/`. Real rows are never edited to fit synthetic data.
3. **Reproducible.** One generator script per table group, a single seed in `configs/synthetic.yaml`, and pinned parameters. Same seed and version give byte-identical output; a test checks this.
4. **Anchored to real data where possible.** Volumes come from real DataCo demand; synthetic values only fill what the source lacks.
5. **Parameters are assumptions, not findings.** Every number in section 3 marked *(assumption)* is a design choice to make the demo realistic. It is listed in `configs/synthetic.yaml` and in reports as an assumption, never as an observed fact.
6. **Never presented as history.** Analyses that rest mainly on synthetic data (supplier risk, inventory, optimization, scenarios) say so in the UI and reports.

## 2. Real anchors the generators use

Measured in `reports/phase2/data_quality_report.md`:

| Anchor | Value | Used for |
| --- | --- | --- |
| Departments | 11 | supplier assignment |
| Categories | 51 (ids) | supplier-product mapping |
| Products | 118 | supplier-product, inventory |
| Products per department | Outdoors 53, Fitness 15, Footwear 15, Fan Shop 9, Golf 8, Apparel 8, Discs Shop 4, Technology 3, Book Shop 1, Health and Beauty 1, Pet Shop 1 | number of suppliers per department |
| Markets / order regions | 5 / 23 | warehouse and DC placement, routes |
| Shipping modes and promised days | Same Day 0, First 1, Second 2, Standard 4 | carriers and route transit times |
| Units by product and day, 2015-01 to 2018-01 | from `order_items` | inventory sizing, purchase orders, capacity |
| Product list price | one per product | purchase cost (price x margin factor) |

## 3. Synthetic tables

### S1. `core.suppliers`

- **Grain.** One row per supplier.
- **Size.** 3 to 6 suppliers per department with at least 5 products, 1 to 2 for smaller departments; about 35 to 45 in total *(assumption)*.
- **Attributes.** name (generated, clearly fictional, e.g. "Supplier S-104"), country, region, tier (1 or 2), status, base reliability profile (hidden ground-truth parameters used only by the generator and for Module C backtests).
- **Placement.** Countries drawn from a fixed list of plausible sourcing countries per department *(assumption)*.
- **Validation.** Every department has at least one supplier; every supplier supplies at least one product.

### S2. `core.supplier_products`

- **Grain.** (supplier, product).
- **Logic.** Each product gets 1 primary supplier and 0 to 3 alternatives from the same department. About 15 to 25% of products are single-sourced *(assumption)*, so that dependency analysis (FR-C-1, FR-D-4) has something to find.
- **Attributes.** unit_cost = list price x cost factor in [0.45, 0.75] *(assumption)*; lead_time_days, MOQ, monthly capacity, is_primary, contract_id.
- **Capacity.** Primary supplier capacity sized at 1.1 to 1.5 x the product's peak real monthly demand *(assumption)*; alternatives smaller. This guarantees a feasible baseline while leaving room for capacity-constrained scenarios.
- **Validation.** Sum of capacity over a product's suppliers is at least its peak monthly real demand; MOQ is at most capacity.

### S3. `core.warehouses`

- **Grain.** One row per warehouse or distribution centre.
- **Logic.** One central DC per market plus 1 to 2 regional warehouses in the largest regions, about 10 to 12 in total *(assumption)*. Coordinates from real city coordinates (derived, public lookup).
- **Attributes.** type (DC or warehouse), market, region, capacity_units, fixed and holding cost per unit.
- **Capacity.** Sized from the real average on-hand requirement implied by demand x target days of supply, times 1.2 to 1.6 *(assumption)*.
- **Assignment.** Each real order is assigned to the warehouse serving its `order_region` (deterministic rule, recorded as a derived link on `core.shipments`).

### S4. `core.carriers`

- **Grain.** One row per carrier.
- **Logic.** 6 to 8 fictional carriers, each with the shipping modes it offers *(assumption)*. Each real shipment gets a carrier from those offering its real shipping mode on its lane.
- **Note.** Carrier assignment is synthetic, so carrier effects on lateness cannot be learned from the real label. Carrier-level KPIs are shown as synthetic.

### S5. `core.transportation_routes`

- **Grain.** (origin, destination, mode, carrier). Origins are suppliers and warehouses; destinations are warehouses and customer regions.
- **Attributes.** distance_km (great-circle from coordinates, derived), base_cost per unit (distance and mode based) *(assumption)*, transit_days aligned with real promised days for the customer leg, capacity per week.
- **Validation.** Graph is connected: every product has at least one path from a supplier to every region where it was sold (needed for FR-D-1, FR-D-5).

### S6. `core.inventory`

- **Grain.** (warehouse, product, snapshot_date), weekly.
- **Logic.** Simulated with a periodic-review (s, S) policy driven by **real** demand routed to the warehouse: on_hand(t+1) = on_hand(t) + receipts(t) - real demand(t). Initial stock = demand-based target. Stockouts occur naturally when demand exceeds stock; unmet demand is recorded, but real orders are never removed.
- **Attributes.** on_hand, on_order, reserved, stockout_units.
- **Validation.** No negative on_hand; on_hand at or below warehouse capacity; inventory identity holds every week (tested).

### S7. `core.purchase_orders`

- **Grain.** One row per replenishment order from S6.
- **Attributes.** supplier (primary unless capacity-constrained), qty (respecting MOQ and capacity), unit_price (unit cost x small random variation for price-volatility KPIs), order_date, expected_date (order_date + contracted lead time), received_date (expected + supplier delay draw), received_qty, defect_qty, status.
- **Supplier behaviour.** Delay and defect draws follow each supplier's hidden profile, with 2 to 4 suppliers given a deliberate deterioration period *(assumption)*. These are the ground truth for Phase 6 backtests: the risk score should rank those suppliers higher **before** their deterioration shows in OTD. The profiles are stored separately and never exposed to the scoring code.

### S8. `core.shipment_events`

- **Grain.** (shipment, event).
- **Logic.** Created, dispatched, in transit, delivered or cancelled, with timestamps spread between order_date and order_date + real days. Derived from real durations, synthetic in detail.

### S9. Disruption scenarios

- **Grain.** One row per scenario template in `configs/scenarios.yaml`.
- **Contents.** Supplier unavailable, demand change +/- x%, transport cost change, route unavailable, lead time + n days (FR-I-1). Only parameters are stored; impacts are always computed by the simulation engine.

### S10. Contracts and policy documents (Phase 10)

- About 10 to 20 short supplier contracts and operational policies *(assumption)*, generated from templates with the same supplier ids, lead times, MOQs and penalty clauses as S2. Every document carries a "SYNTHETIC DOCUMENT" header.
- **Phase 10 status:** implemented in `backend/app/rag/corpus.py` (`python scripts/build_knowledge_base.py`). It generates 50 documents instead of 10 to 20: one supply agreement for each of the 37 suppliers (so every `contract_ref` in `core.supplier_products` is in a document), one service agreement for each of the 7 carriers, and 6 policies whose thresholds are read from the project configs. Terms the tables do not hold (penalties, notice periods, payment terms) are seeded draws from the ranges in `configs/rag.yaml`.

## 4. Generator acceptance checks (Phase 3 tests)

| Check | Rule |
| --- | --- |
| Labelling | 100% of synthetic rows have `data_origin = 'synthetic'` |
| Determinism | Two runs with the same seed give identical files (hash compare) |
| Referential integrity | Every foreign key resolves |
| Feasibility | Baseline capacities cover peak real demand per product |
| Inventory identity | on_hand(t+1) = on_hand(t) + receipts - demand, never negative |
| Connectivity | Every sold (product, region) pair has a supplier-to-region path |
| No real-data mutation | Row counts and hashes of real staging tables are unchanged after generation |
