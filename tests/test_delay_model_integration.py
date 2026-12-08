"""Integration tests for the trained delay models (skipped when the database is not loaded or
scripts/train_delay_model.py has not been run)."""

import pytest
from sqlalchemy import text

try:
    from backend.app.database.session import get_engine

    _engine = get_engine()
    with _engine.connect() as _c:
        _ready = _c.execute(text("SELECT count(*) FROM ml.model_registry WHERE stage='production'")).scalar_one() > 0
except Exception:
    _engine, _ready = None, False

pytestmark = pytest.mark.skipif(not _ready, reason="no production delay model (run scripts/train_delay_model.py)")


def q(sql, **p):
    with _engine.connect() as c:
        return c.execute(text(sql), p).all()


def test_at_most_one_production_version_per_model():
    rows = q("SELECT name, count(*) FROM ml.model_registry WHERE stage='production' GROUP BY name")
    assert all(n == 1 for _, n in rows)


def test_registry_records_mlflow_run_metrics_and_artifact():
    for name, run_id, m in q("""SELECT name, mlflow_run_id, metrics FROM ml.model_registry
                                WHERE name IN ('shipment_delay', 'shipment_delay_demo')"""):
        assert run_id and m["artifact_path"] and m["test"]["roc_auc"] is not None
        assert m["baseline_mode_cutoff"]["roc_auc"] is not None
        assert m["target"] == ("real" if name == "shipment_delay" else "demo")


def test_single_shipment_scoring_returns_the_fr_b_7_fields():
    from ml.shipment_delay.registry import load
    from ml.shipment_delay.scoring import score_shipments
    _, bundle = load(_engine, "shipment_delay")
    sid = q("SELECT max(shipment_id) FROM core.shipments WHERE NOT is_cancelled")[0][0]
    s, _ = score_shipments(_engine, bundle, shipment_ids=[sid])
    r = s.iloc[0]
    assert 0 <= r["probability"] <= 1 and r["risk_band"] in {"low", "medium", "high", "critical"}
    assert len(r["top_features"]) == 5 and r["intervention"]
    assert (r["predicted_class"] == 1) == (r["risk_band"] != "low")   # medium band starts at the threshold


def test_batch_predictions_are_stored_with_model_version():
    rows = q("""SELECT r.name, count(*), min(p.probability), max(p.probability)
                FROM ml.risk_predictions p JOIN ml.model_registry r USING (model_id) GROUP BY r.name""")
    assert rows, "the training script writes a replay batch"
    for _, n, lo, hi in rows:
        assert n > 0 and 0 <= lo <= hi <= 1


def test_real_model_reports_its_lift_honestly():
    m = q("SELECT metrics FROM ml.model_registry WHERE name='shipment_delay' ORDER BY model_id DESC LIMIT 1")[0][0]
    lift = m["lift_vs_strongest_baseline"]
    assert set(lift) >= {"accuracy", "roc_auc", "brier"}
