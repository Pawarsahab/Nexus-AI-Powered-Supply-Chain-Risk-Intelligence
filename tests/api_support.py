"""Fixtures shared by the API, security and failure tests: an app, a client and one temporary user per role.

The users get random passwords and are removed afterwards, together with everything they wrote.
"""

import secrets
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from backend.app.core.ratelimit import limiter
from backend.app.database.session import get_engine
from backend.app.main import create_app
from backend.app.services import auth as auth_svc

_engine = get_engine()
P = "/api/v1"
ROLES = ("executive", "logistics_manager", "procurement_manager", "inventory_planner", "analyst", "data_scientist", "admin")
TAG = uuid.uuid4().hex[:8]


def q(sql, **p):
    with _engine.connect() as c:
        return [dict(r) for r in c.execute(text(sql), p).mappings().all()]


def new_user(role="analyst", prefix="x"):
    pw = secrets.token_urlsafe(18)
    u = auth_svc.create_user(_engine, f"apitest.{prefix}.{uuid.uuid4().hex[:6]}.{TAG}@test.invalid", pw, role)
    return {**u, "password": pw}


@pytest.fixture(scope="module")
def app():
    return create_app(warmup=False)


@pytest.fixture(scope="module")
def client(app):
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="module")
def users():
    first_trace = q("SELECT coalesce(max(trace_id), 0) AS t FROM app.agent_traces")[0]["t"]
    out = {r: new_user(r, r) for r in ROLES}
    yield out
    ids = [x["user_id"] for x in q("SELECT user_id FROM app.users WHERE email LIKE :p", p=f"%.{TAG}@%")]
    with _engine.begin() as c:
        c.execute(text("DELETE FROM app.approval_requests WHERE requested_by = ANY(:u) OR decided_by = ANY(:u)"), {"u": ids})
        c.execute(text("UPDATE app.alerts SET acknowledged_by = NULL, acknowledged_at = NULL WHERE acknowledged_by = ANY(:u)"), {"u": ids})
        c.execute(text("UPDATE app.alerts SET resolved_by = NULL WHERE resolved_by = ANY(:u)"), {"u": ids})
        c.execute(text("DELETE FROM app.alert_events WHERE user_id = ANY(:u)"), {"u": ids})
        c.execute(text("DELETE FROM app.alert_settings WHERE updated_by = ANY(:u)"), {"u": ids})
        c.execute(text("UPDATE app.scenario_simulations SET created_by = NULL WHERE created_by = ANY(:u)"), {"u": ids})
        c.execute(text("DELETE FROM app.agent_traces WHERE trace_id > :t AND source = 'test'"),
                  {"t": first_trace})
        c.execute(text("DELETE FROM app.audit_logs WHERE user_id = ANY(:u)"), {"u": ids})
        c.execute(text("DELETE FROM app.users WHERE user_id = ANY(:u)"), {"u": ids})


@pytest.fixture(autouse=True)
def _fresh_limits():
    limiter.reset()
    yield
    limiter.reset()


_tokens: dict = {}


def login(client, u) -> dict:
    r = client.post(f"{P}/auth/login", data={"username": u["email"], "password": u["password"]})
    assert r.status_code == 200, r.text
    return r.json()


def h(client, users, role) -> dict:
    uid = users[role]["user_id"]
    if uid not in _tokens:
        _tokens[uid] = login(client, users[role])["access_token"]
    return {"Authorization": f"Bearer {_tokens[uid]}"}
