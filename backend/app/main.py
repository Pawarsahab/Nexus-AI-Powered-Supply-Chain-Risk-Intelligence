"""NEXUS API (Phase 13).

    uvicorn backend.app.main:app --port 8000        # Swagger UI at http://127.0.0.1:8000/docs

Every route under /api/v1 needs a bearer token and a role, except health, login and refresh
(deny by default, NFR-SEC-2): `create_app` refuses to start if a route forgets its role check.
"""

from __future__ import annotations

import logging
import os
import re
import threading
import time
import uuid

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from backend.app.api.deps import PREFIX, api_routes, client_ip
from backend.app.api.routes import (
    admin,
    alerts,
    approvals,
    assistant,
    auth,
    health,
    inventory,
    kpis,
    meta,
    models,
    monitoring,
    network,
    optimization,
    scenarios,
    shipments,
    suppliers,
)
from backend.app.core import errors
from backend.app.core import logging as nexus_logging
from backend.app.core.api_settings import get_api_settings
from backend.app.core.cache import cache
from backend.app.core.ratelimit import limiter
from backend.app.core.request_stats import stats

log = logging.getLogger("nexus.api")

PUBLIC_PATHS = {f"{PREFIX}/health", f"{PREFIX}/auth/login", f"{PREFIX}/auth/refresh"}
_RID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")

DESCRIPTION = """
NEXUS supply chain risk intelligence API.

**Authentication.** `POST /api/v1/auth/login` with email and password returns a short-lived access
token (15 minutes) and a refresh token (7 days, single use). In Swagger, press **Authorize** and log in.

**Roles.** Every endpoint lists the roles it admits; `GET /api/v1/meta/permissions` lists them all.

**Lists** share one shape: `{"data": [...], "meta": {...}}`. `meta` carries the total, the page, the
sort, the filters that were applied and those that do not apply to this endpoint, and the **data
origin** (real DataCo data, synthetic supply-side data, or derived). Lists accept `page`,
`page_size` (max 200), `sort` (prefix `-` for descending), `q` (search) and `format=csv`.

**Errors** share one shape: `{"error": {"code", "message", "details"}, "request_id"}`; quote the
request ID when reporting a problem.

Data: DataCo orders end in January 2018; suppliers, purchase orders, stock, carriers and lanes are synthetic.
"""

TAGS = [{"name": n, "description": d} for n, d in (
    ("auth", "Login, token refresh, logout and password change"),
    ("kpis", "Executive KPIs (Module A)"),
    ("shipments", "Shipment intelligence and live delay scoring (Module B)"),
    ("suppliers", "Supplier risk (Module C)"),
    ("network", "Logistics network (Module D)"),
    ("forecasting and inventory", "Demand forecasts and inventory policies (Module E)"),
    ("optimization", "Optimisation runs and recommendation approval (Module F)"),
    ("ai analyst", "Document questions, agents, traces and the executive report (Module G)"),
    ("alerts", "Risk alerts (Module H)"),
    ("scenarios", "What-if simulation (Module I)"),
    ("approvals", "Human approval queue"),
    ("models", "Model registry and batch reports"),
    ("monitoring", "Data and model drift, AI usage and request statistics"),
    ("meta", "Filter values and role permissions"),
    ("admin", "Users and the audit log"),
    ("health", "Service health"),
)]


def check_deny_by_default(app: FastAPI) -> None:
    routes = api_routes(app)
    if len(routes) < 10:
        raise RuntimeError("route discovery found too few routes; the deny-by-default check cannot be trusted")
    missing = [f"{m} {p}" for m, p, roles in routes if p not in PUBLIC_PATHS and roles is None]
    if missing:
        raise RuntimeError(f"routes without a role check: {missing}")


def _refuse_early(request: Request, s) -> JSONResponse | None:
    """Limits that apply before a request is read: requests per client address (NFR-SEC-4) and body size."""
    path = request.url.path
    if not path.startswith(PREFIX) or path == f"{PREFIX}/health":
        return None
    ok, wait = limiter.hit(f"ip:{client_ip(request)}", int(s["rate_limits"]["per_ip"]))
    if not ok:
        return errors.response(request, 429, "too many requests from this address", {"Retry-After": str(wait)})
    if request.method in ("POST", "PUT", "PATCH"):
        size = request.headers.get("content-length")
        if size is None and "transfer-encoding" in request.headers:
            return errors.response(request, 411, "send a Content-Length header")
        if size is not None and (not size.isdigit() or int(size) > int(s["max_body_bytes"])):
            return errors.response(request, 413, f"the request body may be at most {s['max_body_bytes']} bytes")
    return None


def _warmup() -> None:
    from backend.app.database.session import get_api_engine
    from backend.app.services import runtime
    t0 = time.perf_counter()
    try:
        db = get_api_engine("read")
        runtime.delay_features(db)
        runtime.delay_model(db)
        runtime.network(db)
        log.info("warm-up done", extra={"latency_ms": round((time.perf_counter() - t0) * 1000), "event": "warmup"})
    except Exception:
        log.warning("warm-up failed; models load on first use", exc_info=True)


def create_app(warmup: bool | None = None) -> FastAPI:
    nexus_logging.setup(os.getenv("NEXUS_LOG_LEVEL", "INFO"))
    s = get_api_settings()
    cache.ttl = float(s["cache_seconds"])
    docs = s.environment != "production" or os.getenv("NEXUS_API_DOCS") == "1"
    app = FastAPI(title="NEXUS Supply Chain Risk Intelligence API", version=s["version"], description=DESCRIPTION,
                  openapi_tags=TAGS, docs_url="/docs" if docs else None, redoc_url="/redoc" if docs else None,
                  openapi_url="/openapi.json" if docs else None,
                  swagger_ui_parameters={"persistAuthorization": False, "displayRequestDuration": True})
    errors.install(app)
    app.add_middleware(CORSMiddleware, allow_origins=list(s.cors_origins), allow_credentials=False,
                       allow_methods=["GET", "POST", "PUT", "PATCH"], allow_headers=["Authorization", "Content-Type",
                                                                                       "X-Request-ID"],
                       expose_headers=["X-Request-ID", "Retry-After", "Content-Disposition"], max_age=600)

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        rid = request.headers.get("x-request-id", "")
        rid = rid if _RID.match(rid) else uuid.uuid4().hex
        request.state.request_id = rid
        t0 = time.perf_counter()
        status = 500
        try:
            response = _refuse_early(request, s) or await call_next(request)
            status = response.status_code
        finally:
            ms = round((time.perf_counter() - t0) * 1000, 1)
            stats.record(request.method, request.scope, status, ms)
            log.info("request", extra={"request_id": rid, "method": request.method, "path": request.url.path,
                                       "status": status, "latency_ms": ms,
                                       "user_id": getattr(request.state, "user_id", None),
                                       "role": getattr(request.state, "role", None),
                                       "client_ip": request.client.host if request.client else None})
        response.headers["X-Request-ID"] = rid
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
        if request.url.path.startswith(PREFIX):
            response.headers["Cache-Control"] = "no-store"
            response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
        if s.environment == "production":
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        return response

    for r in (health, auth, kpis, shipments, suppliers, network, inventory, optimization, assistant, alerts, scenarios,
              approvals, models, monitoring, meta, admin):
        app.include_router(r.router, prefix=PREFIX)
    check_deny_by_default(app)

    if warmup if warmup is not None else os.getenv("NEXUS_API_WARMUP", "1") == "1":
        threading.Thread(target=_warmup, name="nexus-warmup", daemon=True).start()
    return app


app = create_app()
