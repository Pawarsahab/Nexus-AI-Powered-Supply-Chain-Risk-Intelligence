"""Application settings read from environment variables (.env in development).

Secrets are never hard-coded (NFR-SEC-6); .env is git-ignored and .env.example documents the keys.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[3]
load_dotenv(ROOT / ".env")


@dataclass(frozen=True)
class Settings:
    postgres_host: str
    postgres_port: int
    postgres_db: str
    postgres_user: str
    postgres_password: str
    synthetic_seed: int
    statement_timeout_ms: int

    @property
    def database_url(self) -> str:
        # a password may hold characters that mean something in a URL
        return (f"postgresql+psycopg://{quote(self.postgres_user, safe='')}:{quote(self.postgres_password, safe='')}"
                f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}")


@lru_cache
def get_settings() -> Settings:
    password = os.getenv("POSTGRES_PASSWORD")
    if not password:
        raise RuntimeError("POSTGRES_PASSWORD is not set; copy .env.example to .env and fill it in")
    return Settings(
        postgres_host=os.getenv("POSTGRES_HOST", "127.0.0.1"),
        postgres_port=int(os.getenv("POSTGRES_PORT", "5433")),
        postgres_db=os.getenv("POSTGRES_DB", "nexus"),
        postgres_user=os.getenv("POSTGRES_USER", "nexus"),
        postgres_password=password,
        synthetic_seed=int(os.getenv("NEXUS_SYNTHETIC_SEED", "42")),
        statement_timeout_ms=int(os.getenv("NEXUS_STATEMENT_TIMEOUT_MS", "300000")),
    )
