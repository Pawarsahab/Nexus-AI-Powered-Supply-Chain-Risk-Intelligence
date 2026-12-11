"""The database design and its migrations (Phase 15): NFR-DATA-1, NFR-DATA-2, NFR-MAINT-3, NFR-REL-3."""

import datetime as dt
import os
import subprocess
import sys
import uuid

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError

try:
    from backend.app.core.config import ROOT
    from backend.app.database.session import get_engine, get_settings

    _engine = get_engine()
    with _engine.connect() as _c:
        _ready = _c.execute(text("SELECT to_regclass('ml.monitoring_results') IS NOT NULL")).scalar_one()
except Exception:
    _engine, _ready = None, False

pytestmark = pytest.mark.skipif(not _ready, reason="needs the database at migration 0010")


def rows(sql, engine=None, **p):
    with (engine or _engine).connect() as c:
        return [tuple(r) for r in c.execute(text(sql), p)]


TABLES = """SELECT n.nspname || '.' || t.relname FROM pg_class t JOIN pg_namespace n ON n.oid = t.relnamespace
            WHERE t.relkind = 'r' AND n.nspname = ANY(:s)"""
WITH = TABLES + " AND EXISTS (SELECT 1 FROM pg_constraint c WHERE c.conrelid = t.oid AND c.contype = :k)"


def test_every_table_has_a_primary_key_and_core_tables_have_foreign_keys():
    s = ["core", "analytics", "ml", "app", "rag"]
    every = {r[0] for r in rows(TABLES, s=s)}
    assert len(every) > 30 and every == {r[0] for r in rows(WITH, s=s, k="p")}
    facts = {"core.orders", "core.order_items", "core.shipments", "core.purchase_orders", "core.supplier_products",
             "ml.risk_predictions", "app.alert_events"}
    assert facts <= {r[0] for r in rows(WITH, s=s, k="f")}


def test_no_foreign_key_points_at_a_missing_row():
    """Postgres enforces this; the check would catch a key that was added without validating old rows."""
    assert rows("SELECT conname FROM pg_constraint WHERE NOT convalidated") == []


def test_mixed_tables_say_where_each_row_comes_from():
    have = {r[0] for r in rows("""SELECT table_schema || '.' || table_name FROM information_schema.columns
                                  WHERE column_name = 'data_origin' AND is_nullable = 'NO'""")}
    assert {"core.suppliers", "core.purchase_orders", "core.warehouses"} <= have


@pytest.mark.parametrize("sql", [
    "UPDATE core.order_items SET quantity = -1 WHERE order_item_id = (SELECT min(order_item_id) FROM core.order_items)",
    "UPDATE app.users SET role = 'root' WHERE user_id = (SELECT min(user_id) FROM app.users)",
    "INSERT INTO ml.monitoring_results (model_name, model_version, check_type, period_start, period_end, n, status, policy_version)"
    " VALUES ('x', 'x', 'data_drift', '2018-02-01', '2018-01-01', 1, 'ok', 'x')",
    "INSERT INTO ml.monitoring_decisions (model_name, model_version, as_of, decision, policy_version)"
    " VALUES ('x', 'x', '2018-02-01', 'ignore', 'x')"])
def test_impossible_values_are_refused(sql):
    with pytest.raises(IntegrityError), _engine.connect() as c:
        c.execute(text(sql))


def test_monitoring_can_be_stored_twice_without_duplicates():
    from ml.monitoring import store
    name = f"pytest-{uuid.uuid4().hex[:8]}"
    day = dt.date(2018, 1, 1)
    row = {"period_start": day, "period_end": dt.date(2018, 2, 1), "n": 5, "status": "ok", "reasons": [], "metrics": {"a": 1}}
    try:
        for status in ("ok", "act"):
            store.save(_engine, name, "v1", {"performance": [{**row, "status": status}]}, "keep", ["r"], {}, "p")
        assert rows("SELECT status FROM ml.monitoring_results WHERE model_name = :n", n=name) == [("act",)]
        assert len(rows("SELECT 1 FROM ml.monitoring_decisions WHERE model_name = :n", n=name)) == 1
    finally:
        with _engine.begin() as c:
            for t in ("monitoring_results", "monitoring_decisions"):
                c.execute(text(f"DELETE FROM ml.{t} WHERE model_name = :n"), {"n": name})


def alembic(db: str, *args: str) -> None:
    r = subprocess.run([sys.executable, "-m", "alembic", "-c", "backend/alembic.ini", *args], cwd=ROOT, capture_output=True,
                       text=True, env={**os.environ, "POSTGRES_DB": db, "PYTHONPATH": str(ROOT)})
    assert r.returncode == 0, r.stderr[-1500:]


def shape(engine) -> set:
    cols = rows("""SELECT table_schema, table_name, column_name, data_type, is_nullable FROM information_schema.columns
                   WHERE table_schema IN ('raw','staging','core','analytics','ml','app','etl','synthetic_truth','rag')""", engine)
    cons = rows("""SELECT n.nspname, t.relname, pg_get_constraintdef(c.oid), c.contype::text FROM pg_constraint c
                   JOIN pg_class t ON t.oid = c.conrelid JOIN pg_namespace n ON n.oid = t.relnamespace
                   WHERE n.nspname IN ('core','analytics','ml','app','rag')""", engine)
    return set(cols) | set(cons)


def test_migrations_build_the_whole_schema_and_can_be_undone():
    """On an empty scratch database, removed afterwards: up, all the way down, up again, then compare with the real one."""
    db = f"nexus_test_{uuid.uuid4().hex[:8]}"
    admin = _engine.execution_options(isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text(f"CREATE DATABASE {db}"))
    scratch = create_engine(get_settings().database_url.rsplit("/", 1)[0] + f"/{db}")
    try:
        with scratch.begin() as c:
            c.exec_driver_sql((ROOT / "docker/postgres/init/01_extensions_and_roles.sql").read_text(encoding="utf-8"))
        alembic(db, "upgrade", "head")
        first = shape(scratch)
        assert first == shape(_engine)
        alembic(db, "downgrade", "base")
        assert not shape(scratch)
        alembic(db, "upgrade", "head")
        assert shape(scratch) == first
    finally:
        scratch.dispose()
        with admin.connect() as c:
            c.execute(text(f"DROP DATABASE IF EXISTS {db} WITH (FORCE)"))
