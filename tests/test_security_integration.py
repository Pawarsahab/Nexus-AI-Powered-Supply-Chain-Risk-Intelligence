"""Security tests (Phase 15): NFR-SEC-1 to NFR-SEC-8 tried from the outside, as a caller would."""

import base64
import json
import os
import re
import subprocess

import pytest
from sqlalchemy import text

try:
    from backend.app.database.session import get_agent_engine, get_engine

    with get_engine().connect() as _c:
        _ready = _c.execute(text("SELECT to_regclass('ml.monitoring_results') IS NOT NULL")).scalar_one()
except Exception:
    _ready = False

pytestmark = pytest.mark.skipif(not _ready, reason="needs the database at migration 0010")

if _ready:
    from api_support import ROLES, P, _fresh_limits, app, client, h, new_user, q, users  # noqa: F401  (fixtures)

    from backend.app.api.deps import api_routes
    from backend.app.core.api_settings import get_api_settings
    from backend.app.core.config import ROOT
    from backend.app.core.ratelimit import limiter
    from backend.app.core.request_stats import stats
    from backend.app.main import PUBLIC_PATHS
    from backend.app.services import runtime


def fill(path: str) -> str:
    """A concrete URL for a route template."""
    return "/".join("1" if s.startswith("{") and s.endswith("_id}") else "x" if s.startswith("{") else s
                    for s in path.split("/"))


# ------------------------------------------------------------------------------- roles (NFR-SEC-2)

def test_every_role_is_refused_everywhere_it_is_not_listed(client, app, users):
    tried = 0
    for role in ROLES:
        limiter.reset()
        head = h(client, users, role)
        for method, path, allowed in api_routes(app):
            if path in PUBLIC_PATHS or role in allowed:
                continue
            r = client.request(method, fill(path), headers=head, json={})
            assert r.status_code == 403, (role, method, path, r.status_code)
            assert r.json()["error"]["code"] == "forbidden"
            tried += 1
    assert tried > 60


def test_sensitive_actions_admit_only_the_roles_that_phase_1_names(app):
    """Written by hand from the requirements, so a careless change to a route's role list fails here."""
    roles = {(m, p.removeprefix("/api/v1")): set(r or ()) for m, p, r in api_routes(app)}
    for method, path in [("GET", "/users"), ("POST", "/users"), ("PATCH", "/users/{user_id}"), ("GET", "/audit"),
                         ("POST", "/alerts/run")]:
        assert roles[(method, path)] == {"admin"}, path
    deciders = {"procurement_manager", "inventory_planner", "logistics_manager", "admin"}
    assert roles[("POST", "/optimization/recommendations/decision")] == deciders
    # /approvals/{id}/decision admits everyone because a requester may withdraw; the type decides who may approve
    assert {r for x in runtime.config("approvals.yaml")["decide_roles"].values() for r in x} == deciders


# ----------------------------------------------------------------------------- tokens (NFR-SEC-1)

def _b64(x: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(x).encode()).rstrip(b"=").decode()


def test_unsigned_and_foreign_tokens_are_refused(client, users):
    good = h(client, users, "analyst")["Authorization"].split()[1]
    head, body, _sig = good.split(".")
    claims = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    admin = {**claims, "sub": str(users["admin"]["user_id"])}
    for token in (f"{_b64({'alg': 'none', 'typ': 'JWT'})}.{_b64(admin)}.", f"{head}.{_b64(admin)}.{_sig}",
                  f"{_b64({'alg': 'none'})}.{body}.{_sig}", "a.b.c", "", "null"):
        r = client.get(f"{P}/users", headers={"Authorization": f"Bearer {token}"})
        assert r.status_code == 401, token[:30]


def test_responses_never_contain_password_hashes(client, users):
    r = client.get(f"{P}/users", headers=h(client, users, "admin"))
    assert r.status_code == 200 and "argon2" not in r.text and "password_hash" not in r.text


# --------------------------------------------------------------------- hostile input (NFR-SEC-3)

ODD = ["' OR 1=1 --", "1; DROP TABLE app.users", "\x00", "-1", "99999999999999999999", "%", "é" * 300, "../../.env", ""]


def test_odd_values_in_every_get_parameter_never_cause_a_server_error(client, app, users):
    spec = app.openapi()["paths"]
    head = h(client, users, "admin")
    before = q("SELECT count(*) AS n FROM app.users")[0]["n"]
    bad, calls = [], 0
    for path, ops in spec.items():
        if "get" not in ops or path in PUBLIC_PATHS:
            continue
        for prm in ops["get"].get("parameters", []):
            if prm["in"] not in ("query", "path"):
                continue
            for v in ODD:
                if prm["in"] == "path":
                    if v in ("", "\x00", "../../.env"):
                        continue
                    r = client.get(path.replace("{" + prm["name"] + "}", v.replace("%", "%25").replace(" ", "%20")),
                                   headers=head)
                else:
                    r = client.get(fill(path), headers=head, params={prm["name"]: v})
                calls += 1
                if calls % 200 == 0:
                    limiter.reset()
                if r.status_code >= 500:
                    bad.append((path, prm["name"], v[:20], r.status_code))
    assert calls > 1000
    assert not bad, bad
    assert q("SELECT count(*) AS n FROM app.users")[0]["n"] == before


def test_wrongly_shaped_bodies_are_refused(client, app, users):
    spec = app.openapi()
    schemas = spec["components"]["schemas"]
    head, n = h(client, users, "admin"), 0
    for path, ops in spec["paths"].items():
        for method in ("post", "put", "patch"):
            ref = (ops.get(method, {}).get("requestBody", {}).get("content", {}).get("application/json", {})
                   .get("schema", {}).get("$ref"))
            if not ref or not schemas[ref.split("/")[-1]].get("required"):
                continue               # an empty body is valid here, so sending one would really do something
            for body in ([], "x", None, {}, {"unexpected": {"a": [1]}}):
                r = client.request(method.upper(), fill(path), headers=head, json=body)
                assert r.status_code in (404, 422), (path, body, r.status_code)
                n += 1
            r = client.request(method.upper(), fill(path), headers={**head, "Content-Type": "application/json"}, content="{bad")
            assert r.status_code == 422
        limiter.reset()
    assert n > 30


# ----------------------------------------------------------------- limits (NFR-SEC-4) and body size

def test_per_address_limit_applies_before_login(client):
    lim = int(get_api_settings()["rate_limits"]["per_ip"])
    codes = [client.get(f"{P}/kpis").status_code for _ in range(lim + 3)]
    assert codes[:lim] == [401] * lim and codes[lim:] == [429] * 3
    r = client.get(f"{P}/kpis")
    assert int(r.headers["Retry-After"]) > 0 and r.json()["error"]["code"] == "rate_limited" and r.json()["request_id"]
    assert client.get(f"{P}/health").status_code == 200


def test_per_user_and_heavy_limits(client, users):
    head = h(client, users, "logistics_manager")
    limits = get_api_settings()["rate_limits"]
    limiter.reset()
    codes = [client.get(f"{P}/auth/me", headers=head).status_code for _ in range(int(limits["per_user"]) + 1)]
    assert codes[-1] == 429 and set(codes[:-1]) == {200}
    limiter.reset()
    heavy = [client.post(f"{P}/scenarios/simulate", headers=head, json={"bad": 1}).status_code
             for _ in range(int(limits["heavy_per_user"]) + 1)]
    assert heavy[-1] == 429 and 429 not in heavy[:-1]


def test_large_and_unmeasured_bodies_are_refused(client, users):
    head = h(client, users, "analyst")
    big = int(get_api_settings()["max_body_bytes"]) + 1
    r = client.post(f"{P}/agents/ask", headers=head, content=b"x" * big)
    assert r.status_code == 413 and r.json()["error"]["code"] == "too_large"
    r = client.post(f"{P}/agents/ask", headers=head, content=iter([b"{}"]))
    assert r.status_code == 411


# ------------------------------------------------------------- the agents' database role (NFR-SEC-3)

def test_agent_connection_can_only_read_business_tables():
    with get_agent_engine().connect() as c:
        assert c.execute(text("SELECT current_user")).scalar_one() == "nexus_readonly"
        assert c.execute(text("SELECT count(*) FROM core.shipments")).scalar_one() > 0
    for sql in ("SELECT * FROM app.users", "SELECT * FROM app.refresh_tokens", "SELECT * FROM app.audit_logs",
                "UPDATE core.products SET name = name", "DELETE FROM app.alerts", "CREATE TABLE public.x (a int)",
                "SET default_transaction_read_only = off; UPDATE core.products SET name = name"):
        with pytest.raises(Exception, match=r"(?i)permission denied|read-only"):
            with get_agent_engine().connect() as c:
                c.execute(text(sql))


def test_agent_tools_do_not_get_the_owner_connection(monkeypatch):
    """Only the two tools that must write (a new simulation, a review request) may see the writing engine."""
    from backend.app.agents.tools import REGISTRY
    assert {n for n, t in REGISTRY.items() if t.needs_write_engine} == {"simulate_scenario", "request_review"}


# -------------------------------------------------------------------- secrets and headers (NFR-SEC-6, 8)

SECRET = re.compile(r"gsk_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY|sk-[A-Za-z0-9_-]{20,}"
                    r"|ghp_[A-Za-z0-9]{30,}|eyJ[A-Za-z0-9_-]{15,}\.eyJ[A-Za-z0-9_-]{15,}")


def test_no_secret_is_in_any_file_git_would_store():
    names = subprocess.run(["git", "ls-files", "-co", "--exclude-standard"], cwd=ROOT, capture_output=True, text=True,
                           check=True).stdout.splitlines()
    assert ".env" not in names and len(names) > 100
    own = [v for k in ("GROQ_API_KEY", "NEXUS_JWT_SECRET") if len(v := os.getenv(k, "")) >= 12]
    for n in names:
        f = ROOT / n
        if not f.is_file() or f.stat().st_size > 5_000_000:
            continue
        s = f.read_text(encoding="utf-8", errors="ignore")
        assert not SECRET.search(s), f"{n} looks as if it holds a secret"
        assert not any(v in s for v in own), f"{n} holds a value from .env"


def test_security_headers_on_success_and_on_errors(client):
    for r in (client.get(f"{P}/health"), client.get(f"{P}/kpis"), client.get(f"{P}/none")):
        assert r.headers["X-Content-Type-Options"] == "nosniff" and r.headers["Cache-Control"] == "no-store"
        assert "default-src 'none'" in r.headers["Content-Security-Policy"]


def test_request_statistics_use_route_templates_not_ids(client, users):
    stats.reset()
    head = h(client, users, "data_scientist")
    for i in (77204, 77204, 999999999):
        client.get(f"{P}/shipments/{i}", headers=head)
    client.get(f"{P}/secret-looking-path-123", headers=head)
    rows = {r["endpoint"]: r for r in client.get(f"{P}/monitoring/requests", headers=head).json()["data"]["endpoints"]}
    assert rows["GET /shipments/{shipment_id}"]["requests"] == 3
    assert rows["GET /shipments/{shipment_id}"]["client_errors"] == 1
    assert not any("123" in k for k in rows)


def test_login_takes_as_long_for_an_unknown_email(client, monkeypatch):
    """A clearly faster answer for unknown emails would tell an attacker which accounts exist. Nearly all the time goes into
    the password hash, so the test checks that both cases compute one of the same cost; measured times vary with the load."""
    from backend.app.core import security as sec
    used = []

    class Spy:
        def verify(self, hash_, password):
            used.append(hash_.rsplit("$", 2)[0])         # algorithm, version and cost settings, without salt and hash
            return real.verify(hash_, password)

        def __getattr__(self, name):
            return getattr(real, name)
    real = sec._ph
    monkeypatch.setattr(sec, "_ph", Spy())
    u = new_user("analyst", "timing")
    for email in (u["email"], "nobody.at.all@test.invalid"):
        limiter.reset()
        assert client.post(f"{P}/auth/login", data={"username": email, "password": "wrong-password-123"}).status_code == 401
    assert len(used) == 2 and used[0] == used[1] and used[0].startswith("$argon2id$")
