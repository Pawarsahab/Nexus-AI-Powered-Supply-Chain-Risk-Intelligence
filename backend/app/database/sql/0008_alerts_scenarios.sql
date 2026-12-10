-- Phase 12: alert engine and scenario simulation (Modules H and I).
--
-- app.alerts gains what FR-H-2 / FR-H-3 need beyond the Phase 2 table: a title, the as-of date the
-- rule ran at, a priority, how often the same unresolved condition was seen again (deduplication
-- updates the open row instead of inserting), who resolved it and why, and the rule version.
-- app.alert_events is the alert's own history (created, updated, escalated, acknowledged, resolved,
-- auto_resolved, reopened); user actions are also written to app.audit_logs (FR-H-5).
-- app.alert_settings holds admin overrides of the thresholds in configs/alerts.yaml (FR-H-4).

ALTER TABLE app.alerts
    ADD COLUMN IF NOT EXISTS title            TEXT,
    ADD COLUMN IF NOT EXISTS as_of_date       DATE,
    ADD COLUMN IF NOT EXISTS priority         NUMERIC(5,2),
    ADD COLUMN IF NOT EXISTS occurrences      INTEGER NOT NULL DEFAULT 1,
    ADD COLUMN IF NOT EXISTS missed_runs      INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS last_seen_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    ADD COLUMN IF NOT EXISTS resolved_by      BIGINT REFERENCES app.users(user_id),
    ADD COLUMN IF NOT EXISTS resolution_note  TEXT,
    ADD COLUMN IF NOT EXISTS rule_version     TEXT;

ALTER TABLE app.alerts DROP CONSTRAINT IF EXISTS ck_alerts_type;
ALTER TABLE app.alerts ADD CONSTRAINT ck_alerts_type CHECK (alert_type IN (
    'shipment_delay', 'supplier_deterioration', 'demand_spike', 'stockout_risk',
    'warehouse_capacity', 'route_disruption', 'supplier_concentration'));
ALTER TABLE app.alerts DROP CONSTRAINT IF EXISTS ck_alerts_ack;
ALTER TABLE app.alerts ADD CONSTRAINT ck_alerts_ack CHECK ((acknowledged_by IS NULL) = (acknowledged_at IS NULL));
ALTER TABLE app.alerts DROP CONSTRAINT IF EXISTS ck_alerts_resolved;
ALTER TABLE app.alerts ADD CONSTRAINT ck_alerts_resolved CHECK ((status = 'resolved') = (resolved_at IS NOT NULL));
CREATE INDEX IF NOT EXISTS ix_alerts_priority ON app.alerts (priority DESC) WHERE status <> 'resolved';

CREATE TABLE IF NOT EXISTS app.alert_events (
    event_id    BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    alert_id    BIGINT NOT NULL REFERENCES app.alerts(alert_id) ON DELETE CASCADE,
    event       TEXT NOT NULL CHECK (event IN ('created', 'updated', 'escalated', 'deescalated', 'acknowledged',
                                               'resolved', 'auto_resolved', 'reopened')),
    user_id     BIGINT REFERENCES app.users(user_id),
    details     JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_alert_events_alert ON app.alert_events (alert_id, created_at);

-- one row per engine run: the as-of date, the rules evaluated, the thresholds used and the counts. A rule
-- that failed is listed in errors and its open alerts are left untouched.
CREATE TABLE IF NOT EXISTS app.alert_runs (
    run_id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    as_of_date      DATE NOT NULL,
    rules           TEXT[] NOT NULL,
    thresholds      JSONB NOT NULL,
    counts          JSONB NOT NULL,
    errors          JSONB NOT NULL DEFAULT '{}'::jsonb,
    method_version  TEXT NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_alert_runs_asof ON app.alert_runs (as_of_date);

CREATE TABLE IF NOT EXISTS app.alert_settings (
    rule        TEXT NOT NULL,
    key         TEXT NOT NULL,
    value       NUMERIC NOT NULL,
    updated_by  BIGINT NOT NULL REFERENCES app.users(user_id),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (rule, key)
);

-- scenario runs: who asked, a hash of the parameters (identical requests reuse the stored result),
-- and the method version
ALTER TABLE app.scenario_simulations
    ADD COLUMN IF NOT EXISTS params_hash     TEXT,
    ADD COLUMN IF NOT EXISTS method_version  TEXT,
    ADD COLUMN IF NOT EXISTS status          TEXT,
    ADD COLUMN IF NOT EXISTS runtime_s       NUMERIC(8,2);
CREATE INDEX IF NOT EXISTS ix_scenarios_hash ON app.scenario_simulations (params_hash);

-- a re-optimised scenario plan can be sent for human review
ALTER TABLE app.approval_requests DROP CONSTRAINT IF EXISTS approval_requests_action_type_check;
ALTER TABLE app.approval_requests ADD CONSTRAINT approval_requests_action_type_check CHECK (action_type IN (
    'review_purchase_proposals', 'review_transfer_proposals', 'review_supplier', 'review_inventory',
    'review_route', 'review_scenario_plan', 'review_alert', 'other'));
ALTER TABLE app.approval_requests ADD COLUMN IF NOT EXISTS decision_note TEXT,
                                  ADD COLUMN IF NOT EXISTS requested_by BIGINT REFERENCES app.users(user_id);
