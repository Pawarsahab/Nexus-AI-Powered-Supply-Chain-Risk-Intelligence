"""API tests against the real database through FastAPI's TestClient (Phase 13).

Users are created for this module with random passwords and removed afterwards, together with
everything they wrote. Write tests only touch rows they create (a test alert dated 2030, their own
approval requests, users) or check refusals, so the Phase 5-12 results are left as they were.
"""

import os
import secrets
import time
import uuid

import pytest
from sqlalchemy import text

os.environ.setdefault("NEXUS_API_WARMUP", "0")

try:
    from backend.app.database.session import get_engine

    _engine = get_engine()
    with _engine.connect() as _c:
        _ready = (_c.execute(text("SELECT to_regclass('app.refresh_tokens') IS NOT NULL")).scalar_one()
                  and _c.execute(text("SELECT count(*) FROM app.alerts")).scalar_one() > 0
                  and _c.execute(text("SELECT count(*) FROM app.scenario_simulations WHERE scenario_type = 'what_if'")).scalar_one() > 0)
except Exception:
    _engine, _ready = None, False

pytestmark = pytest.mark.skipif(not _ready, reason="needs migration 0009 and the Phase 5-12 outputs")

if _ready:
    from fastapi.testclient import TestClient

    from backend.app.api.routes import assistant
    from backend.app.core.ratelimit import limiter
    from backend.app.main import PUBLIC_PATHS, create_app
    from backend.app.services import auth as auth_svc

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
        c.execute(text("DELETE FROM app.agent_traces WHERE trace_id > :t AND question = 'What if demand increases by 20%?'"),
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
    if role not in _tokens:
        _tokens[role] = login(client, users[role])["access_token"]
    return {"Authorization": f"Bearer {_tokens[role]}"}


# ------------------------------------------------------------------------------------------- auth

def test_health_is_public(client):
    r = client.get(f"{P}/health")
    assert r.status_code == 200 and r.json()["status"] == "ok" and r.json()["schema_revision"] == "0009"
    assert r.headers["X-Content-Type-Options"] == "nosniff" and r.headers["X-Frame-Options"] == "DENY"
    assert len(r.headers["X-Request-ID"]) >= 8


def test_every_other_route_needs_a_token(client, app):
    from backend.app.api.deps import api_routes
    n = 0
    for method, path, roles in api_routes(app):
        if path in PUBLIC_PATHS:
            assert roles is None
            continue
        assert roles, path
        url = "/".join("1" if s.startswith("{") and s.endswith("_id}") else ("x" if s.startswith("{") else s)
                       for s in path.split("/"))
        r = client.request(method, url, json={})
        assert r.status_code == 401, (method, path, r.status_code)
        assert r.json()["error"]["code"] == "unauthorized" and r.json()["request_id"]
        n += 1
    assert n >= 50


def test_app_refuses_to_start_with_an_unguarded_route():
    from fastapi import APIRouter

    from backend.app import main
    app = create_app(warmup=False)
    r = APIRouter()
    r.add_api_route("/api/v1/oops", lambda: {"x": 1}, methods=["GET"])
    app.include_router(r)
    with pytest.raises(RuntimeError, match="without a role check"):
        main.check_deny_by_default(app)


def test_login_refresh_rotation_and_reuse_detection(client, users):
    t = login(client, users["analyst"])
    assert t["token_type"] == "bearer" and t["expires_in"] <= 30 * 60 and t["user"]["role"] == "analyst"
    assert "password" not in str(t["user"])
    me = client.get(f"{P}/auth/me", headers={"Authorization": f"Bearer {t['access_token']}"})
    assert me.status_code == 200 and me.json()["email"] == users["analyst"]["email"]
    r1 = client.post(f"{P}/auth/refresh", json={"refresh_token": t["refresh_token"]})
    assert r1.status_code == 200
    # the old refresh token was rotated: using it again revokes the whole family, including the new one
    assert client.post(f"{P}/auth/refresh", json={"refresh_token": t["refresh_token"]}).status_code == 401
    assert client.post(f"{P}/auth/refresh", json={"refresh_token": r1.json()["refresh_token"]}).status_code == 401
    assert q("SELECT count(*) AS n FROM app.audit_logs WHERE user_id = :u AND action = 'refresh_token_reuse'",
             u=users["analyst"]["user_id"])[0]["n"] >= 1
    stored = q("SELECT token_hash FROM app.refresh_tokens WHERE user_id = :u", u=users["analyst"]["user_id"])
    assert stored and all(len(s["token_hash"]) == 64 and s["token_hash"] != t["refresh_token"] for s in stored)


def test_logout_revokes_refresh_token(client):
    u = new_user()
    t = login(client, u)
    hd = {"Authorization": f"Bearer {t['access_token']}"}
    assert client.post(f"{P}/auth/logout", headers=hd, json={"refresh_token": t["refresh_token"]}).json()["revoked"] == 1
    assert client.post(f"{P}/auth/refresh", json={"refresh_token": t["refresh_token"]}).status_code == 401


def test_wrong_password_unknown_email_and_lockout(client):
    u = new_user(prefix="lock")
    bad = client.post(f"{P}/auth/login", data={"username": u["email"], "password": "wrong-password-123"})
    unknown = client.post(f"{P}/auth/login", data={"username": "nobody@test.invalid", "password": "wrong-password-123"})
    assert bad.status_code == unknown.status_code == 401
    assert bad.json()["error"]["message"] == unknown.json()["error"]["message"]
    for _ in range(4):
        client.post(f"{P}/auth/login", data={"username": u["email"], "password": "wrong-password-123"})
    locked = client.post(f"{P}/auth/login", data={"username": u["email"], "password": u["password"]})
    assert locked.status_code == 401            # right password, but locked after 5 failures
    assert q("SELECT locked_until IS NOT NULL AS l FROM app.users WHERE user_id = :u", u=u["user_id"])[0]["l"]


def test_login_rate_limit(client):
    codes = [client.post(f"{P}/auth/login", data={"username": "x@test.invalid", "password": "y" * 12}).status_code
             for _ in range(12)]
    assert codes[:10] == [401] * 10 and codes[-1] == 429


def test_tampered_and_expired_tokens(client, users):
    import jwt as pyjwt

    from backend.app.core.api_settings import get_api_settings
    good = h(client, users, "analyst")["Authorization"].split()[1]
    head, body, sig = good.split(".")
    forged = ".".join([head, body, sig[::-1]])
    assert client.get(f"{P}/auth/me", headers={"Authorization": f"Bearer {forged}"}).status_code == 401
    s = get_api_settings()
    expired = pyjwt.encode({"sub": str(users["admin"]["user_id"]), "role": "admin", "typ": "access",
                            "iss": s["auth"]["issuer"], "iat": 1, "exp": 2}, s.jwt_secret, algorithm="HS256")
    r = client.get(f"{P}/auth/me", headers={"Authorization": f"Bearer {expired}"})
    assert r.status_code == 401 and "expired" in r.json()["error"]["message"]
    other_key = pyjwt.encode({"sub": str(users["admin"]["user_id"]), "role": "admin", "typ": "access",
                              "iss": s["auth"]["issuer"], "iat": int(time.time()), "exp": int(time.time()) + 60},
                             "a-different-secret-of-enough-length-000000", algorithm="HS256")
    assert client.get(f"{P}/auth/me", headers={"Authorization": f"Bearer {other_key}"}).status_code == 401


def test_password_change_revokes_tokens(client):
    u = new_user(prefix="pw")
    t = login(client, u)
    hd = {"Authorization": f"Bearer {t['access_token']}"}
    weak = client.post(f"{P}/auth/password", headers=hd, json={"current_password": u["password"], "new_password": "short"})
    assert weak.status_code == 422
    wrong = client.post(f"{P}/auth/password", headers=hd, json={"current_password": "nope-nope-nope", "new_password": "x" * 20})
    assert wrong.status_code == 403
    new = secrets.token_urlsafe(18)
    time.sleep(1.1)   # token iat has one-second resolution
    r = client.post(f"{P}/auth/password", headers=hd, json={"current_password": u["password"], "new_password": new})
    assert r.status_code == 200
    assert client.get(f"{P}/auth/me", headers=hd).status_code == 401
    assert client.post(f"{P}/auth/refresh", json={"refresh_token": t["refresh_token"]}).status_code == 401
    assert login(client, {**u, "password": new})["user"]["user_id"] == u["user_id"]


# ------------------------------------------------------------------------------------------- RBAC

def test_admin_only_endpoints(client, users):
    for role in ("analyst", "executive", "data_scientist"):
        hd = h(client, users, role)
        for path in ("/users", "/audit"):
            r = client.get(P + path, headers=hd)
            assert r.status_code == 403 and r.json()["error"]["code"] == "forbidden"
    assert client.get(f"{P}/users", headers=h(client, users, "admin")).status_code == 200
    a = client.get(f"{P}/audit?action=login&page_size=5", headers=h(client, users, "admin")).json()
    assert a["meta"]["applied_filters"] == {"action": "login"} and all(r["action"] == "login" for r in a["data"])


def test_user_admin_and_deactivation_applies_at_once(client, users):
    adm = h(client, users, "admin")
    weak = client.post(f"{P}/users", headers=adm, json={"email": f"apitest.w.{TAG}@example.com", "password": "abc",
                                                        "role": "analyst"})
    assert weak.status_code == 422
    pw = secrets.token_urlsafe(18)
    r = client.post(f"{P}/users", headers=adm, json={"email": f"apitest.New.{TAG}@example.com", "password": pw,
                                                     "role": "analyst"})
    assert r.status_code == 201 and r.json()["email"] == f"apitest.new.{TAG}@example.com"
    dup = client.post(f"{P}/users", headers=adm, json={"email": f"apitest.new.{TAG}@example.com", "password": pw,
                                                       "role": "analyst"})
    assert dup.status_code == 409
    new = r.json()
    t = login(client, {**new, "password": pw})
    hd = {"Authorization": f"Bearer {t['access_token']}"}
    assert client.get(f"{P}/auth/me", headers=hd).status_code == 200
    assert client.patch(f"{P}/users/{new['user_id']}", headers=adm, json={"is_active": False}).json()["is_active"] is False
    assert client.get(f"{P}/auth/me", headers=hd).status_code == 401
    me = users["admin"]["user_id"]
    assert client.patch(f"{P}/users/{me}", headers=adm, json={"role": "analyst"}).status_code == 409
    assert client.patch(f"{P}/users/{me}", headers=adm, json={"role": "bogus"}).status_code == 422
    assert client.patch(f"{P}/users/999999999", headers=adm, json={"full_name": "x"}).status_code == 404


def test_role_change_applies_to_existing_token(client, users):
    adm = h(client, users, "admin")
    u = new_user("admin", "r")
    hd = {"Authorization": f"Bearer {login(client, u)['access_token']}"}
    assert client.get(f"{P}/users", headers=hd).status_code == 200
    client.patch(f"{P}/users/{u['user_id']}", headers=adm, json={"role": "analyst"})
    assert client.get(f"{P}/users", headers=hd).status_code == 403


def test_permissions_listing(client, users):
    r = client.get(f"{P}/meta/permissions", headers=h(client, users, "analyst")).json()["data"]
    by = {(x["method"], x["path"]): x for x in r}
    assert by[("GET", f"{P}/users")]["roles"] == ["admin"] and not by[("GET", f"{P}/users")]["allowed_for_you"]
    assert by[("GET", f"{P}/health")]["roles"] == "public"
    assert all(x["roles"] for x in r)


# ------------------------------------------------------------------------------------------- reads

def test_kpis_with_filters_and_origin(client, users):
    hd = h(client, users, "executive")
    r = client.get(f"{P}/kpis", headers=hd).json()
    keys = {k["key"]: k for k in r["data"]}
    assert {"otd_pct", "supplier_risk_index", "high_risk_shipments", "estimated_disruption_exposure"} <= set(keys)
    assert keys["high_risk_shipments"]["available"] and keys["high_risk_shipments"]["value"] >= 0
    assert all(k["data_origin"] in ("real", "synthetic", "derived", "mixed") for k in r["data"])
    f = client.get(f"{P}/kpis?market=Europe&risk_category=high", headers=hd).json()
    assert f["meta"]["applied_filters"] == {"market": "Europe"} and f["meta"]["ignored_filters"] == ["risk_category"]
    eu = {k["key"]: k["value"] for k in f["data"]}
    assert eu["total_shipments"] < keys["total_shipments"]["value"]
    assert client.get(f"{P}/kpis?date_from=2018-01-01&date_to=2017-01-01", headers=hd).status_code == 422
    m = client.get(f"{P}/kpis/monthly?date_from=2017-01-01", headers=hd).json()
    assert m["data"] and all(x["order_month"] >= "2017-01-01" for x in m["data"])


def test_shipments_list_paging_sort_search_csv(client, users):
    hd = h(client, users, "logistics_manager")
    base = f"{P}/shipments?market=Europe&shipping_mode=Same Day&page_size=5&sort=-order_value"
    r = client.get(base, headers=hd).json()
    assert len(r["data"]) == 5 and r["meta"]["total"] > 5 and r["meta"]["page_size"] == 5
    vals = [x["order_value"] for x in r["data"]]
    assert vals == sorted(vals, reverse=True)
    assert all(x["market"] == "Europe" and x["shipping_mode"] == "Same Day" for x in r["data"])
    assert "orders_dates_status" in r["meta"]["data_origin"]
    p2 = client.get(base + "&page=2", headers=hd).json()
    assert not {x["shipment_id"] for x in r["data"]} & {x["shipment_id"] for x in p2["data"]}
    sid = r["data"][0]["shipment_id"]
    assert client.get(f"{P}/shipments?q={sid}", headers=hd).json()["data"][0]["shipment_id"] == sid
    scored = client.get(f"{P}/shipments?scored_only=true&risk_category=high&page_size=3", headers=hd).json()
    assert scored["meta"]["total"] > 0 and all(x["risk_band"] == "high" for x in scored["data"])
    assert client.get(f"{P}/shipments?sort=password", headers=hd).status_code == 422
    assert client.get(f"{P}/shipments?page_size=1000", headers=hd).status_code == 422
    csv = client.get(f"{P}/shipments?market=Europe&shipping_mode=Same Day&format=csv&sort=shipment_id", headers=hd)
    assert csv.status_code == 200 and csv.headers["content-type"].startswith("text/csv")
    lines = csv.text.strip().splitlines()
    assert lines[0].startswith("shipment_id,") and len(lines) - 1 == r["meta"]["total"]


def test_shipment_detail_and_live_score(client, users):
    hd = h(client, users, "logistics_manager")
    sid = q("""SELECT p.shipment_id FROM ml.risk_predictions p JOIN ml.model_registry m USING (model_id)
               WHERE m.name = 'shipment_delay' AND m.stage = 'production' ORDER BY p.shipment_id LIMIT 1""")[0]["shipment_id"]
    d = client.get(f"{P}/shipments/{sid}", headers=hd).json()["data"]
    assert d["events"] and d["predictions"] and d["shipment_id"] == sid
    s = client.get(f"{P}/shipments/{sid}/score", headers=hd).json()["data"]
    stored = [x for x in d["predictions"] if x["model"] == "shipment_delay"][0]
    assert abs(s["probability"] - stored["probability"]) < 1e-3       # the live score reproduces the stored one
    assert s["top_features"] and s["model"]["stage"] == "production"
    assert client.get(f"{P}/shipments/999999999", headers=hd).status_code == 404
    assert client.get(f"{P}/shipments/999999999/score", headers=hd).status_code == 404


def test_suppliers(client, users):
    hd = h(client, users, "procurement_manager")
    r = client.get(f"{P}/suppliers?risk_category=critical", headers=hd).json()
    assert r["meta"]["total"] >= 1 and all(x["risk_category"] == "critical" for x in r["data"])
    sid = r["data"][0]["supplier_id"]
    d = client.get(f"{P}/suppliers/{sid}", headers=hd).json()["data"]
    assert d["history"] and d["products"] and d["components"]
    perf = client.get(f"{P}/suppliers/{sid}/performance?date_from=2017-01-01", headers=hd).json()
    assert perf["data"] and all(x["po_month"] >= "2017-01-01" for x in perf["data"])
    early = client.get(f"{P}/suppliers?date_to=2016-06-30&page_size=200", headers=hd).json()
    assert all(x["as_of_date"] is None or x["as_of_date"] <= "2016-06-30" for x in early["data"])
    assert client.get(f"{P}/suppliers/999999", headers=hd).status_code == 404


def test_inventory_forecasts_network(client, users):
    hd = h(client, users, "inventory_planner")
    pol = client.get(f"{P}/inventory/policy?min_stockout_probability=0.2", headers=hd).json()
    assert pol["data"] and all(x["stockout_probability"] >= 0.2 for x in pol["data"])
    assert client.get(f"{P}/forecasts?page_size=10", headers=hd).json()["meta"]["total"] > 0
    assert client.get(f"{P}/inventory/positions?page_size=5", headers=hd).status_code == 200
    assert client.get(f"{P}/inventory/transfers", headers=hd).status_code == 200
    g = client.get(f"{P}/network/graph", headers=hd).json()["data"]
    assert len(g["nodes"]) == 82 and len(g["edges"]) > 600
    region = next(n for n in g["nodes"] if n["type"] == "region")
    sup = next(n for n in g["nodes"] if n["type"] == "supplier")
    paths = client.get(f"{P}/network/paths", headers=hd, params={"source": sup["id"], "target": region["id"]}).json()["data"]
    assert paths["paths"] and paths["paths"][0]["legs"]
    assert client.get(f"{P}/network/paths", headers=hd, params={"source": "S:0", "target": region["id"]}).status_code == 404
    dis = client.get(f"{P}/network/disruption", headers=hd, params={"carriers": "C:4"}).json()["data"]
    assert 0 <= dis["share_units_lost"] <= 1 and "largest_lost_flows" in dis
    assert client.get(f"{P}/network/disruption", headers=hd).status_code == 422
    nodes = client.get(f"{P}/network/nodes?node_type=warehouse", headers=hd).json()
    assert nodes["data"] and all(x["node_type"] == "warehouse" for x in nodes["data"])


def test_optimization_and_models(client, users):
    hd = h(client, users, "analyst")
    runs = client.get(f"{P}/optimization/runs?page_size=3", headers=hd).json()
    assert runs["meta"]["total"] > 0
    rid = runs["data"][0]["run_id"]
    assert client.get(f"{P}/optimization/runs/{rid}", headers=hd).json()["data"]["run_id"] == rid
    assert client.get(f"{P}/optimization/recommendations?status=proposed", headers=hd).status_code == 200
    bad = client.post(f"{P}/optimization/recommendations/decision", headers=hd, json={"rec_ids": [1], "decision": "approved"})
    assert bad.status_code == 403
    nf = client.post(f"{P}/optimization/recommendations/decision", headers=h(client, users, "procurement_manager"),
                     json={"rec_ids": [999999999], "decision": "approved"})
    assert nf.status_code == 404
    m = client.get(f"{P}/models", headers=hd).json()["data"]
    assert any(x["name"] == "shipment_delay" and x["stage"] == "production" for x in m)
    one = client.get(f"{P}/models/{m[0]['model_id']}", headers=hd).json()["data"]
    assert "artifact_path" not in one["metrics"]
    b = client.get(f"{P}/models/monitoring/batches", headers=hd)
    assert b.status_code == 200 and b.json()["data"]


def test_meta_filters(client, users):
    d = client.get(f"{P}/meta/filters", headers=h(client, users, "analyst")).json()["data"]
    assert "Europe" in d["market"] and len(d["warehouses"]) == 15 and d["order_dates"]["max"].startswith("2018-01")


# ------------------------------------------------------------------------------------------- alerts

@pytest.fixture
def test_alert():
    fp = f"route_disruption|lane:apitest-{uuid.uuid4().hex[:8]}|z"
    with _engine.begin() as c:
        aid = c.execute(text("""INSERT INTO app.alerts (alert_type, severity, fingerprint, entity_type, entity_id, title,
                                as_of_date, priority) VALUES ('route_disruption', 'high', :f, 'lane', 'apitest', 'API test alert',
                                '2030-01-07', 30) RETURNING alert_id"""), {"f": fp}).scalar_one()
    yield aid
    with _engine.begin() as c:
        c.execute(text("DELETE FROM app.approval_requests WHERE action_type = 'review_alert' AND entity_id = :e"), {"e": str(aid)})
        c.execute(text("DELETE FROM app.alert_events WHERE alert_id = :a"), {"a": aid})
        c.execute(text("DELETE FROM app.alerts WHERE alert_id = :a"), {"a": aid})


def test_alert_lifecycle_permissions_and_audit(client, users, test_alert):
    lm, pm = h(client, users, "logistics_manager"), h(client, users, "procurement_manager")
    assert client.get(f"{P}/alerts/{test_alert}", headers=pm).json()["data"]["you_may_act"] is False
    # a procurement manager may not act on route alerts; an analyst may not act on any
    assert client.post(f"{P}/alerts/{test_alert}/acknowledge", headers=pm, json={}).status_code == 403
    assert client.post(f"{P}/alerts/{test_alert}/acknowledge", headers=h(client, users, "analyst"), json={}).status_code == 403
    ack = client.post(f"{P}/alerts/{test_alert}/acknowledge", headers=lm, json={"note": "looking"})
    assert ack.json()["status"] == "acknowledged"
    assert client.post(f"{P}/alerts/{test_alert}/acknowledge", headers=lm, json={}).status_code == 409
    assert client.post(f"{P}/alerts/{test_alert}/resolve", headers=lm, json={"note": ""}).status_code == 422
    esc = client.post(f"{P}/alerts/{test_alert}/escalate", headers=lm, json={"note": "needs a decision"})
    assert esc.status_code == 200
    assert client.post(f"{P}/alerts/{test_alert}/escalate", headers=lm, json={}).status_code == 409
    rid = esc.json()["request_id"]
    # nobody decides their own request; the admin may, once
    assert client.post(f"{P}/approvals/{rid}/decision", headers=lm, json={"decision": "approved"}).status_code == 403
    adm = h(client, users, "admin")
    ok = client.post(f"{P}/approvals/{rid}/decision", headers=adm, json={"decision": "approved", "note": "ok"})
    assert ok.status_code == 200 and ok.json()["status"] == "approved"
    assert client.post(f"{P}/approvals/{rid}/decision", headers=adm, json={"decision": "rejected"}).status_code == 409
    res = client.post(f"{P}/alerts/{test_alert}/resolve", headers=lm, json={"note": "carrier swapped"})
    assert res.json()["status"] == "resolved"
    events = [e["event"] for e in client.get(f"{P}/alerts/{test_alert}", headers=lm).json()["data"]["events"]]
    assert "acknowledged" in events and "resolved" in events
    acts = {r["action"] for r in q("""SELECT action FROM app.audit_logs WHERE (entity_type = 'alert' AND entity_id = :a)
                                      OR (entity_type = 'approval_request' AND entity_id = :r)""", a=str(test_alert), r=str(rid))}
    assert {"alert_acknowledged", "alert_resolved", "request_approved"} <= acts
    assert client.get(f"{P}/alerts/999999999", headers=lm).status_code == 404


def test_alert_list_and_thresholds(client, users):
    hd = h(client, users, "executive")
    r = client.get(f"{P}/alerts?severity=critical", headers=hd).json()
    assert r["data"] and all(x["severity"] == "critical" and x["status"] != "resolved" for x in r["data"])
    pr = [x["priority"] for x in client.get(f"{P}/alerts?page_size=50", headers=hd).json()["data"]]
    assert pr == sorted(pr, reverse=True)
    assert client.get(f"{P}/alerts/summary", headers=hd).status_code == 200
    s = client.get(f"{P}/alerts/settings", headers=hd).json()["data"]
    assert s["thresholds"]["stockout_risk"]
    rule, key = "route_disruption", "min_recent_shipments"
    assert client.put(f"{P}/alerts/settings/{rule}/{key}", headers=hd, json={"value": 40}).status_code == 403
    adm = h(client, users, "admin")
    assert client.put(f"{P}/alerts/settings/{rule}/{key}", headers=adm, json={"value": -1}).status_code == 409
    ok = client.put(f"{P}/alerts/settings/{rule}/{key}", headers=adm, json={"value": 40})
    assert ok.status_code == 200 and ok.json()["to"] == 40
    back = client.put(f"{P}/alerts/settings/{rule}/{key}", headers=adm, json={"value": None})
    assert back.json()["to"] == s["defaults"][rule][key]
    assert client.put(f"{P}/alerts/settings/nope/x", headers=adm, json={"value": 1}).status_code == 404


def test_alert_run_admin_only(client, users):
    assert client.post(f"{P}/alerts/run", headers=h(client, users, "executive"), json={}).status_code == 403
    assert client.post(f"{P}/alerts/run", headers=h(client, users, "admin"), json={"as_of": "18-1-1"}).status_code == 422


# ------------------------------------------------------------------------------------------- scenarios

def test_scenarios_simulate_reuse_and_submit(client, users):
    hd = h(client, users, "procurement_manager")
    t = client.get(f"{P}/scenarios/templates", headers=hd).json()["data"]
    spec = next(x for x in t["templates"] if x["name"] == "Demand +20%")
    r = client.post(f"{P}/scenarios/simulate", headers=hd, json={"spec": spec})
    assert r.status_code == 200
    d = r.json()["data"]
    assert d["reused"] is True and d["status"] == "ok" and d["impact"]
    sid = d["scenario_id"]
    assert client.get(f"{P}/scenarios/{sid}", headers=hd).json()["data"]["impact"] == d["impact"]
    bad = client.post(f"{P}/scenarios/simulate", headers=hd,
                      json={"spec": {"name": "x", "shocks": [{"type": "demand_change", "pct": 5000}]}})
    assert bad.status_code == 422
    assert client.post(f"{P}/scenarios/simulate", headers=h(client, users, "data_scientist"), json={"spec": spec}).status_code == 403
    sub = client.post(f"{P}/scenarios/{sid}/submit", headers=hd, json={"note": "API test"})
    assert sub.status_code == 200
    assert client.post(f"{P}/scenarios/{sid}/submit", headers=hd, json={}).status_code == 409
    assert client.post(f"{P}/scenarios/{sid}/submit", headers=h(client, users, "analyst"), json={}).status_code == 403
    rid = sub.json()["request_id"]
    assert rid in [x["request_id"] for x in client.get(f"{P}/approvals?mine=true", headers=hd).json()["data"]]
    assert client.get(f"{P}/approvals/{rid}", headers=hd).json()["data"]["you_may_decide"] is False
    w = client.post(f"{P}/approvals/{rid}/decision", headers=hd, json={"decision": "withdrawn"})
    assert w.json()["status"] == "withdrawn"
    assert client.get(f"{P}/scenarios/999999999", headers=hd).status_code == 404


# ------------------------------------------------------------------------------------------- AI

def test_agent_and_knowledge_without_llm(client, users, monkeypatch):
    monkeypatch.setattr(assistant, "_client", lambda use_llm=True: None)
    hd = h(client, users, "executive")
    r = client.post(f"{P}/agents/ask", headers=hd, json={"question": "What if demand increases by 20%?", "use_llm": False})
    assert r.status_code == 200
    d = r.json()["data"]
    assert d["trace_id"] and d["tool_calls"] >= 1 and any(e["tool"] == "simulate_scenario" for e in d["evidence"])
    tr = client.get(f"{P}/agents/traces/{d['trace_id']}", headers=hd).json()["data"]
    assert tr["question"] == "What if demand increases by 20%?"
    # another business role may not read an executive's trace; an analyst may
    assert client.get(f"{P}/agents/traces/{d['trace_id']}", headers=h(client, users, "inventory_planner")).status_code == 403
    assert client.get(f"{P}/agents/traces/{d['trace_id']}", headers=h(client, users, "analyst")).status_code == 200
    k = client.post(f"{P}/knowledge/ask", headers=h(client, users, "procurement_manager"),
                    json={"question": "What is the payment term in the contract with supplier S-115?"})
    assert k.status_code == 200 and k.json()["data"]["answer"]
    assert client.post(f"{P}/agents/ask", headers=hd, json={"question": "hi"}).status_code == 422
    assert client.post(f"{P}/agents/ask", headers=hd, json={"question": "x" * 2000}).status_code == 422
    assert client.post(f"{P}/agents/ask", headers=hd, json={"question": "What is our OTD?", "extra": 1}).status_code == 422


def test_ai_rate_limit(client, users, monkeypatch):
    monkeypatch.setattr(assistant, "_client", lambda use_llm=True: None)
    hd = h(client, users, "analyst")
    codes = [client.post(f"{P}/knowledge/ask", headers=hd, json={"question": "What is the returns policy?"}).status_code
             for _ in range(11)]
    assert codes[:10] == [200] * 10 and codes[10] == 429


def test_error_shape_and_request_id(client, users):
    r = client.get(f"{P}/shipments?page=0", headers={**h(client, users, "analyst"), "X-Request-ID": "test-req-12345"})
    assert r.status_code == 422
    b = r.json()
    assert b["error"]["code"] == "validation_error" and b["error"]["details"][0]["field"]
    assert b["request_id"] == "test-req-12345" == r.headers["X-Request-ID"]
    assert "Traceback" not in r.text


def test_cors(client):
    ok = client.options(f"{P}/kpis", headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "GET"})
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:3000"
    bad = client.options(f"{P}/kpis", headers={"Origin": "http://evil.example", "Access-Control-Request-Method": "GET"})
    assert "access-control-allow-origin" not in bad.headers


def test_create_user_script_password_sources(monkeypatch):
    """The script takes the password from stdin or the environment, works from any folder, and never prints it."""
    import subprocess
    import sys
    from pathlib import Path
    script = str(Path(__file__).resolve().parents[1] / "scripts" / "create_user.py")
    pw = secrets.token_urlsafe(18)
    emails = [f"apitest.cli{i}.{uuid.uuid4().hex[:8]}@example.com" for i in (1, 2, 3)]
    env = {k: v for k, v in os.environ.items() if k != "NEXUS_NEW_USER_PASSWORD"}

    def run(email, *extra, stdin="", **more):
        return subprocess.run([sys.executable, script, "--email", email, "--role", "analyst", *extra], input=stdin,
                              capture_output=True, text=True, timeout=90, env={**env, **more}, cwd=Path.home())
    try:
        a = run(emails[0], "--password-stdin", stdin=pw + "\n")
        b = run(emails[1], NEXUS_NEW_USER_PASSWORD=pw)
        weak = run(emails[2], NEXUS_NEW_USER_PASSWORD="short")
        assert a.returncode == 0 and b.returncode == 0, a.stderr + b.stderr
        assert weak.returncode != 0 and "not created" in weak.stderr
        assert pw not in a.stdout + a.stderr + b.stdout + b.stderr
        assert auth_svc.login(_engine, emails[1], pw, None, None)
    finally:
        ids = [x["user_id"] for x in q("SELECT user_id FROM app.users WHERE email = ANY(:e)", e=emails)]
        with _engine.begin() as c:
            c.execute(text("DELETE FROM app.audit_logs WHERE user_id = ANY(:u)"), {"u": ids})
            c.execute(text("DELETE FROM app.users WHERE user_id = ANY(:u)"), {"u": ids})


# ------------------------------------------------------------------------------------------- Phase 14 additions

def test_every_get_endpoint_answers(client, app, users):
    """Calls each GET route without path parameters as an admin: no 5xx, and lists also search, sort and export."""
    from backend.app.api.deps import api_routes
    hd = h(client, users, "admin")
    need = {"/network/paths": {"source": "S:1", "target": "R:Canada"}, "/network/disruption": {"carriers": "C:4"},
            "/suppliers/compare": {"ids": [1, 2]}}
    lists = 0
    for method, path, _ in api_routes(app):
        if method != "GET" or "{" in path:
            continue
        params = need.get(path.removeprefix(P), {})
        r = client.get(path, headers=hd, params=params)
        assert r.status_code == 200, (path, r.text[:200])
        meta = r.json().get("meta", {}) if isinstance(r.json(), dict) else {}
        if "page_size" in meta:
            lists += 1
            assert client.get(path, headers=hd, params={"q": "S-1"}).status_code == 200, path
            assert client.get(path, headers=hd, params={"format": "csv"}).status_code == 200, path
    assert lists >= 12


def test_trend_and_regions(client, users):
    hd = h(client, users, "executive")
    m = client.get(f"{P}/kpis/trend?grain=month", headers=hd).json()["data"]
    stored = client.get(f"{P}/kpis/monthly", headers=hd).json()["data"]
    assert [(x["period"], x["shipments"], x["otd_pct"]) for x in m] == \
           [(x["order_month"], x["total_shipments"], x["otd_pct"]) for x in stored]
    w = client.get(f"{P}/kpis/trend?grain=week&market=Europe&product_id=1", headers=hd).json()
    assert w["meta"]["applied_filters"] == {"market": "Europe"} and w["meta"]["ignored_filters"] == ["product_id"]
    assert 0 < sum(x["shipments"] for x in w["data"]) < sum(x["shipments"] for x in m)
    g = client.get(f"{P}/kpis/regions", headers=hd).json()["data"]
    assert len(g) == 23 and sum(x["shipments"] for x in g) == sum(x["shipments"] for x in m)
    assert all(-90 <= x["lat"] <= 90 and -180 <= x["lon"] <= 180 for x in g)
    assert client.get(f"{P}/kpis/trend?grain=day", headers=hd).status_code == 422


def test_supplier_method_compare_and_alternatives(client, users):
    hd = h(client, users, "procurement_manager")
    me = client.get(f"{P}/suppliers/method", headers=hd).json()["data"]
    assert abs(sum(x["weight"] for x in me["reliability"].values()) - 1) < 1e-9
    c = client.get(f"{P}/suppliers/compare", headers=hd, params={"ids": [15, 1, 15]}).json()["data"]
    assert [x["supplier_id"] for x in c] == [15, 1] and 0 <= c[0]["kpis"]["otd"] <= 1
    assert client.get(f"{P}/suppliers/compare", headers=hd, params={"ids": [1, 2, 3, 4, 5]}).status_code == 422
    assert client.get(f"{P}/suppliers/compare", headers=hd, params={"ids": [99999]}).status_code == 404
    a = client.get(f"{P}/suppliers/alternatives/502", headers=hd).json()["data"]
    assert a and [x["risk_score"] for x in a] == sorted(x["risk_score"] for x in a)
    assert client.get(f"{P}/suppliers/alternatives/999999", headers=hd).status_code == 404


def test_forecast_products_and_series(client, users):
    hd = h(client, users, "inventory_planner")
    rows = client.get(f"{P}/forecasts/products?page_size=200", headers=hd).json()["data"]
    assert rows and all(x["units_30d"] <= x["units_60d"] + 1e-9 <= x["units_90d"] + 2e-9 for x in rows)
    s = client.get(f"{P}/forecasts/{rows[0]['product_id']}/series?weeks=30", headers=hd).json()["data"]
    assert len(s["history"]) == 30 and len(s["forecast"]) == 13
    assert s["history"][-1]["week"] < s["forecast"][0]["week"]
    assert abs(sum(x["yhat"] for x in s["forecast"]) - rows[0]["units_90d"]) < 1e-6
    assert client.get(f"{P}/forecasts/999999/series", headers=hd).status_code == 404


def test_executive_report_and_pdf(client, users):
    j = client.post(f"{P}/reports/executive", headers=h(client, users, "executive"), json={"use_llm": False})
    assert j.status_code == 200 and j.json()["data"]["summary"] and len(j.json()["data"]["sections"]) >= 8
    r = client.post(f"{P}/reports/executive/pdf", headers=h(client, users, "executive"), json={"use_llm": False})
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf" and r.content[:5] == b"%PDF-"
    assert client.post(f"{P}/reports/executive/pdf", headers=h(client, users, "inventory_planner"), json={}).status_code == 403


def test_every_threshold_accepts_its_own_default(client, users):
    """min_risk_increase (10 points) used to be refused as 'a share and must be at most 1'."""
    hd = h(client, users, "admin")
    d = client.get(f"{P}/alerts/settings", headers=hd).json()["data"]["defaults"]
    for rule, keys in d.items():
        for k, v in keys.items():
            r = client.put(f"{P}/alerts/settings/{rule}/{k}", headers=hd, json={"value": v})
            assert r.status_code == 200, (rule, k, r.text)
            assert client.put(f"{P}/alerts/settings/{rule}/{k}", headers=hd, json={"value": None}).status_code == 200
    assert client.put(f"{P}/alerts/settings/supplier_deterioration/min_risk_increase", headers=hd, json={"value": 101}).status_code in (409, 422)
    assert client.put(f"{P}/alerts/settings/stockout_risk/high_probability", headers=hd, json={"value": 1.5}).status_code in (409, 422)
