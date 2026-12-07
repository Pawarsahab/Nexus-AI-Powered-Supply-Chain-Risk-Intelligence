"""Initial NEXUS schema: raw, staging, core, analytics, ml, app, etl, synthetic_truth.

Revision ID: 0001
Revises:
Create Date: 2026-12-07
"""
from pathlib import Path

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

SQL = Path(__file__).resolve().parents[2] / "app" / "database" / "sql" / "0001_schema.sql"
SCHEMAS = ["app", "ml", "analytics", "synthetic_truth", "core", "staging", "raw", "etl"]


def upgrade() -> None:
    op.execute(SQL.read_text(encoding="utf-8"))


def downgrade() -> None:
    for schema in SCHEMAS:
        op.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")
