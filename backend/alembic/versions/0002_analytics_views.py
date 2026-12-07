"""Analytics base views and read-only grants.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-07
"""
from pathlib import Path

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

SQL = Path(__file__).resolve().parents[2] / "app" / "database" / "sql" / "0002_analytics_views.sql"
VIEWS = ["v_inventory_latest", "v_supplier_po_performance", "v_kpi_monthly", "v_shipments", "v_order_value"]


def upgrade() -> None:
    op.execute(SQL.read_text(encoding="utf-8"))


def downgrade() -> None:
    for view in VIEWS:
        op.execute(f"DROP VIEW IF EXISTS analytics.{view}")
