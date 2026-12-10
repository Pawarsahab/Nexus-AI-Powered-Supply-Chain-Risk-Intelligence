"""Password hashing (argon2id) and JWT access tokens (NFR-SEC-1, FR-P-1).

Refresh tokens are opaque random strings; only their SHA-256 hash is stored (app.refresh_tokens).
"""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from backend.app.core.api_settings import get_api_settings

_ph = PasswordHasher()   # argon2id with the library's current recommended parameters

# A fixed hash used to spend the same time on unknown emails as on wrong passwords.
_DUMMY = _ph.hash("not-a-password-" + secrets.token_hex(8))


class TokenError(Exception):
    pass


def hash_password(password: str) -> str:
    return _ph.hash(password)


def verify_password(hash_: str | None, password: str) -> bool:
    try:
        return _ph.verify(hash_ or _DUMMY, password) and hash_ is not None
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(hash_: str) -> bool:
    try:
        return _ph.check_needs_rehash(hash_)
    except InvalidHashError:
        return True


def password_problems(password: str, email: str | None = None) -> list[str]:
    s = get_api_settings()
    out = []
    n = s["auth"]["min_password_length"]
    if len(password) < n:
        out.append(f"must be at least {n} characters")
    if len(password) > 256:
        out.append("must be at most 256 characters")
    if password.strip() != password:
        out.append("must not start or end with a space")
    if email and email.split("@")[0].lower() in password.lower() and len(email.split("@")[0]) >= 4:
        out.append("must not contain the email name")
    if len(set(password)) < 6:
        out.append("must use at least 6 different characters")
    return out


def create_access_token(user_id: int, role: str, now: datetime | None = None) -> tuple[str, int]:
    s = get_api_settings()
    now = now or datetime.now(UTC)
    ttl = int(s["auth"]["access_token_minutes"]) * 60
    claims = {"sub": str(user_id), "role": role, "typ": "access", "iss": s["auth"]["issuer"],
              "iat": int(now.timestamp()), "exp": int((now + timedelta(seconds=ttl)).timestamp()),
              "jti": uuid.uuid4().hex}
    return jwt.encode(claims, s.jwt_secret, algorithm=s["auth"]["algorithm"]), ttl


def decode_access_token(token: str) -> dict:
    s = get_api_settings()
    try:
        c = jwt.decode(token, s.jwt_secret, algorithms=[s["auth"]["algorithm"]], issuer=s["auth"]["issuer"],
                       options={"require": ["sub", "exp", "iat", "iss", "typ"]})
    except jwt.ExpiredSignatureError as e:
        raise TokenError("token expired") from e
    except jwt.PyJWTError as e:
        raise TokenError("invalid token") from e
    if c.get("typ") != "access":
        raise TokenError("not an access token")
    return c


def new_refresh_token() -> tuple[str, str]:
    """Returns (token for the client, hash to store)."""
    t = secrets.token_urlsafe(48)
    return t, hash_refresh_token(t)


def hash_refresh_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
