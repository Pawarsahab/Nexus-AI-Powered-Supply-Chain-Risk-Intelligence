-- Analytics layer, version 0002 (Phase 3): base views used by dashboards and later phases.
-- KPI definitions follow Phase 1 section 1.4. Views are plain (always current);
-- Phase 13 may materialise the slow ones if NFR-PERF-1 needs it.

CREATE OR REPLACE VIEW analytics.v_order_value AS
SELECT oi.order_id,
       SUM(oi.quantity)        AS units,
       SUM(oi.gross_amount)    AS gross_amount,
       SUM(oi.discount_amount) AS discount_amount,
       SUM(oi.net_amount)      AS net_amount,
       SUM(oi.profit_amount)   AS profit_amount,
       COUNT(*)                AS order_lines
FROM core.order_items oi
GROUP BY oi.order_id;
COMMENT ON VIEW analytics.v_order_value IS 'Order totals from real order items.';

CREATE OR REPLACE VIEW analytics.v_shipments AS
SELECT s.shipment_id,
       s.order_id,
       o.order_ts,
       o.order_ts::date                                         AS order_date,
       date_trunc('month', o.order_ts)::date                    AS order_month,
       o.customer_id,
       c.segment                                                AS customer_segment,
       o.market,
       o.order_region,
       o.dest_country,
       o.payment_type,
       s.shipping_mode,
       s.promised_transit_days,
       s.actual_transit_days,
       s.promised_date,
       s.actual_date,
       s.delivery_status,
       s.is_cancelled,
       s.is_late,
       CASE WHEN s.is_cancelled THEN NULL
            ELSE GREATEST(s.actual_transit_days - s.promised_transit_days, 0) END AS delay_days,
       s.warehouse_id,
       w.code                                                   AS warehouse_code,
       s.carrier_id,
       ca.code                                                  AS carrier_code,
       s.route_id,
       s.freight_cost,
       v.units,
       v.net_amount                                             AS order_value,
       v.profit_amount                                          AS order_profit,
       s.data_origin,
       s.link_origin
FROM core.shipments s
JOIN core.orders o         ON o.order_id = s.order_id
JOIN core.customers c      ON c.customer_id = o.customer_id
JOIN analytics.v_order_value v ON v.order_id = s.order_id
LEFT JOIN core.warehouses w ON w.warehouse_id = s.warehouse_id
LEFT JOIN core.carriers ca  ON ca.carrier_id = s.carrier_id;
COMMENT ON VIEW analytics.v_shipments IS 'One row per shipment with order context. Timing/status real; warehouse, carrier, freight synthetic (link_origin).';

CREATE OR REPLACE VIEW analytics.v_kpi_monthly AS
SELECT order_month,
       COUNT(*)                                                         AS total_shipments,
       COUNT(*) FILTER (WHERE NOT is_cancelled)                         AS delivered_shipments,
       COUNT(*) FILTER (WHERE is_cancelled)                             AS cancelled_shipments,
       COUNT(*) FILTER (WHERE is_late = 1)                              AS delayed_shipments,
       ROUND(100.0 * COUNT(*) FILTER (WHERE NOT is_cancelled AND is_late = 0)
             / NULLIF(COUNT(*) FILTER (WHERE NOT is_cancelled), 0), 2)  AS otd_pct,
       ROUND(AVG(delay_days) FILTER (WHERE is_late = 1), 3)             AS avg_delay_days_late,
       ROUND(SUM(order_value), 2)                                       AS sales_net,
       ROUND(SUM(freight_cost), 2)                                      AS transportation_cost_synthetic
FROM analytics.v_shipments
GROUP BY order_month;
COMMENT ON VIEW analytics.v_kpi_monthly IS 'Phase 1 KPIs by month. OTD = on-time delivered / delivered (cancelled excluded). Transportation cost is synthetic.';

CREATE OR REPLACE VIEW analytics.v_supplier_po_performance AS
SELECT po.supplier_id,
       s.code                                                            AS supplier_code,
       date_trunc('month', po.order_date)::date                          AS po_month,
       COUNT(*)                                                          AS purchase_orders,
       COUNT(*) FILTER (WHERE po.received_date IS NOT NULL)              AS received_orders,
       ROUND(100.0 * COUNT(*) FILTER (WHERE po.received_date <= po.expected_date)
             / NULLIF(COUNT(*) FILTER (WHERE po.received_date IS NOT NULL), 0), 2) AS otd_pct,
       ROUND(AVG(GREATEST(po.received_date - po.expected_date, 0))
             FILTER (WHERE po.received_date > po.expected_date), 2)      AS avg_delay_days_late,
       ROUND(SUM(po.received_qty)::numeric / NULLIF(SUM(po.qty), 0), 4)  AS fill_rate,
       ROUND(SUM(po.defect_qty)::numeric / NULLIF(SUM(po.received_qty), 0), 4) AS defect_rate,
       ROUND(SUM(po.qty * po.unit_price), 2)                             AS spend
FROM core.purchase_orders po
JOIN core.suppliers s ON s.supplier_id = po.supplier_id
GROUP BY po.supplier_id, s.code, date_trunc('month', po.order_date);
COMMENT ON VIEW analytics.v_supplier_po_performance IS 'Monthly supplier delivery KPIs from synthetic purchase orders.';

CREATE OR REPLACE VIEW analytics.v_inventory_latest AS
WITH latest AS (
    SELECT DISTINCT ON (warehouse_id, product_id) *
    FROM core.inventory
    ORDER BY warehouse_id, product_id, snapshot_date DESC
), recent_demand AS (
    SELECT warehouse_id, product_id, AVG(demand_units)::numeric / 7 AS avg_daily_demand_8w
    FROM (
        SELECT i.*, ROW_NUMBER() OVER (PARTITION BY warehouse_id, product_id ORDER BY snapshot_date DESC) AS rn
        FROM core.inventory i
    ) x
    WHERE rn <= 8
    GROUP BY warehouse_id, product_id
)
SELECT l.warehouse_id, l.product_id, l.snapshot_date, l.on_hand, l.on_order,
       ROUND(r.avg_daily_demand_8w, 3)                                   AS avg_daily_demand_8w,
       ROUND(l.on_hand / NULLIF(r.avg_daily_demand_8w, 0), 1)            AS days_of_supply,
       l.data_origin
FROM latest l
LEFT JOIN recent_demand r USING (warehouse_id, product_id);
COMMENT ON VIEW analytics.v_inventory_latest IS 'Latest synthetic inventory snapshot per warehouse and product with days of supply.';

-- Read-only access for analytics and the agent layer (NFR-SEC-3). synthetic_truth and app.users are excluded.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'nexus_readonly') THEN
        GRANT USAGE ON SCHEMA core, analytics, ml TO nexus_readonly;
        GRANT SELECT ON ALL TABLES IN SCHEMA core, analytics, ml TO nexus_readonly;
        GRANT USAGE ON SCHEMA app TO nexus_readonly;
        GRANT SELECT ON app.alerts, app.scenario_simulations TO nexus_readonly;
    END IF;
END
$$;
