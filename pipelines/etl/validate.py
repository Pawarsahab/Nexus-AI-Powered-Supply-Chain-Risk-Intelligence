"""Step 5: data quality checks after a load (NFR-DATA-3).

Each check is a SQL query returning one integer: the number of failing rows (0 = pass).
Results go to etl.data_quality_results; any failed 'error' check makes the pipeline fail.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass

from sqlalchemy import Engine, text

log = logging.getLogger("etl.validate")


@dataclass(frozen=True)
class Check:
    name: str
    layer: str
    severity: str
    sql: str


REAL_TABLES = ["departments", "product_categories", "products", "customers", "order_regions", "orders",
               "order_items", "shipments"]
SYNTHETIC_TABLES = ["suppliers", "supplier_products", "warehouses", "warehouse_regions", "carriers",
                    "carrier_modes", "transportation_routes", "shipment_events", "inventory", "purchase_orders"]

CHECKS: list[Check] = [
    # ---- reconciliation raw -> staging -> core
    Check("staging row count equals raw", "staging", "error",
          "SELECT abs((SELECT count(*) FROM raw.dataco_supply_chain) - (SELECT count(*) FROM staging.dataco_order_items))"),
    Check("core order_items row count equals staging", "core", "error",
          "SELECT abs((SELECT count(*) FROM staging.dataco_order_items) - (SELECT count(*) FROM core.order_items))"),
    Check("orders equal distinct staging order ids", "core", "error",
          "SELECT abs((SELECT count(DISTINCT order_id) FROM staging.dataco_order_items) - (SELECT count(*) FROM core.orders))"),
    Check("every order has exactly one shipment", "core", "error",
          """SELECT count(*) FROM core.orders o LEFT JOIN core.shipments s USING (order_id)
             WHERE s.shipment_id IS NULL"""),
    Check("net sales reconcile with raw order_item_total (cents)", "core", "error",
          """SELECT round(abs((SELECT sum(order_item_total::numeric(12,2)) FROM raw.dataco_supply_chain)
                          - (SELECT sum(net_amount) FROM core.order_items)) * 100)"""),
    Check("units reconcile with raw quantity", "core", "error",
          """SELECT abs((SELECT sum(order_item_quantity::int) FROM raw.dataco_supply_chain)
                        - (SELECT sum(quantity) FROM core.order_items))"""),
    Check("late flag matches raw for every order", "core", "error",
          """SELECT count(*) FROM core.shipments s
             JOIN (SELECT DISTINCT order_id::int AS order_id, late_delivery_risk::int AS late
                   FROM raw.dataco_supply_chain) r USING (order_id)
             WHERE s.is_late <> r.late"""),
    # ---- privacy: personal columns never leave raw
    Check("no personal or masked columns outside raw", "staging", "error",
          """SELECT count(*) FROM information_schema.columns
             WHERE table_schema IN ('staging','core','analytics','ml','app')
               AND column_name ~ '(fname|lname|street|customer_email|customer_password)'"""),
    # ---- lineage labels
    *[Check(f"core.{t} rows labelled real", "core", "error",
            f"SELECT count(*) FROM core.{t} WHERE data_origin <> 'real' OR load_id IS NULL") for t in REAL_TABLES],
    *[Check(f"core.{t} rows labelled synthetic", "core", "error",
            f"SELECT count(*) FROM core.{t} WHERE data_origin <> 'synthetic' OR load_id IS NULL")
      for t in SYNTHETIC_TABLES],
    Check("core.demand_history rows labelled derived", "core", "error",
          "SELECT count(*) FROM core.demand_history WHERE data_origin <> 'derived'"),
    # ---- synthetic links and referential completeness
    Check("every shipment has synthetic warehouse, carrier, route", "core", "error",
          """SELECT count(*) FROM core.shipments WHERE warehouse_id IS NULL OR carrier_id IS NULL
             OR route_id IS NULL OR freight_cost IS NULL OR link_origin IS DISTINCT FROM 'synthetic'"""),
    Check("shipment route matches its region, mode and carrier", "core", "error",
          """SELECT count(*) FROM core.shipments s JOIN core.orders o USING (order_id)
             JOIN core.transportation_routes r ON r.route_id = s.route_id
             WHERE r.leg <> 'outbound' OR r.dest_region <> o.order_region OR r.mode <> s.shipping_mode
                OR r.carrier_id <> s.carrier_id OR r.origin_warehouse_id <> s.warehouse_id"""),
    Check("every product has exactly one primary supplier", "core", "error",
          """SELECT count(*) FROM core.products p
             LEFT JOIN (SELECT product_id, count(*) FILTER (WHERE is_primary) AS n
                        FROM core.supplier_products GROUP BY product_id) sp USING (product_id)
             WHERE COALESCE(sp.n, 0) <> 1"""),
    Check("suppliers only supply products of their own department", "core", "error",
          """SELECT count(*) FROM core.supplier_products sp JOIN core.suppliers s USING (supplier_id)
             JOIN core.products p USING (product_id) JOIN core.product_categories c USING (category_id)
             WHERE c.department_id <> s.department_id"""),
    Check("supplier capacity covers peak monthly real demand", "core", "error",
          """WITH peak AS (SELECT product_id, max(u) AS peak FROM (
                 SELECT product_id, date_trunc('month', demand_date) m, sum(units) u
                 FROM core.demand_history GROUP BY 1, 2) x GROUP BY 1),
             cap AS (SELECT product_id, sum(capacity_per_month) AS cap FROM core.supplier_products GROUP BY 1)
             SELECT count(*) FROM peak JOIN cap USING (product_id) WHERE cap.cap < peak.peak"""),
    Check("network connectivity: every sold product-region has inbound and outbound lanes", "core", "error",
          """WITH sold AS (SELECT DISTINCT dh.product_id, wr.order_region, dh.warehouse_id
                           FROM core.demand_history dh JOIN core.warehouse_regions wr USING (warehouse_id))
             SELECT count(*) FROM sold
             WHERE NOT EXISTS (SELECT 1 FROM core.transportation_routes r JOIN core.supplier_products sp
                                 ON sp.supplier_id = r.origin_supplier_id
                               WHERE r.leg='inbound' AND r.dest_warehouse_id = sold.warehouse_id
                                 AND sp.product_id = sold.product_id)
                OR NOT EXISTS (SELECT 1 FROM core.transportation_routes r
                               WHERE r.leg='outbound' AND r.origin_warehouse_id = sold.warehouse_id
                                 AND r.dest_region = sold.order_region)"""),
    Check("demand_history reconciles with non-cancelled order units", "core", "error",
          """SELECT abs((SELECT sum(units) FROM core.demand_history)
                        - (SELECT sum(oi.quantity) FROM core.order_items oi JOIN core.shipments s USING (order_id)
                           WHERE NOT s.is_cancelled))"""),
    Check("shipment events ordered in time", "core", "error",
          """SELECT count(*) FROM (
                SELECT shipment_id,
                       max(event_ts) FILTER (WHERE event_type='created')    AS c,
                       max(event_ts) FILTER (WHERE event_type='dispatched') AS d,
                       max(event_ts) FILTER (WHERE event_type='in_transit') AS t,
                       max(event_ts) FILTER (WHERE event_type='delivered')  AS v
                FROM core.shipment_events GROUP BY shipment_id) e
             WHERE d < c OR t < d OR v < t"""),
    Check("delivered event equals the real source timestamp", "core", "error",
          """SELECT count(*) FROM core.shipment_events e JOIN core.shipments s USING (shipment_id)
             WHERE e.event_type='delivered' AND e.event_ts <> s.source_shipping_ts"""),
    # ---- inventory simulation integrity
    Check("inventory identity: on_hand(t) = on_hand(t-1) + receipts - shipped", "core", "error",
          """SELECT count(*) FROM (
                SELECT on_hand, receipts_units, shipped_units,
                       lag(on_hand) OVER (PARTITION BY warehouse_id, product_id ORDER BY snapshot_date) AS prev
                FROM core.inventory) x
             WHERE prev IS NOT NULL AND on_hand <> prev + receipts_units - shipped_units"""),
    Check("warehouse on-hand within capacity every week", "core", "error",
          """SELECT count(*) FROM (SELECT warehouse_id, snapshot_date, sum(on_hand) AS oh
                                   FROM core.inventory GROUP BY 1, 2) i
             JOIN core.warehouses w USING (warehouse_id) WHERE i.oh > w.capacity_units"""),
    Check("inventory demand equals demand_history over the simulated weeks", "core", "error",
          """SELECT abs((SELECT sum(demand_units) FROM core.inventory)
                        - (SELECT sum(units) FROM core.demand_history
                           WHERE demand_date BETWEEN (SELECT min(snapshot_date) - 6 FROM core.inventory)
                                                 AND (SELECT max(snapshot_date) FROM core.inventory)))"""),
    Check("purchase orders respect MOQ", "core", "error",
          """SELECT count(*) FROM core.purchase_orders po JOIN core.supplier_products sp USING (supplier_id, product_id)
             WHERE po.qty < sp.moq"""),
    Check("purchase orders respect monthly supplier capacity", "core", "error",
          """SELECT count(*) FROM (SELECT supplier_id, product_id, date_trunc('month', order_date), sum(qty) q
                                   FROM core.purchase_orders GROUP BY 1, 2, 3) x
             JOIN core.supplier_products sp USING (supplier_id, product_id) WHERE x.q > sp.capacity_per_month"""),
    # ---- warnings: data properties worth seeing, not load errors
    Check("cancelled shipments with real days above promise (source convention, flag 0)", "core", "warn",
          """SELECT count(*) FROM core.shipments WHERE is_cancelled AND actual_transit_days > promised_transit_days"""),
]


def run_checks(engine: Engine, load_id: int) -> list[dict]:
    results = []
    with engine.begin() as conn:
        for c in CHECKS:
            failing = int(conn.execute(text(c.sql)).scalar_one() or 0)
            passed = failing == 0
            results.append({"check": c.name, "layer": c.layer, "severity": c.severity, "passed": passed,
                            "failing_rows": failing})
            conn.execute(text("""INSERT INTO etl.data_quality_results (load_id, layer, check_name, severity,
                                    passed, failing_rows, details)
                                 VALUES (:l, :layer, :n, :sev, :p, :f, CAST(:d AS jsonb))"""),
                         {"l": load_id, "layer": c.layer, "n": c.name, "sev": c.severity, "p": passed,
                          "f": failing, "d": json.dumps({"sql": " ".join(c.sql.split())})})
            level = logging.INFO if passed else (logging.ERROR if c.severity == "error" else logging.WARNING)
            log.log(level, "%s %s (failing rows: %s)", "PASS" if passed else "FAIL",
                                               c.name, failing)
    return results
