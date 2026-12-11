"""Request dependencies: who is calling, may they, how fast, and which database engine to use.

Deny by default (NFR-SEC-2): every route must depend on `authorize(...)`; `main.create_app` refuses
to start if a route outside PUBLIC_PATHS does not.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC

from fastapi import Depends, Request
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import Engine

from backend.app.core import security as sec
from backend.app.core.api_settings import get_api_settings
from backend.app.core.errors import ApiError
from backend.app.core.ratelimit import limiter
from backend.app.database.session import get_api_engine
from backend.app.services import auth as auth_svc
from backend.app.services.audit import ROLES

PREFIX = "/api/v1"
oauth2 = OAuth2PasswordBearer(tokenUrl=f"{PREFIX}/auth/login", auto_error=False)

ALL = ROLES
BUSINESS = ("executive", "logistics_manager", "procurement_manager", "inventory_planner", "analyst", "admin")
ADMIN = ("admin",)


@dataclass(frozen=True)
class Principal:
    user_id: int
    role: str
    email: str


def read_db() -> Engine:
    return get_api_engine("read")


def write_db() -> Engine:
    return get_api_engine("write")


def heavy_db() -> Engine:
    return get_api_engine("heavy")


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _unauthorized(msg: str) -> ApiError:
    return ApiError(401, msg, headers={"WWW-Authenticate": "Bearer"})


def current_principal(request: Request, token: str | None = Depends(oauth2)) -> Principal:
    if not token:
        raise _unauthorized("not authenticated")
    try:
        claims = sec.decode_access_token(token)
    except sec.TokenError as e:
        raise _unauthorized(str(e)) from None
    u = auth_svc.active_user(write_db(), int(claims["sub"]))
    if u is None:
        raise _unauthorized("account is inactive or no longer exists")
    changed = u["password_changed_at"]
    if changed is not None and claims["iat"] < int(changed.astimezone(UTC).timestamp()):
        raise _unauthorized("password changed; please log in again")
    # the role comes from the database, so a role change applies to tokens already issued
    p = Principal(u["user_id"], u["role"], u["email"])
    request.state.user_id, request.state.role = p.user_id, p.role
    s = get_api_settings()["rate_limits"]
    ok, wait = limiter.hit(f"user:{p.user_id}", int(s["per_user"]))
    if not ok:
        raise ApiError(429, "too many requests", headers={"Retry-After": str(wait)})
    return p


def authorize(*roles: str):
    """Dependency that admits only the given roles (none given = any authenticated user)."""
    allowed = tuple(roles) or ALL
    unknown = set(allowed) - set(ROLES)
    if unknown:
        raise ValueError(f"unknown roles {unknown}")

    def dep(p: Principal = Depends(current_principal)) -> Principal:
        if p.role not in allowed:
            raise ApiError(403, f"role {p.role} may not use this endpoint")
        return p

    dep._nexus_authz = allowed  # type: ignore[attr-defined]
    return dep


def rate_limit(bucket: str):
    """Extra per-user limit for costly endpoints (NFR-SEC-4): 'ai' or 'heavy'."""
    def dep(p: Principal = Depends(current_principal)) -> None:
        lim = int(get_api_settings()["rate_limits"][f"{bucket}_per_user"])
        ok, wait = limiter.hit(f"{bucket}:{p.user_id}", lim)
        if not ok:
            raise ApiError(429, f"too many {bucket} requests; limit is {lim} a minute", headers={"Retry-After": str(wait)})
    return dep


def login_rate_limit(request: Request) -> None:
    lim = int(get_api_settings()["rate_limits"]["login_per_ip"])
    ok, wait = limiter.hit(f"login:{client_ip(request)}", lim)
    if not ok:
        raise ApiError(429, "too many login attempts", headers={"Retry-After": str(wait)})


def required_roles(dependant) -> tuple[str, ...] | None:
    """The roles an endpoint admits (from its `authorize` dependency), or None if it has none."""
    stack = list(dependant.dependencies)
    while stack:
        d = stack.pop()
        if hasattr(d.call, "_nexus_authz"):
            return d.call._nexus_authz
        stack.extend(d.dependencies)
    return None


def api_routes(app) -> list[tuple[str, str | None, tuple[str, ...] | None]]:
    """(method, full path, roles) for every API route. FastAPI 0.16x keeps included routers as
    nested objects, so the routes are walked through iter_route_contexts rather than app.routes."""
    from fastapi.routing import APIRoute
    try:
        from fastapi.routing import iter_route_contexts
        items = [(c.path, c.methods, c.route) for c in iter_route_contexts(app.routes)]
    except ImportError:  # older FastAPI: routes are flat
        items = [(r.path, r.methods, r) for r in app.routes]
    out = []
    for path, methods, route in items:
        if isinstance(route, APIRoute):
            for m in sorted(methods or ()):
                if m != "HEAD":
                    out.append((m, path, required_roles(route.dependant)))
    return out
