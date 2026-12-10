"""Login, token rotation, logout and user administration (FR-P-1, NFR-SEC-1).

- Wrong password and unknown email give the same answer and take the same time.
- After `max_failed_logins` failures the account is locked for `lockout_minutes`.
- Refresh tokens rotate: each one works once. A token used twice (stolen and replayed, or a race)
  revokes its whole family, so both holders must log in again.
- Deactivating a user or changing their role revokes their refresh tokens; access tokens are also
  checked against the user row on every request, so the change applies at once.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import Engine, text

from backend.app.core import security as sec
from backend.app.core.api_settings import get_api_settings
from backend.app.services.audit import ROLES, audit


class AuthError(Exception):
    def __init__(self, message: str, status: int = 401):
        super().__init__(message)
        self.status = status


@dataclass
class TokenPair:
    access_token: str
    refresh_token: str
    expires_in: int
    user: dict


def _public(u) -> dict:
    return {"user_id": u["user_id"], "email": u["email"], "full_name": u.get("full_name"), "role": u["role"],
            "is_active": u["is_active"], "last_login_at": u.get("last_login_at"), "created_at": u.get("created_at")}


def _issue(conn, user: dict, family: uuid.UUID, ip: str | None, agent: str | None) -> TokenPair:
    s = get_api_settings()
    access, ttl = sec.create_access_token(user["user_id"], user["role"])
    refresh, h = sec.new_refresh_token()
    conn.execute(text("""INSERT INTO app.refresh_tokens (user_id, family_id, token_hash, expires_at, client_ip, user_agent)
                         VALUES (:u, :f, :h, now() + make_interval(days => :d), :ip, :ua)"""),
                 {"u": user["user_id"], "f": family, "h": h, "d": int(s["auth"]["refresh_token_days"]),
                  "ip": ip, "ua": (agent or "")[:200]})
    return TokenPair(access, refresh, ttl, _public(user))


def login(engine: Engine, email: str, password: str, ip: str | None = None, agent: str | None = None) -> TokenPair:
    """Failed attempts are recorded in their own committed transaction before the error is raised."""
    s = get_api_settings()["auth"]
    email = (email or "").strip().lower()
    fail: str | None = None
    with engine.begin() as c:
        u = c.execute(text("SELECT * FROM app.users WHERE email = :e FOR UPDATE"), {"e": email}).mappings().first()
        ok = sec.verify_password(u["password_hash"] if u else None, password or "")
        if u is None:
            fail = "unknown"
        elif u["locked_until"] and u["locked_until"] > datetime.now(UTC):
            audit(c, u["user_id"], "login_blocked_locked", "user", u["user_id"], {"ip": ip})
            fail = "locked"
        elif not ok:
            fails = u["failed_logins"] + 1
            lock = fails >= s["max_failed_logins"]
            c.execute(text("""UPDATE app.users SET failed_logins = :n,
                                     locked_until = CASE WHEN :l THEN now() + make_interval(mins => :m) ELSE locked_until END
                              WHERE user_id = :u"""), {"n": 0 if lock else fails, "l": lock, "m": int(s["lockout_minutes"]),
                                                       "u": u["user_id"]})
            audit(c, u["user_id"], "login_failed", "user", u["user_id"], {"ip": ip, "locked": lock})
            fail = "password"
        elif not u["is_active"]:
            audit(c, u["user_id"], "login_blocked_inactive", "user", u["user_id"], {"ip": ip})
            fail = "inactive"
        else:
            if sec.needs_rehash(u["password_hash"]):
                c.execute(text("UPDATE app.users SET password_hash = :h WHERE user_id = :u"),
                          {"h": sec.hash_password(password), "u": u["user_id"]})
            c.execute(text("""UPDATE app.users SET failed_logins = 0, locked_until = NULL, last_login_at = now()
                              WHERE user_id = :u"""), {"u": u["user_id"]})
            audit(c, u["user_id"], "login", "user", u["user_id"], {"ip": ip})
            return _issue(c, dict(u), uuid.uuid4(), ip, agent)
    # one message for every failure, so the answer does not reveal which emails exist or are locked
    raise AuthError("incorrect email or password")


def refresh(engine: Engine, token: str, ip: str | None = None, agent: str | None = None) -> TokenPair:
    """Rotate a refresh token. A token presented a second time revokes its whole family; that revocation
    is committed before the error is raised."""
    h = sec.hash_refresh_token(token or "")
    with engine.begin() as c:
        t = c.execute(text("""SELECT t.*, u.email, u.role, u.is_active, u.full_name, u.created_at AS user_created_at
                              FROM app.refresh_tokens t JOIN app.users u USING (user_id)
                              WHERE t.token_hash = :h FOR UPDATE OF t"""), {"h": h}).mappings().first()
        if t is None:
            raise AuthError("invalid refresh token")
        reused = t["used_at"] is not None or t["revoked_at"] is not None
        if reused:
            n = c.execute(text("""UPDATE app.refresh_tokens SET revoked_at = now(), revoke_reason = 'reuse_detected'
                                  WHERE family_id = :f AND revoked_at IS NULL"""), {"f": t["family_id"]}).rowcount
            audit(c, t["user_id"], "refresh_token_reuse", "user", t["user_id"], {"ip": ip, "revoked": n})
        else:
            if t["expires_at"] <= datetime.now(UTC):
                raise AuthError("refresh token expired; please log in again")
            if not t["is_active"]:
                raise AuthError("account is inactive")
            c.execute(text("UPDATE app.refresh_tokens SET used_at = now() WHERE token_id = :i"), {"i": t["token_id"]})
            user = {"user_id": t["user_id"], "email": t["email"], "role": t["role"], "is_active": t["is_active"],
                    "full_name": t["full_name"], "created_at": t["user_created_at"]}
            return _issue(c, user, t["family_id"], ip, agent)
    raise AuthError("refresh token already used; please log in again")


def logout(engine: Engine, token: str, user_id: int) -> int:
    h = sec.hash_refresh_token(token or "")
    with engine.begin() as c:
        fam = c.execute(text("SELECT family_id FROM app.refresh_tokens WHERE token_hash = :h AND user_id = :u"),
                        {"h": h, "u": user_id}).scalar()
        n = 0
        if fam is not None:
            n = c.execute(text("""UPDATE app.refresh_tokens SET revoked_at = now(), revoke_reason = 'logout'
                                  WHERE family_id = :f AND revoked_at IS NULL"""), {"f": fam}).rowcount
        audit(c, user_id, "logout", "user", user_id, {"revoked": n})
    return n


def _revoke_all(c, user_id: int, reason: str) -> int:
    return c.execute(text("""UPDATE app.refresh_tokens SET revoked_at = now(), revoke_reason = :r
                             WHERE user_id = :u AND revoked_at IS NULL"""), {"u": user_id, "r": reason}).rowcount


def get_user(engine: Engine, user_id: int) -> dict | None:
    with engine.connect() as c:
        u = c.execute(text("SELECT * FROM app.users WHERE user_id = :u"), {"u": user_id}).mappings().first()
    return _public(u) if u else None


def list_users(engine: Engine) -> list[dict]:
    with engine.connect() as c:
        return [_public(u) for u in c.execute(text("SELECT * FROM app.users ORDER BY user_id")).mappings().all()]


def create_user(engine: Engine, email: str, password: str, role: str, full_name: str | None = None,
                actor_id: int | None = None) -> dict:
    email = (email or "").strip().lower()
    if role not in ROLES:
        raise AuthError(f"unknown role {role!r}", 422)
    probs = sec.password_problems(password, email)
    if probs:
        raise AuthError("password " + "; ".join(probs), 422)
    with engine.begin() as c:
        if c.execute(text("SELECT 1 FROM app.users WHERE email = :e"), {"e": email}).first():
            raise AuthError("a user with this email already exists", 409)
        u = c.execute(text("""INSERT INTO app.users (email, password_hash, role, full_name) VALUES (:e, :h, :r, :n)
                              RETURNING *"""), {"e": email, "h": sec.hash_password(password), "r": role,
                                                "n": full_name}).mappings().one()
        audit(c, actor_id, "user_created", "user", u["user_id"], {"email": email, "role": role})
        return _public(u)


def update_user(engine: Engine, user_id: int, actor_id: int, role: str | None = None, is_active: bool | None = None,
                full_name: str | None = None) -> dict:
    if role is not None and role not in ROLES:
        raise AuthError(f"unknown role {role!r}", 422)
    with engine.begin() as c:
        u = c.execute(text("SELECT * FROM app.users WHERE user_id = :u FOR UPDATE"), {"u": user_id}).mappings().first()
        if u is None:
            raise AuthError(f"user {user_id} not found", 404)
        demote = (role is not None and role != "admin") or is_active is False
        if u["role"] == "admin" and demote:
            if user_id == actor_id:
                raise AuthError("admins cannot demote or deactivate themselves", 409)
            others = c.execute(text("""SELECT count(*) FROM app.users WHERE role = 'admin' AND is_active
                                       AND user_id <> :u"""), {"u": user_id}).scalar_one()
            if others == 0:
                raise AuthError("this is the last active admin", 409)
        changes = {k: v for k, v in (("role", role), ("is_active", is_active), ("full_name", full_name)) if v is not None}
        if not changes:
            return _public(u)
        sets = ", ".join(f"{k} = :{k}" for k in changes)
        new = c.execute(text(f"UPDATE app.users SET {sets} WHERE user_id = :u RETURNING *"),  # noqa: S608 - keys are fixed
                        {**changes, "u": user_id}).mappings().one()
        revoked = 0
        if ("role" in changes and role != u["role"]) or is_active is False:
            revoked = _revoke_all(c, user_id, "user_changed")
        audit(c, actor_id, "user_updated", "user", user_id,
              {"before": {k: u[k] for k in changes}, "after": changes, "refresh_tokens_revoked": revoked})
        return _public(new)


def change_password(engine: Engine, user_id: int, current: str, new: str) -> None:
    with engine.begin() as c:
        u = c.execute(text("SELECT * FROM app.users WHERE user_id = :u FOR UPDATE"), {"u": user_id}).mappings().one()
        if not sec.verify_password(u["password_hash"], current or ""):
            audit(c, user_id, "password_change_failed", "user", user_id)
            wrong = True
        else:
            wrong = False
    if wrong:
        raise AuthError("current password is incorrect", 403)
    with engine.begin() as c:
        u = c.execute(text("SELECT * FROM app.users WHERE user_id = :u FOR UPDATE"), {"u": user_id}).mappings().one()
        probs = sec.password_problems(new, u["email"])
        if new == current:
            probs.append("must differ from the current password")
        if probs:
            raise AuthError("password " + "; ".join(probs), 422)
        c.execute(text("UPDATE app.users SET password_hash = :h, password_changed_at = now() WHERE user_id = :u"),
                  {"h": sec.hash_password(new), "u": user_id})
        n = _revoke_all(c, user_id, "password_changed")
        audit(c, user_id, "password_changed", "user", user_id, {"refresh_tokens_revoked": n})


def active_user(engine: Engine, user_id: int) -> dict | None:
    with engine.connect() as c:
        u = c.execute(text("""SELECT user_id, email, role, is_active, full_name, password_changed_at
                              FROM app.users WHERE user_id = :u"""), {"u": user_id}).mappings().first()
    return dict(u) if u and u["is_active"] else None
