"""Unit tests for the Phase 13 API building blocks (no database needed)."""

import time
from datetime import UTC, datetime, timedelta

import jwt
import pytest

from backend.app.api import query as Q
from backend.app.core import security as sec
from backend.app.core.api_settings import get_api_settings
from backend.app.core.cache import TtlCache
from backend.app.core.errors import ApiError, classify
from backend.app.core.ratelimit import RateLimiter


def test_password_hash_is_argon2_and_verifies():
    h = sec.hash_password("correct horse battery")
    assert h.startswith("$argon2id$") and "correct" not in h
    assert sec.verify_password(h, "correct horse battery")
    assert not sec.verify_password(h, "correct horse batterY")
    assert not sec.verify_password(None, "anything at all")
    assert not sec.verify_password("not-a-hash", "anything at all")
    assert sec.hash_password("same password") != sec.hash_password("same password")   # salted


def test_password_rules():
    assert sec.password_problems("short") and sec.password_problems("aaaaaaaaaaaaaaaa")
    assert sec.password_problems("  padded password  ")
    assert sec.password_problems("rohitsecret123!", "rohit@example.com")
    assert sec.password_problems("x7#Lq9!vR2mZ") == []


def test_access_token_claims_and_expiry():
    s = get_api_settings()
    tok, ttl = sec.create_access_token(7, "analyst")
    c = sec.decode_access_token(tok)
    assert c["sub"] == "7" and c["role"] == "analyst" and c["typ"] == "access" and ttl <= 30 * 60
    assert c["exp"] - c["iat"] == ttl
    old, _ = sec.create_access_token(7, "analyst", now=datetime.now(UTC) - timedelta(hours=2))
    with pytest.raises(sec.TokenError, match="expired"):
        sec.decode_access_token(old)
    wrong_type = jwt.encode({**c, "typ": "refresh"}, s.jwt_secret, algorithm="HS256")
    with pytest.raises(sec.TokenError):
        sec.decode_access_token(wrong_type)
    with pytest.raises(sec.TokenError):
        sec.decode_access_token(jwt.encode(c, "another-secret-that-is-long-enough-0000", algorithm="HS256"))
    unsigned = jwt.encode(c, key=None, algorithm="none")
    with pytest.raises(sec.TokenError):
        sec.decode_access_token(unsigned)


def test_refresh_tokens_are_random_and_only_hashed():
    a, ha = sec.new_refresh_token()
    b, hb = sec.new_refresh_token()
    assert a != b and ha != hb and len(ha) == 64 and a not in ha
    assert sec.hash_refresh_token(a) == ha


def test_rate_limiter_window():
    rl = RateLimiter(window_s=60)
    assert [rl.hit("k", 3, now=t)[0] for t in (0, 1, 2, 3)] == [True, True, True, False]
    ok, wait = rl.hit("k", 3, now=30)
    assert not ok and 1 <= wait <= 31
    assert rl.hit("k", 3, now=61)[0]            # the first hit left the window
    assert rl.hit("other", 3, now=3)[0]          # keys are independent


def test_ttl_cache():
    c = TtlCache(ttl_s=0.05)
    calls = []
    f = lambda: calls.append(1) or len(calls)
    assert c.get_or_set("a", f) == 1 and c.get_or_set("a", f) == 1
    time.sleep(0.06)
    assert c.get_or_set("a", f) == 2
    c.clear()
    assert c.get_or_set("a", f) == 3


def test_classify_domain_errors():
    assert classify(PermissionError("alert 5 does not exist")).status_code == 404
    assert classify(PermissionError("some recommendations do not exist")).status_code == 404
    assert classify(PermissionError("role analyst may not act on x alerts")).status_code == 403
    assert classify(PermissionError("a request cannot be decided by the person who made it")).status_code == 403
    assert classify(PermissionError("alert 5 is resolved")).status_code == 409
    assert classify(ValueError("invalid scenario: pct out of range")).status_code == 422


def test_filters_sort_and_envelope():
    f = Q.GlobalFilters(market="Europe", risk_category="high", warehouse_id=3)
    w = Q.apply_filters(f, {"market": "market", "warehouse_id": "warehouse_id"})
    assert w.applied == {"market": "Europe", "warehouse_id": 3} and w.ignored == ["risk_category"]
    assert ":f_market" in w.sql and "Europe" not in w.sql          # values are bound, never inlined
    assert Q.order_by("-order_value", {"order_value": "order_value"}, "x")[0] == "order_value DESC NULLS LAST"
    with pytest.raises(ApiError):
        Q.order_by("1; DROP TABLE x", {"order_value": "order_value"}, "x")
    page = Q.Page(2, 10, None, None, "json")
    e = Q.envelope([{"a": 1}], origin="real", total=25, page=page, w=w)
    assert e["meta"]["pages"] == 3 and e["meta"]["data_origin"] == "real" and page.offset == 10


def test_csv_cells_are_safe_from_formula_injection():
    assert Q._cell("=HYPERLINK(1)") == "'=HYPERLINK(1)"
    assert Q._cell("@SUM(A1)") == "'@SUM(A1)"
    assert Q._cell("-12.5") == "-12.5" and Q._cell(None) == "" and Q._cell({"a": 1}) == '{"a": 1}'
    r = Q.csv_response([{"a": "=1+1", "b": 2}], "../../etc/passwd")
    assert 'filename="etcpasswd.csv"' in r.headers["content-disposition"]
