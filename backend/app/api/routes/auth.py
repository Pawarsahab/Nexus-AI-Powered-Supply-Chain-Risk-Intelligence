"""Login, token refresh, logout, the current user and password change (FR-P-1)."""

from fastapi import APIRouter, Depends, Request
from fastapi.security import OAuth2PasswordRequestForm

from backend.app.api.deps import ALL, Principal, authorize, client_ip, login_rate_limit, write_db
from backend.app.core.errors import ApiError
from backend.app.schemas.api import PasswordChangeIn, RefreshIn, TokenOut, UserOut
from backend.app.services import auth as svc

router = APIRouter(prefix="/auth", tags=["auth"])


def _wrap(fn, *a, **k):
    try:
        return fn(*a, **k)
    except svc.AuthError as e:
        raise ApiError(e.status, str(e), headers={"WWW-Authenticate": "Bearer"} if e.status == 401 else None) from None


def _out(t: svc.TokenPair) -> dict:
    return {"access_token": t.access_token, "refresh_token": t.refresh_token, "token_type": "bearer",
            "expires_in": t.expires_in, "user": t.user}


@router.post("/login", response_model=TokenOut, dependencies=[Depends(login_rate_limit)],
             summary="Log in with email (as username) and password")
def login(request: Request, form: OAuth2PasswordRequestForm = Depends()) -> dict:
    return _out(_wrap(svc.login, write_db(), form.username, form.password, client_ip(request),
                      request.headers.get("user-agent")))


@router.post("/refresh", response_model=TokenOut, dependencies=[Depends(login_rate_limit)],
             summary="Exchange a refresh token for a new token pair (the old one stops working)")
def refresh(body: RefreshIn, request: Request) -> dict:
    return _out(_wrap(svc.refresh, write_db(), body.refresh_token, client_ip(request), request.headers.get("user-agent")))


@router.post("/logout", summary="Revoke the refresh token and every token rotated from the same login")
def logout(body: RefreshIn, p: Principal = Depends(authorize(*ALL))) -> dict:
    return {"revoked": svc.logout(write_db(), body.refresh_token, p.user_id)}


@router.get("/me", response_model=UserOut, summary="The current user")
def me(p: Principal = Depends(authorize(*ALL))) -> dict | None:
    return svc.get_user(write_db(), p.user_id)


@router.post("/password", summary="Change your password; all your refresh tokens are revoked")
def change_password(body: PasswordChangeIn, p: Principal = Depends(authorize(*ALL))) -> dict:
    _wrap(svc.change_password, write_db(), p.user_id, body.current_password, body.new_password)
    return {"status": "changed"}
