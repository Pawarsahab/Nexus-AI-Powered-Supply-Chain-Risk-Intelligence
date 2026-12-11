"""Monitoring results, token and cost columns, read-only role grants (Phase 15).

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-11
"""
from pathlib import Path

from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

SQL = Path(__file__).resolve().parents[2] / "app" / "database" / "sql" / "0010_monitoring.sql"


def upgrade() -> None:
    op.execute(SQL.read_text(encoding="utf-8"))


def downgrade() -> None:
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'nexus_readonly') THEN
                REVOKE SELECT ON rag.documents, rag.chunks FROM nexus_readonly;
                REVOKE USAGE ON SCHEMA rag FROM nexus_readonly;
            END IF;
        END
        $$;
        ALTER TABLE rag.queries DROP COLUMN IF EXISTS prompt_tokens, DROP COLUMN IF EXISTS completion_tokens,
                                DROP COLUMN IF EXISTS est_cost_usd, DROP COLUMN IF EXISTS source;
        ALTER TABLE app.agent_traces DROP COLUMN IF EXISTS prompt_tokens, DROP COLUMN IF EXISTS completion_tokens,
                                     DROP COLUMN IF EXISTS est_cost_usd, DROP COLUMN IF EXISTS llm_errors,
                                     DROP COLUMN IF EXISTS budget_exceeded, DROP COLUMN IF EXISTS source;
        DROP TABLE IF EXISTS ml.monitoring_decisions;
        DROP TABLE IF EXISTS ml.monitoring_results;
    """)
