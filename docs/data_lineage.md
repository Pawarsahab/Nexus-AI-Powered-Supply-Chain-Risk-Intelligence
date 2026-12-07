# Data lineage (Phase 3)

Every row in NEXUS can be traced to a source file or a generator run. This document says how.

## 1. Flow

```mermaid
flowchart LR
    CSV["DataCo CSV (Mendeley v5, sha256 pinned)"] -->|raw_load: COPY, text, unchanged| RAW[raw.dataco_supply_chain]
    RAW -->|staging_dataco.sql: types, trim, drop personal/redundant| STG[staging.dataco_order_items]
    STG -->|core_real.sql| REAL["core: departments, product_categories, products, customers,<br/>order_regions, orders, order_items, shipments (real)"]
    REAL -->|synthetic_load.read_inputs| GEN["synthetic.py generators<br/>(seed + configs/synthetic.yaml)"]
    CFG[configs/synthetic.yaml] --> GEN
    GEN -->|CSV + manifest| FILES[data/synthetic/*.csv]
    GEN -->|COPY| SYN["core: suppliers, supplier_products, warehouses, warehouse_regions, carriers,<br/>carrier_modes, transportation_routes, shipment_events, inventory, purchase_orders (synthetic)"]
    GEN -->|UPDATE links| REAL
    GEN --> DER["core.demand_history (derived)"]
    GEN --> TRUTH[synthetic_truth.supplier_profiles]
    REAL & SYN & DER --> AN["analytics views"]
    REAL & SYN & DER --> VAL[validate.py checks] --> DQ[etl.data_quality_results]
```

## 2. How a row is traced

| Column | Meaning |
| --- | --- |
| `data_origin` | `real` (public DataCo), `synthetic` (generated), `derived` (computed from real and synthetic rows) |
| `source_dataset` | `dataco_v5` or `nexus_synthetic` |
| `load_id` | the `etl.load_runs` row that wrote it: step, start and end time, status, source file and SHA-256, git commit, parameters (seed, generator version), row counts |
| `core.shipments.link_origin` | `synthetic` for the warehouse, carrier, route and freight cost columns of an otherwise real row |

`raw.dataco_supply_chain.source_row` is the 1-based line number in the CSV (excluding the header), so any core order item can be traced to its exact source line through `order_item_id`.

## 3. Transformation rules (raw → staging → core)

| Rule | Where | Why |
| --- | --- | --- |
| Header mapped to snake_case names from `configs/dataco_dictionary.yaml`; schema drift fails the load | `raw_load.py` | Stable names; detect a changed source file |
| Values copied as text, not changed | `raw_load.py` | Raw stays identical to the published file |
| Trim and collapse whitespace in names and regions | `staging_dataco.sql` | 17,925 region values had stray spaces (Phase 2) |
| Dates parsed with format `MM/DD/YYYY HH24:MI` | `staging_dataco.sql` | Source format, no time zone |
| Zip codes rebuilt as 5-character text with leading zeros | `staging_dataco.sql` | Source stores them as floats (e.g. `725.0`) |
| Customer country `EE. UU.` → `US`, `Puerto Rico` → `PR` | `staging_dataco.sql` | ISO codes |
| Personal (first/last name, street), masked (email, password), empty and redundant columns not carried | `staging_dataco.sql` | Privacy by default; Phase 2 limitation L8 |
| Duplicate category name gets the id in `display_name` ("Electronics (13)") | `core_real.sql` | Phase 2 limitation L10 |
| Exact discount rate recomputed as discount / gross; published rounded rate kept | `core_real.sql` | Phase 2 limitation L9 |
| `promised_date = order date + scheduled days`, `actual_date = order date + real days` | `core_real.sql` | Dates for dashboards; the real days remain the source of truth |
| `is_cancelled = delivery_status = 'Shipping canceled'`; `is_late` copied from the source flag | `core_real.sql` | Constraint `ck_late_definition` enforces the Phase 2 target definition |

## 4. Synthetic generation (what is generated from what)

| Output | Driven by real data | Generated (assumption, configs/synthetic.yaml) |
| --- | --- | --- |
| suppliers | number per department | country, coordinates, tier |
| supplier_products | product department, list price, peak monthly and mean weekly demand | primary/alternative choice, unit cost factor, lead time, MOQ, capacity factor |
| warehouses, warehouse_regions | destination regions and markets | locations (real city coordinates), serving map; capacity = peak simulated on-hand x headroom |
| transportation_routes | regions, weekly lane volumes | carriers, distances (great-circle), costs, transit days, capacities |
| shipment links | each real shipment's region, mode and units | carrier choice among lane carriers; freight = lane cost per unit x units |
| shipment_events | real order time and real delivered timestamp | dispatched and in-transit times between them; cancellation time |
| demand_history (derived) | real non-cancelled order items by product, day, region | warehouse = serving warehouse of the region |
| inventory, purchase_orders | real weekly demand per warehouse and product | (s, S) policy, supplier delays, short shipments, defects, price noise from hidden profiles |

Same seed + same generator version + same real inputs give byte-identical CSVs (`data/synthetic/_manifest.json`); a unit test and repeated full runs confirm it.

## 5. Validation

`pipelines/etl/validate.py` runs 42 checks after every load: 41 with severity `error` (the run fails if any fails) and 1 `warn`. They cover reconciliation with the raw file (rows, units, net sales to the cent, late flag per order), privacy (no personal columns outside raw), lineage labels on every core table, referential completeness of synthetic links, supplier/department consistency, capacity coverage, network connectivity, event ordering, inventory identity, warehouse capacity, MOQ and monthly supplier capacity. Results per run are in `etl.data_quality_results`.

## 6. Refresh policy

The pipeline is a full refresh: each run truncates and rebuilds raw, staging, core, `synthetic_truth`, and the derived score, prediction and forecast tables. `etl.load_runs` and `etl.data_quality_results` keep the history of every run. Incremental loading is not needed while data arrives by file (Phase 1 scope).
