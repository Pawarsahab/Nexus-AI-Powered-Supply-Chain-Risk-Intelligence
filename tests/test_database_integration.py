"""Integration tests against the loaded database (skipped when the database is not reachable).

Run after:  docker compose up -d ; alembic -c backend/alembic.ini upgrade head ; python scripts/run_etl.py
"""

import pytest
from sqlalchemy import text

try:
    from backend.app.database.session import get_engine

    _engine = get_engine()
    with _engine.connect() as _c:
        _loaded = _c.execute(text("SELECT count(*) FROM core.order_items")).scalar_one() > 0
except Exception:  # no .env, database down, or not migrated
    _engine, _loaded = None, False

pytestmark = pytest.mark.skipif(not _loaded, reason="database not reachable or ETL not run")


def scalar(sql: str, **params):
    with _engine.connect() as conn:
        return conn.execute(text(sql), params).scalar_one()


def test_migrations_at_head():
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    head = ScriptDirectory.from_config(Config("backend/alembic.ini")).get_current_head()
    assert scalar("SELECT version_num FROM public.alembic_version") == head


def test_last_pipeline_run_succeeded_with_all_error_checks_passing():
    last = scalar("SELECT max(load_id) FROM etl.load_runs WHERE step='validate' AND status='succeeded'")
    assert last is not None
    failed = scalar("""SELECT count(*) FROM etl.data_quality_results
                       WHERE load_id=:l AND severity='error' AND NOT passed""", l=last)
    assert failed == 0


def test_counts_match_phase2_profile():
    assert scalar("SELECT count(*) FROM core.order_items") == 180519
    assert scalar("SELECT count(*) FROM core.orders") == 65752
    assert scalar("SELECT count(*) FROM core.shipments") == 65752
    assert scalar("SELECT count(*) FROM core.customers") == 20652
    assert scalar("SELECT count(*) FROM core.products") == 118


def test_order_level_late_rate_matches_profile():
    rate = scalar("SELECT round(avg(is_late)::numeric, 4) FROM core.shipments")
    assert float(rate) == pytest.approx(0.5482, abs=1e-4)


def test_every_core_row_points_to_a_successful_run():
    bad = scalar("""SELECT count(*) FROM core.orders o LEFT JOIN etl.load_runs r USING (load_id)
                    WHERE r.status IS DISTINCT FROM 'succeeded'""")
    assert bad == 0


def test_duplicate_open_alert_is_rejected():
    with _engine.connect() as conn:
        tx = conn.begin()
        try:
            conn.execute(text("""INSERT INTO app.alerts (alert_type, severity, fingerprint, entity_type, entity_id)
                                 VALUES ('route_disruption', 'low', 'fp-test', 'shipment', '1')"""))
            with pytest.raises(Exception, match="ux_alerts_open_fingerprint"):
                conn.execute(text("""INSERT INTO app.alerts (alert_type, severity, fingerprint, entity_type, entity_id)
                                     VALUES ('route_disruption', 'low', 'fp-test', 'shipment', '1')"""))
        finally:
            tx.rollback()


def test_late_flag_constraint_blocks_inconsistent_shipment():
    with _engine.connect() as conn:
        tx = conn.begin()
        try:
            with pytest.raises(Exception, match="ck_late_definition"):
                conn.execute(text("UPDATE core.shipments SET is_late = 1 - is_late WHERE NOT is_cancelled "
                                  "AND shipment_id = (SELECT min(shipment_id) FROM core.shipments WHERE NOT is_cancelled)"))
        finally:
            tx.rollback()


def test_readonly_role_cannot_see_ground_truth_or_users():
    def has(table: str) -> bool:
        return scalar("SELECT has_table_privilege('nexus_readonly', :t, 'SELECT')", t=table)
    assert has("core.shipments") and has("analytics.v_shipments")
    assert not has("synthetic_truth.supplier_profiles")
    assert not has("app.users")


def test_analytics_views_return_rows():
    assert scalar("SELECT count(*) FROM analytics.v_kpi_monthly") == 37
    assert scalar("SELECT count(*) FROM analytics.v_shipments") == 65752
    assert scalar("SELECT count(*) FROM analytics.v_supplier_po_performance") > 0
    assert scalar("SELECT count(*) FROM analytics.v_inventory_latest") > 0
