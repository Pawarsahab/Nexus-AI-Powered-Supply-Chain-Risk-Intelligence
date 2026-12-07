"""NEXUS ETL (Phase 3).

Steps, in order (pipelines/etl/pipeline.py runs them):
  1. raw_load        DataCo CSV -> raw.dataco_supply_chain (text, unchanged)
  2. staging         raw -> staging.dataco_order_items (typed, trimmed, no personal data)
  3. core_real       staging -> core reference, orders, order_items, shipments (data_origin = real)
  4. synthetic       seeded generators -> suppliers, warehouses, carriers, routes, shipment links,
                     events, inventory, purchase orders (data_origin = synthetic); demand_history (derived)
  5. validate        data quality checks -> etl.data_quality_results; any failed 'error' check fails the run
Each step writes an etl.load_runs row; every core row carries the load_id that wrote it.
"""
