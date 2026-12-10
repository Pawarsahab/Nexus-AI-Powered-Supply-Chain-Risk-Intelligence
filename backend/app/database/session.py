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


@lru_cache
def get_api_engine(kind: str = "read") -> Engine:
    """Engines for the API (Phase 13), one per request kind, each with its own statement timeout
    (NFR-SEC-5). 'read' sessions are read-only at the database level, so a read endpoint cannot write
    even if its code were wrong."""
    import yaml

    from backend.app.core.config import ROOT

    timeouts = yaml.safe_load((ROOT / "configs" / "api.yaml").read_text(encoding="utf-8"))["statement_timeout_ms"]
    opts = f"-c statement_timeout={int(timeouts[kind])}"
    if kind == "read":
        opts += " -c default_transaction_read_only=on"
    return create_engine(get_settings().database_url, pool_pre_ping=True, pool_size=5, max_overflow=10,
                         connect_args={"options": opts})
