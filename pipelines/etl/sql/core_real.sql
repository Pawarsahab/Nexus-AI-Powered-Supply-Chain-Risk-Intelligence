-- Step 3: staging -> core (real public data). Full refresh of every core table.
-- :load_id = this step's run, :src = source dataset label.

TRUNCATE core.departments, core.product_categories, core.products, core.customers, core.order_regions,
         core.orders, core.order_items, core.shipments, core.shipment_events, core.suppliers,
         core.supplier_products, core.warehouses, core.warehouse_regions, core.carriers, core.carrier_modes,
         core.transportation_routes, core.demand_history, core.inventory, core.purchase_orders,
         synthetic_truth.supplier_profiles, analytics.supplier_risk_scores, ml.risk_predictions,
         ml.inventory_forecasts, analytics.inventory_policy, analytics.redistribution_candidates,
         analytics.network_node_metrics, analytics.optimization_recommendations, analytics.optimization_runs, rag.chunks, rag.documents,
         app.scenario_simulations CASCADE;

INSERT INTO core.departments (department_id, name, data_origin, source_dataset, load_id)
SELECT department_id, min(department_name), 'real', :src, :load_id
FROM staging.dataco_order_items
GROUP BY department_id;

INSERT INTO core.product_categories (category_id, department_id, name, display_name, data_origin, source_dataset, load_id)
SELECT c.category_id, c.department_id, c.category_name,
       CASE WHEN count(*) OVER (PARTITION BY c.category_name) > 1
            THEN c.category_name || ' (' || c.category_id || ')' ELSE c.category_name END,
       'real', :src, :load_id
FROM (SELECT DISTINCT category_id, department_id, category_name FROM staging.dataco_order_items) c;

INSERT INTO core.products (product_id, category_id, name, list_price, image_url, first_sold_ts, last_sold_ts,
                           data_origin, source_dataset, load_id)
SELECT product_id, min(category_id), min(product_name), min(product_price), min(product_image),
       min(order_ts), max(order_ts), 'real', :src, :load_id
FROM staging.dataco_order_items
GROUP BY product_id;

INSERT INTO core.customers (customer_id, segment, store_city, store_state, store_country, store_zipcode,
                            store_lat, store_lon, data_origin, source_dataset, load_id)
SELECT DISTINCT ON (customer_id)
       customer_id, customer_segment, customer_city, customer_state, customer_country, customer_zipcode,
       store_lat, store_lon, 'real', :src, :load_id
FROM staging.dataco_order_items
ORDER BY customer_id, order_ts DESC;

INSERT INTO core.order_regions (order_region, market, data_origin, source_dataset, load_id)
SELECT DISTINCT order_region, market, 'real', :src, :load_id
FROM staging.dataco_order_items;

INSERT INTO core.orders (order_id, customer_id, order_ts, payment_type, order_status, market, order_region,
                         dest_country, dest_state, dest_city, dest_zipcode, data_origin, source_dataset, load_id)
SELECT DISTINCT ON (order_id)
       order_id, customer_id, order_ts, payment_type, order_status, market, order_region,
       order_country, order_state, order_city, order_zipcode, 'real', :src, :load_id
FROM staging.dataco_order_items
ORDER BY order_id, order_item_id;

INSERT INTO core.order_items (order_item_id, order_id, product_id, quantity, unit_price, gross_amount,
                              discount_amount, discount_rate, discount_rate_published, net_amount, profit_amount,
                              profit_ratio, data_origin, source_dataset, load_id)
SELECT order_item_id, order_id, product_id, quantity, unit_price, gross_amount, discount_amount,
       ROUND(discount_amount / NULLIF(gross_amount, 0), 6), discount_rate_published, net_amount,
       profit_amount, profit_ratio, 'real', :src, :load_id
FROM staging.dataco_order_items;

INSERT INTO core.shipments (shipment_id, order_id, shipping_mode, promised_transit_days, actual_transit_days,
                            promised_date, actual_date, source_shipping_ts, delivery_status, is_cancelled,
                            is_late, data_origin, source_dataset, load_id)
SELECT DISTINCT ON (order_id)
       order_id, order_id, shipping_mode, days_scheduled, days_real,
       order_ts::date + days_scheduled, order_ts::date + days_real, source_shipping_ts,
       delivery_status, delivery_status = 'Shipping canceled', late_delivery_risk,
       'real', :src, :load_id
FROM staging.dataco_order_items
ORDER BY order_id, order_item_id;
