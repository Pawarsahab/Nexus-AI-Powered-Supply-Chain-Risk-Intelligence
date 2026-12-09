"""Document library for RAG (Phase 10).

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-09
"""
from pathlib import Path

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

SQL = Path(__file__).resolve().parents[2] / "app" / "database" / "sql" / "0006_rag.sql"


def upgrade() -> None:
    op.execute(SQL.read_text(encoding="utf-8"))


def downgrade() -> None:
    op.execute("DROP SCHEMA IF EXISTS rag CASCADE")
