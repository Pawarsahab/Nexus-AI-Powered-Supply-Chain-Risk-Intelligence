"""The deployment files (Phase 16): settings, Docker Compose, schedule, the API's database login and the job record."""

import os
import re
import subprocess
import sys
import uuid

import pytest
import yaml
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError, ProgrammingError

from backend.app.core.config import ROOT, Settings

sys.path.insert(0, str(ROOT / "scripts"))
import init_env

try:
    from backend.app.database.session import get_engine

    with get_engine().connect() as _c:
        _ready = _c.execute(text("SELECT to_regclass('app.job_runs') IS NOT NULL")).scalar_one()
except Exception:
    _ready = False

needs_db = pytest.mark.skipif(not _ready, reason="needs the database at migration 0011")


class Loader(yaml.SafeLoader):
    """Compose's own tag, used to remove a port in the production file."""


Loader.add_constructor("!reset", lambda loader, node: [])


def compose(name: str) -> dict:
    return yaml.load((ROOT / name).read_text(encoding="utf-8"), Loader)


# ------------------------------------------------------------------------------- settings

def test_new_env_file_gets_strong_secrets_and_a_second_run_changes_nothing():
    example = (ROOT / ".env.example").read_text(encoding="utf-8")
    first, _, generated = init_env.complete(example, "")
    assert set(generated) == set(init_env.GENERATED)
    values = dict(m.groups() for m in map(init_env.LINE.match, first.splitlines()) if m)
    assert all(len(values[k]) >= 32 for k in init_env.GENERATED)
    assert init_env.complete(example, first) == (first, [], [])


def test_existing_env_file_keeps_its_values():
    example = (ROOT / ".env.example").read_text(encoding="utf-8")
    text_, added, generated = init_env.complete(example, "POSTGRES_PASSWORD=mine\nGROQ_API_KEY=key\n")
    assert "POSTGRES_PASSWORD=mine\n" in text_ and "GROQ_API_KEY=key\n" in text_ and "POSTGRES_PASSWORD" not in generated
    assert "NEXUS_DB_APP_PASSWORD" in added and text_.count("GROQ_API_KEY=") == 1


def test_every_setting_compose_reads_is_in_the_example():
    used = {v for f in ("docker-compose.yml", "docker-compose.prod.yml")
            for v in re.findall(r"(?<!\$)\$\{([A-Z_]+)", (ROOT / f).read_text(encoding="utf-8"))}
    known = {m[1] for m in map(init_env.LINE.match, (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()) if m}
    only_for_tests = {"NEXUS_DB_CONTAINER", "NEXUS_HTTP_PORT", "NEXUS_HTTPS_PORT"}
    assert used - known - only_for_tests - {"NEXUS_COOKIE_SECURE", "NEXUS_TRUST_PROXY"} == set()


def test_password_with_url_characters_reaches_the_database_unchanged():
    s = Settings("db", 5432, "nexus", "nexus", "p@ss/w:rd#1%", 42, 1000)
    assert make_url(s.database_url).password == "p@ss/w:rd#1%" and make_url(s.database_url).host == "db"


# ------------------------------------------------------------------------------- Docker Compose

def test_one_command_starts_every_part_in_order():
    s = compose("docker-compose.yml")["services"]
    assert set(s) == {"db", "setup", "api", "web", "worker", "backup"}
    assert s["setup"]["depends_on"]["db"]["condition"] == "service_healthy"
    for name in ("api", "worker", "backup"):
        assert s[name]["depends_on"]["setup"]["condition"] == "service_completed_successfully"
    assert s["web"]["depends_on"]["api"]["condition"] == "service_healthy"


def test_no_port_is_open_to_the_network_except_the_https_proxy():
    for s in compose("docker-compose.yml")["services"].values():
        assert all(p.startswith("127.0.0.1:") for p in s.get("ports", []))
    prod = compose("docker-compose.prod.yml")["services"]
    assert [k for k, s in prod.items() if s.get("ports")] == ["proxy"]
    assert prod["web"]["environment"] == {"NEXUS_COOKIE_SECURE": "1", "NEXUS_TRUST_PROXY": "1"}
    assert prod["api"]["environment"]["NEXUS_ENV"] == "production"


def test_api_container_never_gets_the_owner_login():
    env = compose("docker-compose.yml")["services"]["api"]["environment"]
    assert env["POSTGRES_USER"] == "nexus_api" and "NEXUS_DB_APP_PASSWORD" in env["POSTGRES_PASSWORD"]


def test_images_run_without_root_and_contain_no_secrets():
    for f, user in (("api", "nexus"), ("web", "node")):
        lines = (ROOT / "docker" / f"{f}.Dockerfile").read_text(encoding="utf-8").splitlines()
        assert [ln for ln in lines if ln.startswith("USER ")][-1] == f"USER {user}"
    ignore = (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    assert ignore[1] == "*" and "**/.env*" in ignore and "!data" not in ignore


def test_images_copy_only_what_a_fresh_clone_has():
    """Git keeps no empty folders: the website image once copied one and could not be built from a clone."""
    stored = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.splitlines()
    for f in ("api", "web"):
        for ln in (ROOT / "docker" / f"{f}.Dockerfile").read_text(encoding="utf-8").splitlines():
            if not ln.startswith("COPY "):
                continue
            for src in ln.split()[1:-1]:
                if "/.next/" in src or src.startswith("--from"):
                    continue
                src = src.replace("/web/", "frontend/", 1) if src.startswith("/web/") else src
                assert any(x == src or x.startswith(f"{src}/") for x in stored), f"{f}: {src} is not in the repository"


def test_production_requirements_are_exact():
    lines = [ln for ln in (ROOT / "backend" / "requirements.txt").read_text(encoding="utf-8").splitlines() if ln and ln[0] != "#"]
    assert all(re.fullmatch(r"[A-Za-z0-9_.-]+==[\w.]+", ln) for ln in lines)
    names = {re.split("==", ln)[0].lower().replace("_", "-") for ln in lines}
    loose = [ln for ln in (ROOT / "requirements-data.txt").read_text(encoding="utf-8").splitlines() if ln and ln[0] != "#"]
    assert {re.split(r"[\[>=]", ln)[0].lower() for ln in loose} - names == {"pytest"}


def test_every_link_in_the_guides_leads_somewhere():
    broken = []
    for f in [ROOT / "README.md", *(ROOT / "docs").rglob("*.md"), ROOT / "frontend" / "README.md"]:
        for target in re.findall(r"\]\(([^)\s]+)\)", f.read_text(encoding="utf-8")):
            if not re.match(r"https?:|#|mailto:", target) and not (f.parent / target.split("#")[0]).exists():
                broken.append(f"{f.relative_to(ROOT)}: {target}")
    assert broken == []


# ------------------------------------------------------------------------------- jobs

def test_schedule_is_valid_and_never_retrains():
    from backend.app.worker import build, load_schedule
    cfg = load_schedule()
    assert {j.id for j in build(cfg).get_jobs()} == {*cfg["jobs"], "heartbeat"}
    assert not any("train" in j["command"][0] or "forecast" in j["command"][0] for j in cfg["jobs"].values())


@needs_db
def test_job_is_recorded_and_never_runs_twice_at_once():
    from backend.app.jobs import run_job
    name = f"pytest-{uuid.uuid4().hex[:8]}"
    eng = get_engine()
    try:
        inner = []
        assert run_job(eng, name, [], runner=lambda c, t: (inner.append(run_job(eng, name, [], runner=lambda c, t: (0, ""))), (0, "fine"))[1]) == "succeeded"
        assert inner == ["skipped"]

        def broken(c, t):
            raise RuntimeError("boom")
        assert run_job(eng, name, [], runner=broken) == "failed"
        with eng.connect() as c:
            rows = [tuple(r) for r in c.execute(text("SELECT status, detail FROM app.job_runs WHERE job = :j ORDER BY run_id"), {"j": name})]
        assert rows == [("succeeded", "fine"), ("failed", "RuntimeError: boom")]
    finally:
        with eng.begin() as c:
            c.execute(text("DELETE FROM app.job_runs WHERE job = :j"), {"j": name})


def test_script_that_runs_too_long_is_stopped():
    from backend.app.jobs import run_script
    script = ROOT / "tests" / "_slow_script.py"
    script.write_text("import time; print('started', flush=True); time.sleep(60)", encoding="utf-8")
    try:
        code, detail = run_script([str(script)], timeout_s=5)
    finally:
        script.unlink()
    assert code != 0 and "time limit" in detail


# ------------------------------------------------------------------------------- the API's database login

@pytest.fixture(scope="module")
def api_login():
    """A throwaway login with the rights of nexus_api, made by the same code the setup uses."""
    from setup_system import app_login
    login, pw = f"nexus_test_{uuid.uuid4().hex[:8]}", uuid.uuid4().hex + "@/:#"
    owner = get_engine()
    app_login(owner, pw, login)
    url = make_url(owner.url.render_as_string(hide_password=False)).set(username=login, password=pw)
    eng = create_engine(url)
    yield eng
    eng.dispose()
    with owner.begin() as c:
        c.execute(text(f"DROP ROLE {login}"))


@needs_db
@pytest.mark.parametrize("sql", [
    "UPDATE app.audit_logs SET action = 'x'", "DELETE FROM app.audit_logs", "DELETE FROM app.users",
    "UPDATE core.order_items SET quantity = 1", "DELETE FROM core.orders", "INSERT INTO ml.model_registry (name, version, stage) VALUES ('x','x','production')",
    "UPDATE ml.risk_predictions SET probability = 0", "CREATE TABLE app.x (a int)", "DROP TABLE app.alerts", "CREATE ROLE x",
    "SELECT * FROM synthetic_truth.suppliers"])
def test_api_login_is_refused_what_the_api_never_does(api_login, sql):
    with pytest.raises(ProgrammingError), api_login.connect() as c:
        c.execute(text(sql))


@needs_db
def test_api_login_can_do_what_the_api_does(api_login):
    """Every table the API's code writes to accepts that write from this login (nothing is changed: WHERE false)."""
    code = "\n".join(f.read_text(encoding="utf-8") for d in ("api", "services", "alerts") for f in (ROOT / "backend/app" / d).rglob("*.py"))
    code += "\n".join((ROOT / "backend/app" / f).read_text(encoding="utf-8") for f in ("approvals.py", "rag/answer.py") if (ROOT / "backend/app" / f).exists())
    updates = set(re.findall(r"UPDATE (app\.\w+)", code)) | {"analytics.optimization_recommendations"}
    inserts = set(re.findall(r"INSERT INTO (app\.\w+)", code)) | {"app.agent_traces", "app.scenario_simulations", "rag.queries"}
    assert len(updates) >= 5 and len(inserts) >= 8
    with api_login.connect() as c:
        for t in updates:
            assert c.execute(text("SELECT has_table_privilege(:t, 'UPDATE')"), {"t": t}).scalar_one(), t
        for t in inserts:
            assert c.execute(text("SELECT has_table_privilege(:t, 'INSERT')"), {"t": t}).scalar_one(), t
        c.execute(text("SET ROLE nexus_readonly"))                 # the agents' tools switch to this role
        assert c.execute(text("SELECT count(*) FROM core.suppliers")).scalar_one() > 0


@needs_db
def test_wrong_password_is_refused(api_login):
    with pytest.raises(OperationalError):
        create_engine(api_login.url.set(password="wrong-password-123")).connect()


def test_setup_stops_when_the_login_password_is_missing():
    r = subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, 'scripts'); import setup_system as s;"
                        "s.wait_for_database = s.migrate = lambda *a: None; sys.argv = ['x']; s.main()"],
                       cwd=ROOT, env={**os.environ, "NEXUS_DB_APP_PASSWORD": "", "PYTHONPATH": str(ROOT)}, capture_output=True, text=True)
    assert r.returncode == 1 and "init_env.py" in r.stderr


@needs_db
def test_every_read_endpoint_works_with_the_api_login(api_login, monkeypatch):
    """The whole API on the restricted login: a right that is missing gives 503 or 500 here."""
    from fastapi.testclient import TestClient

    from backend.app.api import deps
    from backend.app.api.deps import api_routes
    from backend.app.core.ratelimit import limiter
    from backend.app.core.security import create_access_token
    from backend.app.main import create_app
    from backend.app.services import auth
    monkeypatch.setattr(deps, "get_api_engine", lambda kind="read": api_login)
    owner, email = get_engine(), f"pytest.{uuid.uuid4().hex[:8]}@example.com"
    user = auth.create_user(owner, email, uuid.uuid4().hex, "admin", "Test")
    try:
        app = create_app()
        with TestClient(app, raise_server_exceptions=False) as client:
            token = create_access_token(user["user_id"], "admin")
            token = token[0] if isinstance(token, tuple) else token
            tried = 0
            for method, path, _ in api_routes(app):
                if method != "GET":
                    continue
                limiter.reset()
                url = "/".join("1" if x.endswith("_id}") else "x" if x.startswith("{") else x for x in path.split("/"))
                r = client.get(url, headers={"Authorization": f"Bearer {token}"})
                assert r.status_code < 500 and r.status_code != 401, (path, r.status_code, r.text[:200])
                tried += 1
            assert tried > 40
    finally:
        with owner.begin() as c:
            c.execute(text("DELETE FROM app.audit_logs WHERE user_id = :u"), {"u": user["user_id"]})
            c.execute(text("DELETE FROM app.users WHERE user_id = :u"), {"u": user["user_id"]})
