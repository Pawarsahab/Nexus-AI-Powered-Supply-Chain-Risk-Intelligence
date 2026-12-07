"""SQLAlchemy engine factory. All SQL goes through parameterised statements (NFR-SEC-3)."""

from __future__ import annotations

from functools import lru_cache

from sqlalchemy import Engine, create_engine

from backend.app.core.config import get_settings


@lru_cache
def get_engine() -> Engine:
    s = get_settings()
    return create_engine(
        s.database_url,
        pool_pre_ping=True,
        connect_args={"options": f"-c statement_timeout={s.statement_timeout_ms}"},
    )
