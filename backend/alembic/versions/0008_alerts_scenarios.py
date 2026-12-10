"""Alert engine and scenario simulation (Phase 12).

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-10
"""
from pathlib import Path

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

SQL = Path(__file__).resolve().parents[2] / "app" / "database" / "sql" / "0008_alerts_scenarios.sql"


def upgrade() -> None:
    op.execute(SQL.read_text(encoding="utf-8"))


def downgrade() -> None:
    op.execute("""
        DROP TABLE IF EXISTS app.alert_settings;
        DROP TABLE IF EXISTS app.alert_runs;
        DROP TABLE IF EXISTS app.alert_events;
        DROP INDEX IF EXISTS app.ix_alerts_priority;
        ALTER TABLE app.alerts DROP CONSTRAINT IF EXISTS ck_alerts_type,
                               DROP CONSTRAINT IF EXISTS ck_alerts_ack,
                               DROP CONSTRAINT IF EXISTS ck_alerts_resolved,
                               DROP COLUMN IF EXISTS title, DROP COLUMN IF EXISTS as_of_date,
                               DROP COLUMN IF EXISTS priority, DROP COLUMN IF EXISTS occurrences, DROP COLUMN IF EXISTS missed_runs,
                               DROP COLUMN IF EXISTS last_seen_at, DROP COLUMN IF EXISTS resolved_by,
                               DROP COLUMN IF EXISTS resolution_note, DROP COLUMN IF EXISTS rule_version;
        DROP INDEX IF EXISTS app.ix_scenarios_hash;
        ALTER TABLE app.scenario_simulations DROP COLUMN IF EXISTS params_hash,
                                             DROP COLUMN IF EXISTS method_version, DROP COLUMN IF EXISTS status,
                                             DROP COLUMN IF EXISTS runtime_s;
        DELETE FROM app.approval_requests WHERE action_type IN ('review_scenario_plan', 'review_alert');
        ALTER TABLE app.approval_requests DROP COLUMN IF EXISTS decision_note, DROP COLUMN IF EXISTS requested_by,
                                          DROP CONSTRAINT IF EXISTS approval_requests_action_type_check;
        ALTER TABLE app.approval_requests ADD CONSTRAINT approval_requests_action_type_check CHECK (action_type IN (
            'review_purchase_proposals', 'review_transfer_proposals', 'review_supplier', 'review_inventory',
            'review_route', 'other'));
    """)
