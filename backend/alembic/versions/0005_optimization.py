"""Optimisation runs and recommendations (Phase 9).

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-09
"""
from pathlib import Path

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

SQL = Path(__file__).resolve().parents[2] / "app" / "database" / "sql" / "0005_optimization.sql"


def upgrade() -> None:
    op.execute(SQL.read_text(encoding="utf-8"))


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS analytics.optimization_recommendations")
    op.execute("DROP TABLE IF EXISTS analytics.optimization_runs")
