"""API settings: configs/api.yaml plus secrets and overrides from the environment (NFR-SEC-6)."""

from __future__ import annotations

import logging
import os
import secrets
from dataclasses import dataclass
from functools import lru_cache

import yaml

from backend.app.core.config import ROOT

log = logging.getLogger("nexus.api")


@dataclass(frozen=True)
class ApiSettings:
    cfg: dict
    jwt_secret: str
    jwt_secret_ephemeral: bool
    environment: str
    cors_origins: tuple[str, ...]

    def __getitem__(self, k):
        return self.cfg[k]


def load_api_config() -> dict:
    return yaml.safe_load((ROOT / "configs" / "api.yaml").read_text(encoding="utf-8"))


@lru_cache
def get_api_settings() -> ApiSettings:
    cfg = load_api_config()
    env = os.getenv("NEXUS_ENV", "development").lower()
    secret = os.getenv("NEXUS_JWT_SECRET", "")
    ephemeral = False
    if len(secret) < 32:
        if env == "production":
            raise RuntimeError("NEXUS_JWT_SECRET must be set (at least 32 characters) when NEXUS_ENV=production")
        # Development only: a random key for this process. Tokens stop working when the server restarts.
        secret, ephemeral = secrets.token_urlsafe(48), True
        log.warning("NEXUS_JWT_SECRET is not set; using a random key for this process (development only)")
    origins = os.getenv("NEXUS_CORS_ORIGINS")
    cors = tuple(o.strip() for o in origins.split(",") if o.strip()) if origins else tuple(cfg["cors_origins"])
    return ApiSettings(cfg, secret, ephemeral, env, cors)
