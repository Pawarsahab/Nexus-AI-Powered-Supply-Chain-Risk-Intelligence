-- Phase 15: monitoring (FR-B-10, NFR-OBS-2, NFR-OBS-3, NFR-COST-1) and the read-only role for agents (NFR-SEC-3).

-- 1. One row per model, check and period. Re-running a check replaces its row (NFR-REL-3).
CREATE TABLE ml.monitoring_results (
    result_id       BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    model_name      TEXT NOT NULL,
    model_version   TEXT NOT NULL,
    check_type      TEXT NOT NULL CHECK (check_type IN ('data_drift', 'performance', 'forecast_accuracy', 'score_validity')),
    period_start    DATE NOT NULL,
    period_end      DATE NOT NULL,
    n               INTEGER NOT NULL CHECK (n >= 0),
    status          TEXT NOT NULL CHECK (status IN ('ok', 'watch', 'act', 'insufficient_data')),
    reasons         JSONB NOT NULL DEFAULT '[]'::jsonb,
    metrics         JSONB NOT NULL DEFAULT '{}'::jsonb,
    policy_version  TEXT NOT NULL,
    data_origin     TEXT NOT NULL DEFAULT 'derived' CHECK (data_origin = 'derived'),
    checked_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT ck_monitoring_period CHECK (period_end > period_start),
    CONSTRAINT ux_monitoring_period UNIQUE (model_name, model_version, check_type, period_start)
);
CREATE INDEX ix_monitoring_model ON ml.monitoring_results (model_name, check_type, period_start);

-- 2. What the policy concluded for each model at each run.
CREATE TABLE ml.monitoring_decisions (
    decision_id     BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    model_name      TEXT NOT NULL,
    model_version   TEXT NOT NULL,
    as_of           DATE NOT NULL,
    decision        TEXT NOT NULL CHECK (decision IN ('keep', 'investigate', 'retrain', 'stop_using')),
    reasons         JSONB NOT NULL DEFAULT '[]'::jsonb,
    evidence        JSONB NOT NULL DEFAULT '{}'::jsonb,
    policy_version  TEXT NOT NULL,
    decided_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT ux_monitoring_decision UNIQUE (model_name, model_version, as_of)
);

-- 3. Tokens, cost and where the question came from. Rows written before this migration cannot be told
--    apart any more (people, tests and evaluation runs), so they are marked 'unlabelled'.
ALTER TABLE app.agent_traces
    ADD COLUMN prompt_tokens     INTEGER CHECK (prompt_tokens >= 0),
    ADD COLUMN completion_tokens INTEGER CHECK (completion_tokens >= 0),
    ADD COLUMN est_cost_usd      NUMERIC(12, 6) CHECK (est_cost_usd >= 0),
    ADD COLUMN llm_errors        INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN budget_exceeded   BOOLEAN NOT NULL DEFAULT false,
    ADD COLUMN source            TEXT NOT NULL DEFAULT 'unlabelled'
        CHECK (source IN ('user', 'evaluation', 'test', 'unlabelled'));
ALTER TABLE app.agent_traces ALTER COLUMN source SET DEFAULT 'user';

ALTER TABLE rag.queries
    ADD COLUMN prompt_tokens     INTEGER CHECK (prompt_tokens >= 0),
    ADD COLUMN completion_tokens INTEGER CHECK (completion_tokens >= 0),
    ADD COLUMN est_cost_usd      NUMERIC(12, 6) CHECK (est_cost_usd >= 0),
    ADD COLUMN source            TEXT NOT NULL DEFAULT 'unlabelled'
        CHECK (source IN ('user', 'agent', 'evaluation', 'test', 'unlabelled'));
ALTER TABLE rag.queries ALTER COLUMN source SET DEFAULT 'user';

-- 4. The agents' tools now connect as nexus_readonly. It could read everything they need except the document
--    library. It still cannot read users, tokens, the audit log, traces, approvals or the synthetic truth.
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'nexus_readonly') THEN
        GRANT USAGE ON SCHEMA rag TO nexus_readonly;
        GRANT SELECT ON rag.documents, rag.chunks TO nexus_readonly;
        GRANT SELECT ON ml.monitoring_results, ml.monitoring_decisions TO nexus_readonly;
    END IF;
END
$$;
