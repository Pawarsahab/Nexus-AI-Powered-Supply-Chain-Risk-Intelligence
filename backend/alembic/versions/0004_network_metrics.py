"""Network node metrics (Phase 8).

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-08
"""
from pathlib import Path

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

SQL = Path(__file__).resolve().parents[2] / "app" / "database" / "sql" / "0004_network_metrics.sql"


def upgrade() -> None:
    op.execute(SQL.read_text(encoding="utf-8"))


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS analytics.network_node_metrics")
