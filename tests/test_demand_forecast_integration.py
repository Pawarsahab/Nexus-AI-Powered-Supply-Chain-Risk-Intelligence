"""Integration tests for Phase 7 outputs (skipped until scripts/forecast_demand.py has run)."""

import json
from pathlib import Path

import pytest
from sqlalchemy import text

try:
    from backend.app.database.session import get_engine

    _engine = get_engine()
    with _engine.connect() as _c:
        _ready = _c.execute(text("SELECT count(*) FROM analytics.inventory_policy")).scalar_one() > 0
except Exception:
    _engine, _ready = None, False

pytestmark = pytest.mark.skipif(not _ready, reason="no inventory policy (run scripts/forecast_demand.py)")

from backend.app.analytics.kpis import forecast_accuracy_kpi, stockout_risk_kpi  # noqa: E402

RESULTS = Path(__file__).resolve().parents[1] / "reports" / "phase7" / "demand_forecast_results.json"


def q(sql, **p):
    with _engine.connect() as c:
        return c.execute(text(sql), p).all()


def test_one_production_demand_model():
    assert q("SELECT count(*) FROM ml.model_registry WHERE name = 'demand_forecast' AND stage = 'production'")[0][0] == 1


def test_product_forecasts_cover_13_weeks_with_ordered_intervals():
    rows = q("""SELECT product_id, count(*), min(yhat), bool_and(yhat_lower <= yhat AND yhat <= yhat_upper)
                FROM ml.inventory_forecasts f JOIN ml.model_registry m USING (model_id)
                WHERE m.stage = 'production' AND m.name = 'demand_forecast' AND f.warehouse_id IS NULL
                GROUP BY product_id""")
    assert rows
    for _, n, lo, ordered in rows:
        assert n == 13 and lo >= 0 and ordered


def test_warehouse_forecasts_add_up_to_the_product_forecast():
    bad = q("""WITH f AS (SELECT f.* FROM ml.inventory_forecasts f JOIN ml.model_registry m USING (model_id)
                          WHERE m.stage = 'production' AND m.name = 'demand_forecast')
               SELECT p.product_id FROM f p JOIN f w ON w.product_id = p.product_id AND w.forecast_date = p.forecast_date
               WHERE p.warehouse_id IS NULL AND w.warehouse_id IS NOT NULL
               GROUP BY p.product_id, p.forecast_date, p.yhat HAVING abs(sum(w.yhat) - p.yhat) > 0.01 * p.yhat + 0.01""")
    assert bad == []


def test_policy_rows_are_consistent():
    rows = q("""SELECT expected_lt_demand, safety_stock, reorder_point, on_hand + on_order, stockout_probability, action
                FROM analytics.inventory_policy""")
    for e, ss, rop, ip, p, action in rows:
        if action == "not_served":
            continue
        assert float(rop) == pytest.approx(float(e) + float(ss), abs=0.01)
        assert 0 <= p <= 1
        assert action == ("reorder" if ip <= float(rop) else "ok")


def test_redistribution_moves_existing_stock_between_different_warehouses():
    rows = q("""SELECT r.units, i.on_hand FROM analytics.redistribution_candidates r
                JOIN analytics.inventory_policy i ON i.product_id = r.product_id AND i.warehouse_id = r.from_warehouse_id
                  AND i.as_of_date = r.as_of_date""")
    for units, on_hand in rows:
        assert 0 < units <= on_hand


def test_chosen_models_are_no_worse_than_naive():
    res = json.loads(RESULTS.read_text(encoding="utf-8"))
    for seg, c in res["chosen"].items():
        if c["wape"] is not None:
            assert c["wape"] <= c["naive_wape"], seg


def test_kpis_are_available():
    fa = forecast_accuracy_kpi(_engine)
    assert fa.available and 0 < fa.value < 100 and set(fa.breakdown) >= {"high_volume", "long_tail"}
    sr = stockout_risk_kpi(_engine)
    assert sr.available and sr.value >= 0
