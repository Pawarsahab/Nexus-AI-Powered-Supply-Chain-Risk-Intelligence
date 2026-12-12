-- Phase 16: rights for the API's own database login, and a record of every background job.
--
-- Until now the API connected as the owner of the database. nexus_app is a role with only the rights the API uses:
-- it reads the business data and writes only to the tables its endpoints change. It cannot change or delete the audit
-- log, cannot change orders, shipments or model records, and cannot create or drop anything. It has no login itself;
-- scripts/setup_system.py creates the login (nexus_api) and puts it in this role.

CREATE TABLE IF NOT EXISTS app.job_runs (
    run_id       bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    job          text        NOT NULL,
    status       text        NOT NULL CHECK (status IN ('running', 'succeeded', 'failed')),
    started_at   timestamptz NOT NULL DEFAULT now(),
    finished_at  timestamptz,
    detail       text
);
CREATE INDEX IF NOT EXISTS ix_job_runs_job ON app.job_runs (job, started_at DESC);
COMMENT ON TABLE app.job_runs IS 'One row per run of a setup step (setup:...) or a scheduled job.';

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'nexus_app') THEN
        CREATE ROLE nexus_app NOLOGIN;
    END IF;
END
$$;

GRANT USAGE ON SCHEMA core, analytics, ml, app, rag TO nexus_app;
GRANT SELECT ON ALL TABLES IN SCHEMA core, analytics, ml, app, rag TO nexus_app;
GRANT SELECT ON public.alembic_version TO nexus_app;          -- the health check reports the schema version
GRANT INSERT ON app.users, app.refresh_tokens, app.audit_logs, app.alerts, app.alert_events, app.alert_runs, app.alert_settings,
                app.approval_requests, app.scenario_simulations, app.agent_traces, rag.queries TO nexus_app;
GRANT UPDATE ON app.users, app.refresh_tokens, app.alerts, app.alert_runs, app.alert_settings, app.approval_requests,
                analytics.optimization_recommendations TO nexus_app;
GRANT DELETE ON app.alert_settings TO nexus_app;
