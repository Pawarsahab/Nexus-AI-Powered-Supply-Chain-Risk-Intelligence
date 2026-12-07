-- NEXUS relational schema, version 0001 (Phase 3).
-- Applied only through Alembic (backend/alembic/versions/0001_initial_schema.py).
--
-- Layers
--   raw             public files loaded unchanged (all TEXT), one table per source file
--   staging         typed, trimmed, renamed copies of raw; personal fields removed
--   core            normalised operational model (real + synthetic + derived rows)
--   analytics       KPI views and score tables for dashboards
--   ml              model registry, predictions, forecasts
--   app             users, alerts, scenarios, audit
--   etl             load runs and data quality results (lineage)
--   synthetic_truth hidden generator parameters (ground truth for backtests; never exposed to scoring code)
--
-- Cross-cutting lineage columns on core tables
--   data_origin     'real' | 'synthetic' | 'derived'
--   source_dataset  e.g. 'dataco_v5', 'nexus_synthetic'
--   load_id         etl.load_runs row that wrote the row

CREATE SCHEMA IF NOT EXISTS raw;
CREATE SCHEMA IF NOT EXISTS staging;
CREATE SCHEMA IF NOT EXISTS core;
CREATE SCHEMA IF NOT EXISTS analytics;
CREATE SCHEMA IF NOT EXISTS ml;
CREATE SCHEMA IF NOT EXISTS app;
CREATE SCHEMA IF NOT EXISTS etl;
CREATE SCHEMA IF NOT EXISTS synthetic_truth;

-- ========================================================================== etl
CREATE TABLE etl.load_runs (
    load_id         BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    pipeline        TEXT        NOT NULL,
    step            TEXT        NOT NULL,
    source_dataset  TEXT,
    source_file     TEXT,
    source_sha256   TEXT,
    code_version    TEXT,
    params          JSONB       NOT NULL DEFAULT '{}'::jsonb,
    status          TEXT        NOT NULL DEFAULT 'running'
                    CHECK (status IN ('running', 'succeeded', 'failed')),
    rows_in         BIGINT,
    rows_out        BIGINT,
    error           TEXT,
    started_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at     TIMESTAMPTZ
);
COMMENT ON TABLE etl.load_runs IS 'One row per ETL step execution; every core row points to the run that wrote it.';

CREATE TABLE etl.data_quality_results (
    result_id     BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    load_id       BIGINT      NOT NULL REFERENCES etl.load_runs(load_id) ON DELETE CASCADE,
    layer         TEXT        NOT NULL,
    check_name    TEXT        NOT NULL,
    severity      TEXT        NOT NULL CHECK (severity IN ('error', 'warn')),
    passed        BOOLEAN     NOT NULL,
    failing_rows  BIGINT      NOT NULL DEFAULT 0,
    details       JSONB       NOT NULL DEFAULT '{}'::jsonb,
    checked_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ix_dq_results_load ON etl.data_quality_results(load_id);
COMMENT ON TABLE etl.data_quality_results IS 'Result of every validation check per run; severity=error failures stop the pipeline.';

-- ========================================================================== raw
CREATE TABLE raw.dataco_supply_chain (
    load_id                      BIGINT NOT NULL REFERENCES etl.load_runs(load_id),
    source_row                   BIGINT NOT NULL,
    payment_type                 TEXT,
    days_for_shipping_real       TEXT,
    days_for_shipment_scheduled  TEXT,
    benefit_per_order            TEXT,
    sales_per_customer           TEXT,
    delivery_status              TEXT,
    late_delivery_risk           TEXT,
    category_id                  TEXT,
    category_name                TEXT,
    customer_city                TEXT,
    customer_country             TEXT,
    customer_email               TEXT,
    customer_fname               TEXT,
    customer_id                  TEXT,
    customer_lname               TEXT,
    customer_password            TEXT,
    customer_segment             TEXT,
    customer_state               TEXT,
    customer_street              TEXT,
    customer_zipcode             TEXT,
    department_id                TEXT,
    department_name              TEXT,
    latitude                     TEXT,
    longitude                    TEXT,
    market                       TEXT,
    order_city                   TEXT,
    order_country                TEXT,
    order_customer_id            TEXT,
    order_date                   TEXT,
    order_id                     TEXT,
    order_item_cardprod_id       TEXT,
    order_item_discount          TEXT,
    order_item_discount_rate     TEXT,
    order_item_id                TEXT,
    order_item_product_price     TEXT,
    order_item_profit_ratio      TEXT,
    order_item_quantity          TEXT,
    sales                        TEXT,
    order_item_total             TEXT,
    order_profit_per_order       TEXT,
    order_region                 TEXT,
    order_state                  TEXT,
    order_status                 TEXT,
    order_zipcode                TEXT,
    product_card_id              TEXT,
    product_category_id          TEXT,
    product_description          TEXT,
    product_image                TEXT,
    product_name                 TEXT,
    product_price                TEXT,
    product_status               TEXT,
    shipping_date                TEXT,
    shipping_mode                TEXT,
    PRIMARY KEY (load_id, source_row)
);
COMMENT ON TABLE raw.dataco_supply_chain IS 'DataCo v5 CSV loaded byte-for-byte as text (column names snake_cased). Real public data, CC BY 4.0. Contains masked/personal columns that never leave raw.';

-- ========================================================================== staging
CREATE TABLE staging.dataco_order_items (
    order_item_id            INTEGER PRIMARY KEY,
    order_id                 INTEGER        NOT NULL,
    customer_id              INTEGER        NOT NULL,
    product_id               INTEGER        NOT NULL,
    category_id              INTEGER        NOT NULL,
    category_name            TEXT           NOT NULL,
    department_id            INTEGER        NOT NULL,
    department_name          TEXT           NOT NULL,
    product_name             TEXT           NOT NULL,
    product_price            NUMERIC(12, 2) NOT NULL,
    product_image            TEXT,
    payment_type             TEXT           NOT NULL,
    order_ts                 TIMESTAMP      NOT NULL,
    source_shipping_ts       TIMESTAMP      NOT NULL,
    shipping_mode            TEXT           NOT NULL,
    days_scheduled           SMALLINT       NOT NULL,
    days_real                SMALLINT       NOT NULL,
    delivery_status          TEXT           NOT NULL,
    late_delivery_risk       SMALLINT       NOT NULL,
    order_status             TEXT           NOT NULL,
    market                   TEXT           NOT NULL,
    order_region             TEXT           NOT NULL,
    order_country            TEXT           NOT NULL,
    order_state              TEXT,
    order_city               TEXT           NOT NULL,
    order_zipcode            TEXT,
    customer_segment         TEXT           NOT NULL,
    customer_city            TEXT,
    customer_state           TEXT,
    customer_country         TEXT           NOT NULL,
    customer_zipcode         TEXT,
    store_lat                DOUBLE PRECISION,
    store_lon                DOUBLE PRECISION,
    quantity                 SMALLINT       NOT NULL,
    unit_price               NUMERIC(12, 2) NOT NULL,
    gross_amount             NUMERIC(12, 2) NOT NULL,
    discount_amount          NUMERIC(12, 2) NOT NULL,
    discount_rate_published  NUMERIC(6, 4)  NOT NULL,
    net_amount               NUMERIC(12, 2) NOT NULL,
    profit_amount            NUMERIC(12, 2) NOT NULL,
    profit_ratio             NUMERIC(8, 4)  NOT NULL,
    load_id                  BIGINT NOT NULL REFERENCES etl.load_runs(load_id)
);
COMMENT ON TABLE staging.dataco_order_items IS 'Typed, trimmed DataCo rows. Personal (names, street), masked (email, password), empty and redundant columns removed.';

-- ========================================================================== core: reference
CREATE TABLE core.departments (
    department_id   INTEGER PRIMARY KEY,
    name            TEXT NOT NULL UNIQUE,
    data_origin     TEXT NOT NULL DEFAULT 'real' CHECK (data_origin IN ('real', 'synthetic', 'derived')),
    source_dataset  TEXT NOT NULL,
    load_id         BIGINT NOT NULL REFERENCES etl.load_runs(load_id),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE core.product_categories (
    category_id     INTEGER PRIMARY KEY,
    department_id   INTEGER NOT NULL REFERENCES core.departments(department_id),
    name            TEXT NOT NULL,
    display_name    TEXT NOT NULL UNIQUE,
    data_origin     TEXT NOT NULL DEFAULT 'real' CHECK (data_origin IN ('real', 'synthetic', 'derived')),
    source_dataset  TEXT NOT NULL,
    load_id         BIGINT NOT NULL REFERENCES etl.load_runs(load_id),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
COMMENT ON COLUMN core.product_categories.display_name IS 'Unique label; duplicate source names are suffixed with the id, e.g. "Electronics (13)".';

CREATE TABLE core.products (
    product_id      INTEGER PRIMARY KEY,
    category_id     INTEGER NOT NULL REFERENCES core.product_categories(category_id),
    name            TEXT NOT NULL,
    list_price      NUMERIC(12, 2) NOT NULL CHECK (list_price > 0),
    image_url       TEXT,
    first_sold_ts   TIMESTAMP,
    last_sold_ts    TIMESTAMP,
    data_origin     TEXT NOT NULL DEFAULT 'real' CHECK (data_origin IN ('real', 'synthetic', 'derived')),
    source_dataset  TEXT NOT NULL,
    load_id         BIGINT NOT NULL REFERENCES etl.load_runs(load_id),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ix_products_category ON core.products(category_id);

CREATE TABLE core.customers (
    customer_id     INTEGER PRIMARY KEY,
    segment         TEXT NOT NULL CHECK (segment IN ('Consumer', 'Corporate', 'Home Office')),
    store_city      TEXT,
    store_state     TEXT,
    store_country   TEXT NOT NULL,
    store_zipcode   TEXT,
    store_lat       DOUBLE PRECISION,
    store_lon       DOUBLE PRECISION,
    data_origin     TEXT NOT NULL DEFAULT 'real' CHECK (data_origin IN ('real', 'synthetic', 'derived')),
    source_dataset  TEXT NOT NULL,
    load_id         BIGINT NOT NULL REFERENCES etl.load_runs(load_id),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
COMMENT ON TABLE core.customers IS 'Customer id, segment and purchase-store location only. No names or street addresses are stored.';

CREATE TABLE core.order_regions (
    order_region    TEXT PRIMARY KEY,
    market          TEXT NOT NULL CHECK (market IN ('Africa', 'Europe', 'LATAM', 'Pacific Asia', 'USCA')),
    centroid_lat    DOUBLE PRECISION,
    centroid_lon    DOUBLE PRECISION,
    data_origin     TEXT NOT NULL DEFAULT 'real' CHECK (data_origin IN ('real', 'synthetic', 'derived')),
    source_dataset  TEXT NOT NULL,
    load_id         BIGINT NOT NULL REFERENCES etl.load_runs(load_id),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
COMMENT ON COLUMN core.order_regions.centroid_lat IS 'Approximate region centroid from configs/synthetic.yaml (derived, for maps and distances).';

-- ========================================================================== core: orders
CREATE TABLE core.orders (
    order_id        INTEGER PRIMARY KEY,
    customer_id     INTEGER NOT NULL REFERENCES core.customers(customer_id),
    order_ts        TIMESTAMP NOT NULL,
    payment_type    TEXT NOT NULL CHECK (payment_type IN ('DEBIT', 'TRANSFER', 'PAYMENT', 'CASH')),
    order_status    TEXT NOT NULL,
    market          TEXT NOT NULL,
    order_region    TEXT NOT NULL REFERENCES core.order_regions(order_region),
    dest_country    TEXT NOT NULL,
    dest_state      TEXT,
    dest_city       TEXT NOT NULL,
    dest_zipcode    TEXT,
    data_origin     TEXT NOT NULL DEFAULT 'real' CHECK (data_origin IN ('real', 'synthetic', 'derived')),
    source_dataset  TEXT NOT NULL,
    load_id         BIGINT NOT NULL REFERENCES etl.load_runs(load_id),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ix_orders_customer ON core.orders(customer_id);
CREATE INDEX ix_orders_ts ON core.orders(order_ts);
CREATE INDEX ix_orders_region ON core.orders(order_region);
COMMENT ON COLUMN core.orders.order_status IS 'Status at extraction time, not at order time: never a model feature.';

CREATE TABLE core.order_items (
    order_item_id            INTEGER PRIMARY KEY,
    order_id                 INTEGER NOT NULL REFERENCES core.orders(order_id),
    product_id               INTEGER NOT NULL REFERENCES core.products(product_id),
    quantity                 SMALLINT NOT NULL CHECK (quantity > 0),
    unit_price               NUMERIC(12, 2) NOT NULL CHECK (unit_price > 0),
    gross_amount             NUMERIC(12, 2) NOT NULL CHECK (gross_amount >= 0),
    discount_amount          NUMERIC(12, 2) NOT NULL CHECK (discount_amount >= 0),
    discount_rate            NUMERIC(8, 6) NOT NULL CHECK (discount_rate BETWEEN 0 AND 1),
    discount_rate_published  NUMERIC(6, 4) NOT NULL,
    net_amount               NUMERIC(12, 2) NOT NULL,
    profit_amount            NUMERIC(12, 2) NOT NULL,
    profit_ratio             NUMERIC(8, 4) NOT NULL,
    data_origin     TEXT NOT NULL DEFAULT 'real' CHECK (data_origin IN ('real', 'synthetic', 'derived')),
    source_dataset  TEXT NOT NULL,
    load_id         BIGINT NOT NULL REFERENCES etl.load_runs(load_id),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT ck_order_items_net CHECK (abs(net_amount - (gross_amount - discount_amount)) <= 0.02)
);
CREATE INDEX ix_order_items_order ON core.order_items(order_id);
CREATE INDEX ix_order_items_product ON core.order_items(product_id);
COMMENT ON COLUMN core.order_items.discount_rate IS 'Exact rate recomputed as discount_amount / gross_amount (derived); the published rate is rounded to 2 decimals.';

-- ========================================================================== core: supply side (synthetic)
CREATE TABLE core.suppliers (
    supplier_id     INTEGER PRIMARY KEY,
    code            TEXT NOT NULL UNIQUE,
    name            TEXT NOT NULL,
    department_id   INTEGER NOT NULL REFERENCES core.departments(department_id),
    country         TEXT NOT NULL,
    region          TEXT NOT NULL,
    lat             DOUBLE PRECISION NOT NULL,
    lon             DOUBLE PRECISION NOT NULL,
    tier            SMALLINT NOT NULL CHECK (tier IN (1, 2)),
    status          TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'on_hold', 'inactive')),
    data_origin     TEXT NOT NULL DEFAULT 'synthetic' CHECK (data_origin IN ('real', 'synthetic', 'derived')),
    source_dataset  TEXT NOT NULL,
    load_id         BIGINT NOT NULL REFERENCES etl.load_runs(load_id),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ix_suppliers_department ON core.suppliers(department_id);

CREATE TABLE core.supplier_products (
    supplier_id         INTEGER NOT NULL REFERENCES core.suppliers(supplier_id),
    product_id          INTEGER NOT NULL REFERENCES core.products(product_id),
    unit_cost           NUMERIC(12, 2) NOT NULL CHECK (unit_cost > 0),
    lead_time_days      SMALLINT NOT NULL CHECK (lead_time_days > 0),
    moq                 INTEGER NOT NULL CHECK (moq > 0),
    capacity_per_month  INTEGER NOT NULL CHECK (capacity_per_month > 0),
    is_primary          BOOLEAN NOT NULL,
    contract_ref        TEXT NOT NULL,
    data_origin     TEXT NOT NULL DEFAULT 'synthetic' CHECK (data_origin IN ('real', 'synthetic', 'derived')),
    source_dataset  TEXT NOT NULL,
    load_id         BIGINT NOT NULL REFERENCES etl.load_runs(load_id),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (supplier_id, product_id),
    CONSTRAINT ck_moq_le_capacity CHECK (moq <= capacity_per_month)
);
CREATE INDEX ix_supplier_products_product ON core.supplier_products(product_id);
CREATE UNIQUE INDEX ux_supplier_products_one_primary ON core.supplier_products(product_id) WHERE is_primary;

CREATE TABLE core.warehouses (
    warehouse_id                INTEGER PRIMARY KEY,
    code                        TEXT NOT NULL UNIQUE,
    name                        TEXT NOT NULL,
    warehouse_type              TEXT NOT NULL CHECK (warehouse_type IN ('dc', 'warehouse')),
    market                      TEXT NOT NULL,
    city                        TEXT NOT NULL,
    country                     TEXT NOT NULL,
    lat                         DOUBLE PRECISION NOT NULL,
    lon                         DOUBLE PRECISION NOT NULL,
    capacity_units              INTEGER NOT NULL CHECK (capacity_units > 0),
    holding_cost_per_unit_week  NUMERIC(10, 4) NOT NULL CHECK (holding_cost_per_unit_week >= 0),
    data_origin     TEXT NOT NULL DEFAULT 'synthetic' CHECK (data_origin IN ('real', 'synthetic', 'derived')),
    source_dataset  TEXT NOT NULL,
    load_id         BIGINT NOT NULL REFERENCES etl.load_runs(load_id),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE core.warehouse_regions (
    order_region    TEXT PRIMARY KEY REFERENCES core.order_regions(order_region),
    warehouse_id    INTEGER NOT NULL REFERENCES core.warehouses(warehouse_id),
    data_origin     TEXT NOT NULL DEFAULT 'synthetic' CHECK (data_origin IN ('real', 'synthetic', 'derived')),
    source_dataset  TEXT NOT NULL,
    load_id         BIGINT NOT NULL REFERENCES etl.load_runs(load_id),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
COMMENT ON TABLE core.warehouse_regions IS 'Which warehouse serves each destination region (one serving warehouse per region).';

CREATE TABLE core.carriers (
    carrier_id      INTEGER PRIMARY KEY,
    code            TEXT NOT NULL UNIQUE,
    name            TEXT NOT NULL,
    data_origin     TEXT NOT NULL DEFAULT 'synthetic' CHECK (data_origin IN ('real', 'synthetic', 'derived')),
    source_dataset  TEXT NOT NULL,
    load_id         BIGINT NOT NULL REFERENCES etl.load_runs(load_id),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE core.carrier_modes (
    carrier_id      INTEGER NOT NULL REFERENCES core.carriers(carrier_id),
    mode            TEXT NOT NULL CHECK (mode IN ('Same Day', 'First Class', 'Second Class', 'Standard Class',
                                                  'ocean', 'air', 'road')),
    data_origin     TEXT NOT NULL DEFAULT 'synthetic' CHECK (data_origin IN ('real', 'synthetic', 'derived')),
    source_dataset  TEXT NOT NULL,
    load_id         BIGINT NOT NULL REFERENCES etl.load_runs(load_id),
    PRIMARY KEY (carrier_id, mode)
);

CREATE TABLE core.transportation_routes (
    route_id               INTEGER PRIMARY KEY,
    leg                    TEXT NOT NULL CHECK (leg IN ('inbound', 'transfer', 'outbound')),
    origin_supplier_id     INTEGER REFERENCES core.suppliers(supplier_id),
    origin_warehouse_id    INTEGER REFERENCES core.warehouses(warehouse_id),
    dest_warehouse_id      INTEGER REFERENCES core.warehouses(warehouse_id),
    dest_region            TEXT REFERENCES core.order_regions(order_region),
    carrier_id             INTEGER NOT NULL REFERENCES core.carriers(carrier_id),
    mode                   TEXT NOT NULL,
    distance_km            NUMERIC(10, 1) NOT NULL CHECK (distance_km >= 0),
    cost_per_unit          NUMERIC(10, 4) NOT NULL CHECK (cost_per_unit >= 0),
    transit_days           SMALLINT NOT NULL CHECK (transit_days >= 0),
    weekly_capacity_units  INTEGER NOT NULL CHECK (weekly_capacity_units > 0),
    is_active              BOOLEAN NOT NULL DEFAULT TRUE,
    data_origin     TEXT NOT NULL DEFAULT 'synthetic' CHECK (data_origin IN ('real', 'synthetic', 'derived')),
    source_dataset  TEXT NOT NULL,
    load_id         BIGINT NOT NULL REFERENCES etl.load_runs(load_id),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    FOREIGN KEY (carrier_id, mode) REFERENCES core.carrier_modes(carrier_id, mode),
    CONSTRAINT ck_route_one_origin CHECK (num_nonnulls(origin_supplier_id, origin_warehouse_id) = 1),
    CONSTRAINT ck_route_one_dest CHECK (num_nonnulls(dest_warehouse_id, dest_region) = 1),
    CONSTRAINT ck_route_leg_shape CHECK (
        (leg = 'inbound'  AND origin_supplier_id  IS NOT NULL AND dest_warehouse_id IS NOT NULL) OR
        (leg = 'transfer' AND origin_warehouse_id IS NOT NULL AND dest_warehouse_id IS NOT NULL) OR
        (leg = 'outbound' AND origin_warehouse_id IS NOT NULL AND dest_region       IS NOT NULL))
);
CREATE INDEX ix_routes_origin_wh ON core.transportation_routes(origin_warehouse_id);
CREATE INDEX ix_routes_origin_sup ON core.transportation_routes(origin_supplier_id);
CREATE INDEX ix_routes_dest_region ON core.transportation_routes(dest_region);
CREATE UNIQUE INDEX ux_routes_lane ON core.transportation_routes(
    leg, COALESCE(origin_supplier_id, -1), COALESCE(origin_warehouse_id, -1),
    COALESCE(dest_warehouse_id, -1), COALESCE(dest_region, ''), carrier_id, mode);

-- ========================================================================== core: shipments
CREATE TABLE core.shipments (
    shipment_id            INTEGER PRIMARY KEY,
    order_id               INTEGER NOT NULL UNIQUE REFERENCES core.orders(order_id),
    shipping_mode          TEXT NOT NULL CHECK (shipping_mode IN ('Same Day', 'First Class', 'Second Class', 'Standard Class')),
    promised_transit_days  SMALLINT NOT NULL CHECK (promised_transit_days >= 0),
    actual_transit_days    SMALLINT NOT NULL CHECK (actual_transit_days >= 0),
    promised_date          DATE NOT NULL,
    actual_date            DATE NOT NULL,
    source_shipping_ts     TIMESTAMP NOT NULL,
    delivery_status        TEXT NOT NULL CHECK (delivery_status IN ('Advance shipping', 'Late delivery',
                                                                    'Shipping on time', 'Shipping canceled')),
    is_cancelled           BOOLEAN NOT NULL,
    is_late                SMALLINT NOT NULL CHECK (is_late IN (0, 1)),
    -- links and costs below are synthetic assignments (see link_origin)
    warehouse_id           INTEGER REFERENCES core.warehouses(warehouse_id),
    carrier_id             INTEGER REFERENCES core.carriers(carrier_id),
    route_id               INTEGER REFERENCES core.transportation_routes(route_id),
    freight_cost           NUMERIC(12, 2) CHECK (freight_cost >= 0),
    link_origin            TEXT CHECK (link_origin IN ('synthetic')),
    data_origin     TEXT NOT NULL DEFAULT 'real' CHECK (data_origin IN ('real', 'synthetic', 'derived')),
    source_dataset  TEXT NOT NULL,
    load_id         BIGINT NOT NULL REFERENCES etl.load_runs(load_id),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT ck_late_definition CHECK (
        is_cancelled OR is_late = CASE WHEN actual_transit_days > promised_transit_days THEN 1 ELSE 0 END),
    CONSTRAINT ck_cancelled_not_late CHECK (NOT is_cancelled OR is_late = 0)
);
CREATE INDEX ix_shipments_warehouse ON core.shipments(warehouse_id);
CREATE INDEX ix_shipments_carrier ON core.shipments(carrier_id);
CREATE INDEX ix_shipments_route ON core.shipments(route_id);
CREATE INDEX ix_shipments_mode ON core.shipments(shipping_mode);
CREATE INDEX ix_shipments_promised ON core.shipments(promised_date);
COMMENT ON TABLE core.shipments IS 'One shipment per DataCo order (verified in Phase 2). Timing and status are real; warehouse, carrier, route and freight cost are synthetic links (link_origin).';
COMMENT ON COLUMN core.shipments.is_late IS 'Real label: actual_transit_days > promised_transit_days; 0 for cancelled shipments (source convention).';

CREATE TABLE core.shipment_events (
    event_id        BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    shipment_id     INTEGER NOT NULL REFERENCES core.shipments(shipment_id),
    event_type      TEXT NOT NULL CHECK (event_type IN ('created', 'dispatched', 'in_transit', 'delivered', 'cancelled')),
    event_ts        TIMESTAMP NOT NULL,
    location        TEXT,
    data_origin     TEXT NOT NULL DEFAULT 'synthetic' CHECK (data_origin IN ('real', 'synthetic', 'derived')),
    source_dataset  TEXT NOT NULL,
    load_id         BIGINT NOT NULL REFERENCES etl.load_runs(load_id),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (shipment_id, event_type)
);
CREATE INDEX ix_shipment_events_ts ON core.shipment_events(event_ts);

-- ========================================================================== core: demand, inventory, procurement
CREATE TABLE core.demand_history (
    product_id      INTEGER NOT NULL REFERENCES core.products(product_id),
    warehouse_id    INTEGER NOT NULL REFERENCES core.warehouses(warehouse_id),
    demand_date     DATE NOT NULL,
    units           INTEGER NOT NULL CHECK (units >= 0),
    order_lines     INTEGER NOT NULL CHECK (order_lines >= 0),
    data_origin     TEXT NOT NULL DEFAULT 'derived' CHECK (data_origin IN ('real', 'synthetic', 'derived')),
    source_dataset  TEXT NOT NULL,
    load_id         BIGINT NOT NULL REFERENCES etl.load_runs(load_id),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (product_id, warehouse_id, demand_date)
);
CREATE INDEX ix_demand_date ON core.demand_history(demand_date);
COMMENT ON TABLE core.demand_history IS 'Daily units ordered (cancelled orders excluded), derived from real order items; the warehouse is the synthetic serving warehouse of the destination region.';

CREATE TABLE core.inventory (
    warehouse_id    INTEGER NOT NULL REFERENCES core.warehouses(warehouse_id),
    product_id      INTEGER NOT NULL REFERENCES core.products(product_id),
    snapshot_date   DATE NOT NULL,
    on_hand         INTEGER NOT NULL CHECK (on_hand >= 0),
    on_order        INTEGER NOT NULL CHECK (on_order >= 0),
    demand_units    INTEGER NOT NULL CHECK (demand_units >= 0),
    receipts_units  INTEGER NOT NULL CHECK (receipts_units >= 0),
    shipped_units   INTEGER NOT NULL CHECK (shipped_units >= 0),
    stockout_units  INTEGER NOT NULL CHECK (stockout_units >= 0),
    data_origin     TEXT NOT NULL DEFAULT 'synthetic' CHECK (data_origin IN ('real', 'synthetic', 'derived')),
    source_dataset  TEXT NOT NULL,
    load_id         BIGINT NOT NULL REFERENCES etl.load_runs(load_id),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (warehouse_id, product_id, snapshot_date),
    CONSTRAINT ck_inventory_flow CHECK (shipped_units + stockout_units = demand_units)
);
CREATE INDEX ix_inventory_product ON core.inventory(product_id, snapshot_date);
COMMENT ON TABLE core.inventory IS 'Weekly end-of-week snapshot from an (s,S) simulation driven by real demand. Synthetic.';

CREATE TABLE core.purchase_orders (
    po_id           INTEGER PRIMARY KEY,
    supplier_id     INTEGER NOT NULL,
    product_id      INTEGER NOT NULL,
    warehouse_id    INTEGER NOT NULL REFERENCES core.warehouses(warehouse_id),
    qty             INTEGER NOT NULL CHECK (qty > 0),
    unit_price      NUMERIC(12, 2) NOT NULL CHECK (unit_price > 0),
    order_date      DATE NOT NULL,
    expected_date   DATE NOT NULL,
    received_date   DATE,
    received_qty    INTEGER CHECK (received_qty >= 0),
    defect_qty      INTEGER CHECK (defect_qty >= 0),
    status          TEXT NOT NULL CHECK (status IN ('open', 'received', 'partially_received', 'cancelled')),
    data_origin     TEXT NOT NULL DEFAULT 'synthetic' CHECK (data_origin IN ('real', 'synthetic', 'derived')),
    source_dataset  TEXT NOT NULL,
    load_id         BIGINT NOT NULL REFERENCES etl.load_runs(load_id),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    FOREIGN KEY (supplier_id, product_id) REFERENCES core.supplier_products(supplier_id, product_id),
    CONSTRAINT ck_po_dates CHECK (expected_date >= order_date AND (received_date IS NULL OR received_date >= order_date)),
    CONSTRAINT ck_po_received CHECK (received_qty IS NULL OR received_qty <= qty),
    CONSTRAINT ck_po_defects CHECK (defect_qty IS NULL OR defect_qty <= COALESCE(received_qty, 0))
);
CREATE INDEX ix_po_supplier ON core.purchase_orders(supplier_id, order_date);
CREATE INDEX ix_po_product ON core.purchase_orders(product_id);
CREATE INDEX ix_po_warehouse ON core.purchase_orders(warehouse_id);

-- ========================================================================== synthetic_truth
CREATE TABLE synthetic_truth.supplier_profiles (
    supplier_id            INTEGER PRIMARY KEY REFERENCES core.suppliers(supplier_id),
    late_prob              NUMERIC(6, 4) NOT NULL,
    mean_delay_days        NUMERIC(6, 2) NOT NULL,
    short_ship_prob        NUMERIC(6, 4) NOT NULL,
    defect_rate            NUMERIC(6, 4) NOT NULL,
    price_volatility       NUMERIC(6, 4) NOT NULL,
    deterioration_start    DATE,
    deterioration_end      DATE,
    deterioration_factor   NUMERIC(6, 2),
    load_id                BIGINT NOT NULL REFERENCES etl.load_runs(load_id)
);
COMMENT ON TABLE synthetic_truth.supplier_profiles IS 'Hidden generator parameters. Used only to evaluate Module C backtests; scoring code must never read this table.';

-- ========================================================================== analytics / ml / app
CREATE TABLE analytics.supplier_risk_scores (
    score_id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    supplier_id         INTEGER NOT NULL REFERENCES core.suppliers(supplier_id),
    as_of_date          DATE NOT NULL,
    reliability_score   NUMERIC(6, 2) CHECK (reliability_score BETWEEN 0 AND 100),
    risk_score          NUMERIC(6, 2) CHECK (risk_score BETWEEN 0 AND 100),
    risk_category       TEXT CHECK (risk_category IN ('low', 'medium', 'high', 'critical')),
    components          JSONB NOT NULL DEFAULT '{}'::jsonb,
    method_version      TEXT NOT NULL,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (supplier_id, as_of_date, method_version)
);

CREATE TABLE ml.model_registry (
    model_id        BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name            TEXT NOT NULL,
    version         TEXT NOT NULL,
    stage           TEXT NOT NULL CHECK (stage IN ('candidate', 'production', 'archived')),
    mlflow_run_id   TEXT,
    metrics         JSONB NOT NULL DEFAULT '{}'::jsonb,
    data_snapshot   TEXT,
    trained_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (name, version)
);
CREATE UNIQUE INDEX ux_model_one_production ON ml.model_registry(name) WHERE stage = 'production';

CREATE TABLE ml.risk_predictions (
    prediction_id    BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    shipment_id      INTEGER NOT NULL REFERENCES core.shipments(shipment_id),
    model_id         BIGINT NOT NULL REFERENCES ml.model_registry(model_id),
    predicted_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    probability      NUMERIC(6, 5) NOT NULL CHECK (probability BETWEEN 0 AND 1),
    predicted_class  SMALLINT NOT NULL CHECK (predicted_class IN (0, 1)),
    risk_band        TEXT NOT NULL CHECK (risk_band IN ('low', 'medium', 'high', 'critical')),
    top_features     JSONB NOT NULL DEFAULT '[]'::jsonb,
    batch_id         TEXT,
    UNIQUE (shipment_id, model_id, batch_id)
);
CREATE INDEX ix_predictions_shipment ON ml.risk_predictions(shipment_id);

CREATE TABLE ml.inventory_forecasts (
    forecast_id     BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    product_id      INTEGER NOT NULL REFERENCES core.products(product_id),
    warehouse_id    INTEGER REFERENCES core.warehouses(warehouse_id),
    model_id        BIGINT NOT NULL REFERENCES ml.model_registry(model_id),
    forecast_origin DATE NOT NULL,
    forecast_date   DATE NOT NULL,
    horizon_days    SMALLINT NOT NULL CHECK (horizon_days > 0),
    yhat            NUMERIC(12, 3) NOT NULL,
    yhat_lower      NUMERIC(12, 3),
    yhat_upper      NUMERIC(12, 3),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ix_forecasts_product ON ml.inventory_forecasts(product_id, forecast_date);

CREATE TABLE app.users (
    user_id         BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    email           TEXT NOT NULL UNIQUE,
    password_hash   TEXT NOT NULL,
    role            TEXT NOT NULL CHECK (role IN ('executive', 'logistics_manager', 'procurement_manager',
                                                  'inventory_planner', 'analyst', 'data_scientist', 'admin')),
    is_active       BOOLEAN NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE app.alerts (
    alert_id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    alert_type          TEXT NOT NULL,
    severity            TEXT NOT NULL CHECK (severity IN ('low', 'medium', 'high', 'critical')),
    fingerprint         TEXT NOT NULL,
    entity_type         TEXT NOT NULL,
    entity_id           TEXT NOT NULL,
    evidence            JSONB NOT NULL DEFAULT '{}'::jsonb,
    recommended_action  TEXT,
    status              TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'acknowledged', 'resolved')),
    created_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    acknowledged_by     BIGINT REFERENCES app.users(user_id),
    acknowledged_at     TIMESTAMPTZ,
    resolved_at         TIMESTAMPTZ
);
CREATE UNIQUE INDEX ux_alerts_open_fingerprint ON app.alerts(fingerprint) WHERE status <> 'resolved';
CREATE INDEX ix_alerts_status ON app.alerts(status, severity);

CREATE TABLE app.scenario_simulations (
    scenario_id     BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name            TEXT NOT NULL,
    scenario_type   TEXT NOT NULL,
    parameters      JSONB NOT NULL,
    results         JSONB,
    created_by      BIGINT REFERENCES app.users(user_id),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE app.audit_logs (
    audit_id        BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id         BIGINT REFERENCES app.users(user_id),
    action          TEXT NOT NULL,
    entity_type     TEXT,
    entity_id       TEXT,
    details         JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ix_audit_created ON app.audit_logs(created_at);
