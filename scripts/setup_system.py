"""Prepare a NEXUS installation: migrations, the API's database login, then every data and model step that is missing.

    python scripts/setup_system.py             # safe to run again: finished steps are skipped
    python scripts/setup_system.py --status    # show the steps, change nothing
    python scripts/setup_system.py --only-schema

`docker compose up` runs this before the API starts. On an empty database it downloads the public DataCo file (about 92 MB),
loads it, generates the synthetic supply side, trains the models and fills every page. Each step is recorded in app.job_runs.
"""

from __future__ import annotations

import argparse
import logging
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import psycopg
from sqlalchemy import Engine, text
from sqlalchemy.exc import OperationalError

from backend.app.core import logging as nexus_logging
from backend.app.database.session import get_engine
from backend.app.jobs import run_job

log = logging.getLogger("nexus.setup")
APP_LOGIN = "nexus_api"

# name, query that is true when the step's result is in the database, commands
STEPS: list[tuple[str, str, list[list[str]]]] = [
    ("load_data", "SELECT EXISTS (SELECT 1 FROM core.orders) AND EXISTS (SELECT 1 FROM core.purchase_orders)",
     [["scripts/download_data.py", "dataco"], ["scripts/run_etl.py"]]),
    ("train_delay_model", "SELECT EXISTS (SELECT 1 FROM ml.risk_predictions)", [["scripts/train_delay_model.py"]]),
    ("score_suppliers", "SELECT EXISTS (SELECT 1 FROM analytics.supplier_risk_scores)", [["scripts/score_suppliers.py"]]),
    ("forecast_demand", "SELECT EXISTS (SELECT 1 FROM analytics.inventory_policy)", [["scripts/forecast_demand.py"]]),
    ("analyse_network", "SELECT EXISTS (SELECT 1 FROM analytics.network_node_metrics)", [["scripts/analyse_network.py"]]),
    ("optimize", "SELECT EXISTS (SELECT 1 FROM analytics.optimization_runs)", [["scripts/optimize_supply_chain.py"]]),
    ("build_documents", "SELECT EXISTS (SELECT 1 FROM rag.chunks)", [["scripts/build_knowledge_base.py"]]),
    ("run_alerts", "SELECT EXISTS (SELECT 1 FROM app.alert_runs)", [["scripts/run_alerts.py", "--replay"]]),
    ("run_scenarios", "SELECT EXISTS (SELECT 1 FROM app.scenario_simulations WHERE scenario_type <> 'optimization')",
     [["scripts/run_scenarios.py"]]),
    ("monitor_models", "SELECT EXISTS (SELECT 1 FROM ml.monitoring_decisions)", [["scripts/monitor_models.py"]]),
]


def wait_for_database(engine: Engine, seconds: int = 60) -> None:
    end = time.monotonic() + seconds
    while True:
        try:
            with engine.connect():
                return
        except OperationalError as e:
            if "password authentication failed" in str(e):
                sys.exit("the database refused the password: POSTGRES_PASSWORD in .env differs from the one the database was created "
                         "with (see docs/deployment.md, Troubleshooting)")
            if time.monotonic() > end:
                sys.exit("the database does not answer; is the db service running?")
            time.sleep(2)


def migrate() -> None:
    r = subprocess.run([sys.executable, "-m", "alembic", "-c", "backend/alembic.ini", "upgrade", "head"], cwd=ROOT,
                       env={**os.environ, "PYTHONPATH": str(ROOT)}, capture_output=True, text=True)
    if r.returncode:
        print(r.stderr[-4000:], file=sys.stderr)
        sys.exit("a database migration failed; nothing after it was run")


def app_login(engine: Engine, password: str, login: str = APP_LOGIN) -> None:
    """Create the API's login, or give it the password now in .env. Only a SCRAM hash is sent to the server."""
    if len(password) < 16:
        sys.exit("NEXUS_DB_APP_PASSWORD needs at least 16 characters")
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as c:
        raw = c.connection.driver_connection
        assert isinstance(raw, psycopg.Connection)
        hashed = raw.pgconn.encrypt_password(password.encode(), login.encode(), b"scram-sha-256").decode()
        exists = c.execute(text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": login}).scalar()
        stmt = psycopg.sql.SQL("{verb} ROLE {login} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD {pw}").format(
            verb=psycopg.sql.SQL("ALTER" if exists else "CREATE"), login=psycopg.sql.Identifier(login), pw=psycopg.sql.Literal(hashed))
        raw.execute(stmt)
        raw.execute(psycopg.sql.SQL("GRANT nexus_app, nexus_readonly TO {}").format(psycopg.sql.Identifier(login)))


def state(engine: Engine) -> dict[str, bool]:
    """A step counts as done when its result exists and its last recorded run, if any, succeeded."""
    out = {}
    with engine.connect() as c:
        for name, done, _ in STEPS:
            last = c.execute(text("SELECT status FROM app.job_runs WHERE job = :j ORDER BY run_id DESC LIMIT 1"),
                             {"j": f"setup:{name}"}).scalar()
            out[name] = bool(c.execute(text(done)).scalar_one()) and last in (None, "succeeded")
    return out


def missing_model_files(engine: Engine) -> list[str]:
    with engine.connect() as c:
        paths = c.execute(text("""SELECT metrics->>'artifact_path' FROM ml.model_registry
                                  WHERE stage = 'production' AND metrics ? 'artifact_path'""")).scalars()
        return [p for p in paths if p and not (ROOT / p).exists()]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--only-schema", action="store_true")
    a = ap.parse_args()
    nexus_logging.setup(os.getenv("NEXUS_LOG_LEVEL", "INFO"))
    engine = get_engine()
    wait_for_database(engine)
    if a.status:
        for name, ok in state(engine).items():
            print(f"{'done   ' if ok else 'missing'} {name}")
        return
    migrate()
    log.info("database schema is up to date")
    pw = os.getenv("NEXUS_DB_APP_PASSWORD")
    if pw == "":                # Docker Compose passes it on empty when .env has none
        sys.exit("NEXUS_DB_APP_PASSWORD is not set in .env; run  python scripts/init_env.py  and start again")
    if pw:
        app_login(engine, pw)
        log.info("database login %s is ready", APP_LOGIN)
    if a.only_schema:
        return
    done = state(engine)
    for i, (name, _, commands) in enumerate(STEPS, 1):
        if done[name]:
            continue
        for cmd in commands:
            log.info("step %d of %d: %s", i, len(STEPS), " ".join(cmd))
            if run_job(engine, f"setup:{name}", cmd) != "succeeded":
                sys.exit(f"step {name} did not finish; the output above says why. Run the setup again to continue from this step.")
    lost = missing_model_files(engine)
    if lost:
        sys.exit(f"the database uses model files that are not on disk: {', '.join(lost)}. Restore the artifacts folder from the same "
                 "backup as the database (docs/deployment.md, Restore).")
    log.info("setup complete")


if __name__ == "__main__":
    main()
