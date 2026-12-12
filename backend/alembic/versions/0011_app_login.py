"""Role for the API's own database login; record of background jobs (Phase 16).

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-12
"""
from pathlib import Path

from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

SQL = Path(__file__).resolve().parents[2] / "app" / "database" / "sql" / "0011_app_login.sql"


def upgrade() -> None:
    op.execute(SQL.read_text(encoding="utf-8"))


def downgrade() -> None:
    # A role belongs to the whole server, and another database may use it, so only its rights here are taken back.
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'nexus_app') THEN
                REVOKE ALL ON ALL TABLES IN SCHEMA core, analytics, ml, app, rag FROM nexus_app;
                REVOKE ALL ON public.alembic_version FROM nexus_app;
                REVOKE USAGE ON SCHEMA core, analytics, ml, app, rag FROM nexus_app;
            END IF;
        END
        $$;
        DROP TABLE IF EXISTS app.job_runs;
    """)
