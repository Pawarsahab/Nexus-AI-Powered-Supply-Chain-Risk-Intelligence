"""Agent traces and approval requests (Phase 11).

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-09
"""
from pathlib import Path

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

SQL = Path(__file__).resolve().parents[2] / "app" / "database" / "sql" / "0007_agents.sql"


def upgrade() -> None:
    op.execute(SQL.read_text(encoding="utf-8"))


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS app.approval_requests; DROP TABLE IF EXISTS app.agent_traces")
