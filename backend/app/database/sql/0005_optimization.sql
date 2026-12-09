-- Phase 9: optimisation runs and recommendations (Module F, FR-F-4 to FR-F-7). Plans are computed on
-- synthetic suppliers, lanes and inventory and real demand. A recommendation is a proposal until an
-- authorised user approves it (FR-F-7); every decision is written to app.audit_logs.

CREATE TABLE analytics.optimization_runs (
    run_id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    model           TEXT NOT NULL CHECK (model IN ('procurement', 'transfers', 'routing')),
    scenario        TEXT NOT NULL,
    purpose         TEXT NOT NULL CHECK (purpose IN ('replan', 'live', 'scenario')),
    as_of_date      DATE NOT NULL,
    window_start    DATE,
    window_end      DATE,
    solver          TEXT NOT NULL,
    status          TEXT NOT NULL,
    objective       NUMERIC(16, 4),
    mip_gap         NUMERIC(10, 6),
    solve_seconds   NUMERIC(10, 3),
    verified        BOOLEAN NOT NULL DEFAULT FALSE,
    violations      JSONB NOT NULL DEFAULT '[]'::jsonb,
    baseline        JSONB,
    optimized       JSONB,
    diagnosis       JSONB,
    parameters      JSONB NOT NULL DEFAULT '{}'::jsonb,
    method_version  TEXT NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX ix_optimization_runs_model ON analytics.optimization_runs (model, purpose, created_at DESC);

CREATE TABLE analytics.optimization_recommendations (
    rec_id             BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id             BIGINT NOT NULL REFERENCES analytics.optimization_runs (run_id) ON DELETE CASCADE,
    rec_type           TEXT NOT NULL CHECK (rec_type IN ('purchase_order', 'transfer', 'route')),
    product_id         INTEGER NOT NULL REFERENCES core.products (product_id),
    supplier_id        INTEGER REFERENCES core.suppliers (supplier_id),
    from_warehouse_id  INTEGER REFERENCES core.warehouses (warehouse_id),
    to_warehouse_id    INTEGER REFERENCES core.warehouses (warehouse_id),
    route_id           INTEGER REFERENCES core.transportation_routes (route_id),
    units              INTEGER NOT NULL CHECK (units > 0),
    est_cost           NUMERIC(14, 2),
    detail             JSONB NOT NULL DEFAULT '{}'::jsonb,
    status             TEXT NOT NULL DEFAULT 'proposed'
                       CHECK (status IN ('proposed', 'approved', 'rejected', 'superseded')),
    decided_by         BIGINT REFERENCES app.users (user_id),
    decided_at         TIMESTAMPTZ,
    decision_note      TEXT,
    created_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK ((status IN ('proposed', 'superseded')) = (decided_by IS NULL))
);
CREATE INDEX ix_optimization_recs_status ON analytics.optimization_recommendations (status, rec_type);

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'nexus_readonly') THEN
        GRANT SELECT ON analytics.optimization_runs, analytics.optimization_recommendations TO nexus_readonly;
    END IF;
END
$$;
