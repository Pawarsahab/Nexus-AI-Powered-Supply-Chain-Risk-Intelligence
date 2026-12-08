"""Inventory policy and redistribution candidates (Phase 7).

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-08
"""
from pathlib import Path

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

SQL = Path(__file__).resolve().parents[2] / "app" / "database" / "sql" / "0003_inventory_policy.sql"


def upgrade() -> None:
    op.execute(SQL.read_text(encoding="utf-8"))


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS analytics.redistribution_candidates")
    op.execute("DROP TABLE IF EXISTS analytics.inventory_policy")
