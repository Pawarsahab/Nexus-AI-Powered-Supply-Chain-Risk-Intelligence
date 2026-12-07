-- Step 2: raw -> staging. Typed, whitespace-normalised, personal and redundant columns removed.
-- :raw_load_id = load_id of the raw rows to read; :load_id = this step's run.
-- Removed on purpose: customer_fname, customer_lname, customer_street (personal data),
-- customer_email, customer_password (masked constants), product_description (empty),
-- product_status (constant), benefit_per_order, sales_per_customer, order_customer_id,
-- order_item_cardprod_id, product_category_id (identical to other columns; checked in Phase 2).

TRUNCATE staging.dataco_order_items;

INSERT INTO staging.dataco_order_items (
    order_item_id, order_id, customer_id, product_id, category_id, category_name, department_id,
    department_name, product_name, product_price, product_image, payment_type, order_ts, source_shipping_ts,
    shipping_mode, days_scheduled, days_real, delivery_status, late_delivery_risk, order_status, market,
    order_region, order_country, order_state, order_city, order_zipcode, customer_segment, customer_city,
    customer_state, customer_country, customer_zipcode, store_lat, store_lon, quantity, unit_price,
    gross_amount, discount_amount, discount_rate_published, net_amount, profit_amount, profit_ratio, load_id)
SELECT
    order_item_id::int,
    order_id::int,
    customer_id::int,
    product_card_id::int,
    category_id::int,
    regexp_replace(btrim(category_name), '\s+', ' ', 'g'),
    department_id::int,
    regexp_replace(btrim(department_name), '\s+', ' ', 'g'),
    regexp_replace(btrim(product_name), '\s+', ' ', 'g'),
    product_price::numeric(12, 2),
    NULLIF(btrim(product_image), ''),
    btrim(payment_type),
    to_timestamp(order_date, 'MM/DD/YYYY HH24\:MI')::timestamp,
    to_timestamp(shipping_date, 'MM/DD/YYYY HH24\:MI')::timestamp,
    btrim(shipping_mode),
    days_for_shipment_scheduled::smallint,
    days_for_shipping_real::smallint,
    btrim(delivery_status),
    late_delivery_risk::smallint,
    btrim(order_status),
    btrim(market),
    regexp_replace(btrim(order_region), '\s+', ' ', 'g'),
    btrim(order_country),
    NULLIF(btrim(order_state), ''),
    btrim(order_city),
    CASE WHEN NULLIF(btrim(order_zipcode), '') IS NULL THEN NULL
         ELSE lpad(split_part(btrim(order_zipcode), '.', 1), 5, '0') END,
    btrim(customer_segment),
    NULLIF(btrim(customer_city), ''),
    NULLIF(btrim(customer_state), ''),
    CASE btrim(customer_country) WHEN 'EE. UU.' THEN 'US' WHEN 'Puerto Rico' THEN 'PR' ELSE btrim(customer_country) END,
    CASE WHEN NULLIF(btrim(customer_zipcode), '') IS NULL THEN NULL
         ELSE lpad(split_part(btrim(customer_zipcode), '.', 1), 5, '0') END,
    latitude::double precision,
    longitude::double precision,
    order_item_quantity::smallint,
    order_item_product_price::numeric(12, 2),
    sales::numeric(12, 2),
    order_item_discount::numeric(12, 2),
    order_item_discount_rate::numeric(6, 4),
    order_item_total::numeric(12, 2),
    order_profit_per_order::numeric(12, 2),
    order_item_profit_ratio::numeric(8, 4),
    :load_id
FROM raw.dataco_supply_chain
WHERE load_id = :raw_load_id;
