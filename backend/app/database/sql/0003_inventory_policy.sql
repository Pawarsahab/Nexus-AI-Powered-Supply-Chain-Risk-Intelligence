-- Phase 7: inventory policy and redistribution candidates (Module E, FR-E-6 to FR-E-8). Derived from
-- real demand forecasts and synthetic inventory, lead times and routes.

CREATE TABLE analytics.inventory_policy (
    policy_id             BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    product_id            INTEGER NOT NULL REFERENCES core.products(product_id),
    warehouse_id          INTEGER NOT NULL REFERENCES core.warehouses(warehouse_id),
    as_of_date            DATE NOT NULL,
    segment               TEXT NOT NULL CHECK (segment IN ('high_volume', 'long_tail', 'insufficient_history')),
    model_name            TEXT NOT NULL,
    model_id              BIGINT REFERENCES ml.model_registry(model_id),
    protection_weeks      SMALLINT NOT NULL CHECK (protection_weeks > 0),
    demand_share          NUMERIC(6, 4) NOT NULL CHECK (demand_share BETWEEN 0 AND 1),
    expected_lt_demand    NUMERIC(12, 3) NOT NULL CHECK (expected_lt_demand >= 0),
    sigma_lt_demand       NUMERIC(12, 3) NOT NULL CHECK (sigma_lt_demand >= 0),
    service_level         NUMERIC(5, 4) NOT NULL,
    safety_stock          NUMERIC(12, 3) NOT NULL CHECK (safety_stock >= 0),
    reorder_point         NUMERIC(12, 3) NOT NULL CHECK (reorder_point >= 0),
    on_hand               INTEGER NOT NULL CHECK (on_hand >= 0),
    on_order              INTEGER NOT NULL CHECK (on_order >= 0),
    stockout_probability  NUMERIC(6, 5) CHECK (stockout_probability BETWEEN 0 AND 1),
    days_of_supply        NUMERIC(10, 1),
    action                TEXT NOT NULL CHECK (action IN ('reorder', 'ok', 'not_served')),
    components            JSONB NOT NULL DEFAULT '{}'::jsonb,
    method_version        TEXT NOT NULL,
    created_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (product_id, warehouse_id, as_of_date, method_version)
);
CREATE INDEX ix_inventory_policy_asof ON analytics.inventory_policy(as_of_date);

CREATE TABLE analytics.redistribution_candidates (
    candidate_id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    as_of_date            DATE NOT NULL,
    product_id            INTEGER NOT NULL REFERENCES core.products(product_id),
    from_warehouse_id     INTEGER NOT NULL REFERENCES core.warehouses(warehouse_id),
    to_warehouse_id       INTEGER NOT NULL REFERENCES core.warehouses(warehouse_id),
    units                 INTEGER NOT NULL CHECK (units > 0),
    route_id              INTEGER REFERENCES core.transportation_routes(route_id),
    transit_days          SMALLINT,
    est_cost              NUMERIC(12, 2),
    faster_than_supplier  BOOLEAN,
    method_version        TEXT NOT NULL,
    created_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (from_warehouse_id <> to_warehouse_id)
);

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'nexus_readonly') THEN
        GRANT SELECT ON analytics.inventory_policy, analytics.redistribution_candidates TO nexus_readonly;
    END IF;
END
$$;
