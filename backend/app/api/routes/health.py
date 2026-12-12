import logging

from fastapi import APIRouter
from sqlalchemy import text

from backend.app.api.deps import read_db
from backend.app.core.api_settings import get_api_settings
from backend.app.core.errors import ApiError

router = APIRouter(tags=["health"])
log = logging.getLogger("nexus.api")


@router.get("/health", summary="Liveness and database check (public)")
def health() -> dict:
    try:
        with read_db().connect() as c:
            head = c.execute(text("SELECT version_num FROM public.alembic_version")).scalar()
    except Exception as e:
        log.error("health check failed", extra={"error": f"{type(e).__name__}: {str(e)[:300]}"})
        raise ApiError(503, "database not reachable") from None
    return {"status": "ok", "api_version": get_api_settings()["version"], "schema_revision": head}
