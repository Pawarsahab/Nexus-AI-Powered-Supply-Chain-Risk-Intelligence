"""Integration tests for the KPI engine and the EDA analyses (skipped when the database is not loaded).

KPIs are checked against an independent pandas recomputation from the base tables, so a wrong
SQL definition fails here rather than showing a wrong number on a dashboard.
"""

from datetime import date

import numpy as np
import pandas as pd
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

from backend.app.analytics.kpis import KpiFilters, all_kpis, procurement_kpis, shipment_kpis  # noqa: E402
from pipelines.eda import analysis as a  # noqa: E402


@pytest.fixture(scope="module")
def base():
    with _engine.connect() as conn:
        sh = pd.read_sql(text("""SELECT s.order_id, s.is_cancelled, s.is_late, s.actual_transit_days,
                                        s.promised_transit_days, s.freight_cost, s.shipping_mode,
                                        o.order_ts, o.market FROM core.shipments s JOIN core.orders o USING (order_id)"""), conn)
        val = pd.read_sql(text("SELECT order_id, sum(net_amount) AS v FROM core.order_items GROUP BY 1"), conn)
        po = pd.read_sql(text("SELECT * FROM core.purchase_orders"), conn)
    return sh.merge(val, on="order_id"), po


def _kpi(kpis, key):
    return next(k for k in kpis if k.key == key)


def test_shipment_kpis_match_pandas(base):
    sh, _ = base
    k = shipment_kpis(_engine)
    delivered = sh[~sh["is_cancelled"]]
    assert _kpi(k, "total_shipments").value == len(sh)
    assert _kpi(k, "cancelled_shipments").value == int(sh["is_cancelled"].sum())
    assert _kpi(k, "delayed_shipments").value == int(sh["is_late"].sum())
    assert _kpi(k, "otd_pct").value == pytest.approx(round(100 * (delivered["is_late"] == 0).mean(), 2), abs=0.005)
    late = sh[sh["is_late"] == 1]
    assert _kpi(k, "avg_delay_days").value == pytest.approx(
        (late["actual_transit_days"] - late["promised_transit_days"]).mean(), abs=1e-3)
    assert _kpi(k, "late_order_value").value == pytest.approx(float(late["v"].sum()), abs=0.01)
    assert _kpi(k, "transportation_cost").value == pytest.approx(float(sh["freight_cost"].astype(float).sum()), abs=0.05)


def test_shipment_kpis_respect_filters(base):
    sh, _ = base
    f = KpiFilters(date_from=date(2016, 1, 1), date_to=date(2016, 12, 31), shipping_mode="Standard Class")
    k = shipment_kpis(_engine, f)
    d = sh[(sh["order_ts"].dt.year == 2016) & (sh["shipping_mode"] == "Standard Class")]
    assert _kpi(k, "total_shipments").value == len(d)
    assert _kpi(k, "delayed_shipments").value == int(d["is_late"].sum())


def test_filter_values_are_bound_not_interpolated():
    # a hostile value must simply match nothing, not break or alter the query
    k = shipment_kpis(_engine, KpiFilters(market="x' OR '1'='1"))
    assert _kpi(k, "total_shipments").value == 0
    assert _kpi(k, "otd_pct").value is None


def test_procurement_kpis_match_pandas(base):
    _, po = base
    k = procurement_kpis(_engine)
    closed = po[po["received_date"].notna()]
    assert _kpi(k, "procurement_cost").value == pytest.approx(float((po["qty"] * po["unit_price"].astype(float)).sum()), abs=0.05)
    assert _kpi(k, "supplier_otd_pct").value == pytest.approx(
        round(100 * (closed["received_date"] <= closed["expected_date"]).mean(), 2), abs=0.005)
    assert _kpi(k, "order_fulfilment_rate").value == pytest.approx(
        round(100 * closed["received_qty"].sum() / closed["qty"].sum(), 2), abs=0.005)
    hhi = _kpi(k, "supplier_concentration_hhi")
    assert 0 < hhi.value <= 1 and all(0 < v <= 1 for v in hhi.breakdown.values())


def test_every_kpi_states_origin_and_unavailable_ones_have_no_value():
    for k in all_kpis(_engine):
        assert k.data_origin in {"real", "synthetic", "derived", "mixed"}
        if not k.available:
            assert k.value is None and k.note


@pytest.fixture(scope="module")
def shipments():
    return a.load_shipments(_engine)


def test_same_day_noon_cutoff_finding(shipments):
    t = a.same_day_hour(shipments)
    assert (t.loc[t.index < 12, "late_rate"] == 0).all()
    assert (t.loc[t.index >= 12, "late_rate"] == 1).all()


def test_baselines_are_ordered_and_mode_rule_matches_phase2(shipments):
    b = a.baseline_rules(shipments).set_index("rule")["accuracy"]
    assert b["always predict the majority class"] < b["shipping mode only"] < b["shipping mode + Same Day order hour >= 12"]
    assert 0.69 < b["shipping mode only"] < 0.70


def test_late_associations_cover_all_features(shipments):
    t = a.late_associations(shipments)
    assert set(t["feature"]) == set(a.FEATURES_AT_ORDER_TIME)
    assert t.iloc[0]["feature"] == "shipping_mode"
    assert t["cramers_v_overall"].between(0, 1).all()


def test_abc_classes_partition_units():
    d = a.demand(_engine)
    p = d["products"]
    assert set(p["abc"]) <= {"A", "B", "C"}
    a_share = p.loc[p["abc"] == "A", "units"].sum() / p["units"].sum()
    assert a_share >= 0.80
    assert p["cum_share_pct"].is_monotonic_increasing and p["cum_share_pct"].iloc[-1] == pytest.approx(100, abs=0.01)
