"""API authentication: refresh tokens and login bookkeeping (Phase 13).

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-10
"""
from pathlib import Path

from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

SQL = Path(__file__).resolve().parents[2] / "app" / "database" / "sql" / "0009_api_auth.sql"


def upgrade() -> None:
    op.execute(SQL.read_text(encoding="utf-8"))


def downgrade() -> None:
    op.execute("""
        DROP INDEX IF EXISTS app.ix_audit_action;
        DROP INDEX IF EXISTS app.ix_audit_user;
        DROP TABLE IF EXISTS app.refresh_tokens;
        ALTER TABLE app.users DROP CONSTRAINT IF EXISTS ck_users_email,
                              DROP COLUMN IF EXISTS full_name, DROP COLUMN IF EXISTS last_login_at,
                              DROP COLUMN IF EXISTS failed_logins, DROP COLUMN IF EXISTS locked_until,
                              DROP COLUMN IF EXISTS password_changed_at;
    """)
