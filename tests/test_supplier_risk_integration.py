"""Integration tests for supplier risk scores (skipped until scripts/score_suppliers.py has run)."""

import pytest
from sqlalchemy import text

try:
    from backend.app.database.session import get_engine

    _engine = get_engine()
    with _engine.connect() as _c:
        _ready = _c.execute(text("SELECT count(*) FROM analytics.supplier_risk_scores")).scalar_one() > 0
except Exception:
    _engine, _ready = None, False

pytestmark = pytest.mark.skipif(not _ready, reason="no supplier risk scores (run scripts/score_suppliers.py)")

from backend.app.analytics import supplier_risk as S  # noqa: E402
from backend.app.analytics.kpis import supplier_risk_kpis  # noqa: E402


def q(sql, **p):
    with _engine.connect() as c:
        return c.execute(text(sql), p).all()


def test_scores_are_bounded_labelled_and_marked_synthetic():
    rows = q("SELECT reliability_score, risk_score, risk_category, components FROM analytics.supplier_risk_scores")
    for rel, risk, cat, comp in rows:
        assert 0 <= rel <= 100 and 0 <= risk <= 100 and cat in {"low", "medium", "high", "critical"}
        assert comp["data_origin"] == "synthetic"
        assert set(comp["score_label"].values()) <= {"backtested", "heuristic"}


def test_every_supplier_has_a_latest_score():
    n_sup = q("SELECT count(*) FROM core.suppliers")[0][0]
    assert len(S.latest_scores(_engine)) == n_sup


def test_compare_limits_to_four_suppliers():
    ids = S.latest_scores(_engine)["supplier_id"].head(5).tolist()
    assert S.compare_suppliers(_engine, ids[:4]).shape[1] == 4
    with pytest.raises(ValueError):
        S.compare_suppliers(_engine, ids)


def test_alternatives_are_sorted_by_risk_and_cover_all_suppliers_of_the_product():
    pid = q("SELECT product_id FROM core.supplier_products GROUP BY 1 HAVING count(*) > 2 ORDER BY 1 LIMIT 1")[0][0]
    a = S.alternatives(_engine, pid)
    assert len(a) == q("SELECT count(*) FROM core.supplier_products WHERE product_id = :p", p=pid)[0][0]
    assert a["risk_score"].is_monotonic_increasing


def test_supplier_risk_index_kpi_is_available():
    k = supplier_risk_kpis(_engine)[0]
    assert k.available and 0 <= k.value <= 100 and k.data_origin == "synthetic"
