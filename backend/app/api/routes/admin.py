"""User management and the audit log (admin only)."""

from datetime import date

from fastapi import APIRouter, Depends, Query

from backend.app.api.deps import ADMIN, Principal, authorize, read_db, write_db
from backend.app.api.query import Page, apply_filters, global_filters, GlobalFilters, order_by, page_params, paged
from backend.app.core.errors import ApiError
from backend.app.schemas.api import UserCreateIn, UserOut, UserUpdateIn
from backend.app.services import auth as svc

router = APIRouter(tags=["admin"])


def _wrap(fn, *a, **k):
    try:
        return fn(*a, **k)
    except svc.AuthError as e:
        raise ApiError(e.status if e.status != 401 else 422, str(e)) from None


@router.get("/users", response_model=list[UserOut], summary="List users")
def list_users(p: Principal = Depends(authorize(*ADMIN))) -> list[dict]:
    return svc.list_users(read_db())


@router.post("/users", response_model=UserOut, status_code=201, summary="Create a user")
def create_user(body: UserCreateIn, p: Principal = Depends(authorize(*ADMIN))) -> dict:
    return _wrap(svc.create_user, write_db(), body.email, body.password, body.role, body.full_name, p.user_id)


@router.patch("/users/{user_id}", response_model=UserOut, summary="Change a user's role, name or active flag")
def update_user(user_id: int, body: UserUpdateIn, p: Principal = Depends(authorize(*ADMIN))) -> dict:
    return _wrap(svc.update_user, write_db(), user_id, p.user_id, body.role, body.is_active, body.full_name)


@router.get("/audit", summary="Audit log (FR-P-5), newest first")
def audit_log(p: Principal = Depends(authorize(*ADMIN)), page: Page = Depends(page_params),
              user_id: int | None = Query(None, ge=1), action: str | None = Query(None, max_length=60),
              entity_type: str | None = Query(None, max_length=60), entity_id: str | None = Query(None, max_length=60),
              date_from: date | None = None, date_to: date | None = None):
    f = GlobalFilters(date_from=date_from, date_to=date_to)
    w = apply_filters(f, {"date_from": "created_at::date", "date_to": "created_at::date"})
    for name, val in (("user_id", user_id), ("action", action), ("entity_type", entity_type), ("entity_id", entity_id)):
        if val is not None:
            w.add(f"{name} = :{name}", **{name: val})
            w.applied[name] = val
    if page.q:
        w.add("(action ILIKE :q OR details::text ILIKE :q)", q=f"%{page.q}%")
    order, label = order_by(page.sort, {"created_at": "created_at", "action": "action", "user_id": "user_id"},
                            "created_at DESC, audit_id DESC")
    sql = """SELECT a.audit_id, a.created_at, a.user_id, u.email AS user_email, a.action, a.entity_type, a.entity_id,
                    a.details FROM app.audit_logs a LEFT JOIN app.users u USING (user_id)"""
    return paged(read_db(), sql, w, page, order, origin="derived", sort_label=label, filename="audit_log")
