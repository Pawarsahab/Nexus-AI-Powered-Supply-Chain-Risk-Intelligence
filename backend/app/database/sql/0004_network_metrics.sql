-- Phase 8: per-node network metrics and disruption impact (Module D, FR-D-4, FR-D-6). Synthetic network,
-- volumes from real orders (outbound) and synthetic purchase orders (inbound).

CREATE TABLE analytics.network_node_metrics (
    metric_id             BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    as_of_date            DATE NOT NULL,
    node_key              TEXT NOT NULL,
    node_type             TEXT NOT NULL CHECK (node_type IN ('supplier', 'warehouse', 'dc', 'region', 'carrier')),
    label                 TEXT NOT NULL,
    in_degree             INTEGER,
    out_degree            INTEGER,
    betweenness           NUMERIC(10, 6),
    pagerank              NUMERIC(10, 6),
    is_articulation_point BOOLEAN NOT NULL DEFAULT FALSE,
    units_lost            INTEGER,
    share_units_lost      NUMERIC(8, 6),
    value_lost            NUMERIC(14, 2),
    regions_cut           INTEGER,
    customers_cut         INTEGER,
    products_affected     INTEGER,
    criticality           TEXT CHECK (criticality IN ('none', 'low', 'medium', 'high', 'critical')),
    risk_score            NUMERIC(8, 4),
    risk_label            TEXT,
    components            JSONB NOT NULL DEFAULT '{}'::jsonb,
    method_version        TEXT NOT NULL,
    created_at            TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (node_key, as_of_date, method_version)
);

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'nexus_readonly') THEN
        GRANT SELECT ON analytics.network_node_metrics TO nexus_readonly;
    END IF;
END
$$;
