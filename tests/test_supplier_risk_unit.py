"""Unit tests for supplier risk scoring (no database)."""

import numpy as np
import pandas as pd
import pytest

from backend.app.analytics.supplier_risk import _goodness, _shrink, deterioration, kpis_as_of, load_config, score

D = pd.Timestamp


def _inputs(po_rows):
    po = pd.DataFrame(po_rows, columns=["po_id", "supplier_id", "product_id", "qty", "unit_price", "order_date",
                                        "expected_date", "received_date", "received_qty", "defect_qty", "status"])
    for c in ("order_date", "expected_date", "received_date"):
        po[c] = pd.to_datetime(po[c])
    sup = pd.DataFrame({"supplier_id": [1, 2], "code": ["S-1", "S-2"], "name": ["a", "b"], "country": ["X", "Y"],
                        "region": ["r", "r"], "tier": [1, 1], "department": ["D", "D"]})
    sp = pd.DataFrame({"supplier_id": [1, 2, 2], "product_id": [10, 10, 20], "unit_cost": [1.0, 1.1, 2.0],
                       "lead_time_days": [10, 12, 20], "moq": [1, 1, 1], "capacity_per_month": [100, 100, 100],
                       "is_primary": [True, False, True], "suppliers_for_product": [2, 2, 1]})
    return {"po": po, "suppliers": sup, "supplier_products": sp}


ROWS = [
    # supplier 1: two on time, one late, all received before the as-of date
    (1, 1, 10, 100, 1.0, "2017-01-02", "2017-01-20", "2017-01-19", 100, 1, "received"),
    (2, 1, 10, 100, 1.1, "2017-02-02", "2017-02-20", "2017-02-20", 100, 0, "received"),
    (3, 1, 10, 100, 1.0, "2017-03-02", "2017-03-20", "2017-03-25", 90, 0, "partially_received"),
    # supplier 2: one overdue and still open at the as-of date (known late), one received AFTER the as-of date
    (4, 2, 20, 50, 2.0, "2017-03-01", "2017-03-25", None, None, None, "open"),
    (5, 2, 20, 50, 2.0, "2017-03-10", "2017-04-20", "2017-04-25", 50, 0, "received"),
]


def test_kpis_use_only_information_known_at_the_as_of_date():
    cfg = load_config() | {"shrinkage_pseudo_count": 0}
    k = kpis_as_of(_inputs(ROWS), D("2017-04-01"), cfg).set_index("supplier_id")
    assert k.loc[1, "known_pos"] == 3 and k.loc[1, "otd"] == pytest.approx(2 / 3)
    assert k.loc[1, "mean_delay_days"] == pytest.approx(5)
    # PO 5 (received in April) is unknown on April 1; PO 4 is overdue so it is known to be late
    assert k.loc[2, "known_pos"] == 1 and k.loc[2, "otd"] == pytest.approx(0)
    assert k.loc[2, "mean_delay_days"] == pytest.approx(7)       # Mar 25 -> Apr 1
    assert k.loc[1, "sole_source_share"] == 0 and k.loc[2, "sole_source_share"] == 0.5


def test_result_is_identical_when_the_future_is_removed():
    cfg = load_config()
    full = _inputs(ROWS)
    t = D("2017-04-01")
    cut = full["po"].copy()
    cut = cut[cut["order_date"] < t]
    after = cut["received_date"] >= t
    cut.loc[after, ["received_date", "received_qty", "defect_qty"]] = np.nan
    a = kpis_as_of(full, t, cfg).set_index("supplier_id")
    b = kpis_as_of(full | {"po": cut}, t, cfg).set_index("supplier_id")
    cols = ["known_pos", "otd", "mean_delay_days", "fill_rate", "defect_rate", "spend_share", "disruption_rate"]
    pd.testing.assert_frame_equal(a[cols], b[cols])


def test_shrinkage_and_goodness():
    assert _shrink(0, 0, 0.8, 10) == pytest.approx(0.8)            # no data -> prior
    assert _shrink(2, 2, 0.8, 10) == pytest.approx((2 + 8) / 12)
    assert _goodness(np.array([0.4, 0.75, 1.0]), 0.5, 1.0).tolist() == [0, 0.5, 1]
    assert _goodness(np.array([12.0, 5.0, 0.0]), 10.0, 0.0).tolist() == [0, 0.5, 1]


def test_scores_are_bounded_and_categories_follow_thresholds():
    cfg = load_config()
    k = kpis_as_of(_inputs(ROWS), D("2017-04-01"), cfg)
    s = score(k, cfg)
    assert s["reliability_score"].between(0, 100).all() and s["risk_score"].between(0, 100).all()
    cats = cfg["risk"]["categories"]
    for r in s.itertuples():
        expect = ("critical" if r.risk_score >= cats["critical"] else "high" if r.risk_score >= cats["high"]
                  else "medium" if r.risk_score >= cats["medium"] else "low")
        assert r.risk_category == expect
    # supplier 2 is late on everything it has delivered so far: less reliable than supplier 1
    s = s.set_index("supplier_id")
    assert s.loc[2, "reliability_score"] < s.loc[1, "reliability_score"]


def test_reliability_weights_sum_to_one():
    cfg = load_config()
    assert sum(v["weight"] for v in cfg["reliability"].values()) == pytest.approx(1.0)
    assert sum(cfg["risk"]["weights"].values()) == pytest.approx(1.0)


def test_deterioration_flags_a_clear_drop_and_not_a_stable_supplier():
    cfg = load_config()
    rows, i = [], 0
    for m in range(1, 10):                      # Jan..Sep 2016 orders, received on time (prior window)
        for _ in range(4):
            i += 1
            rows.append((i, 1, 10, 10, 1.0, f"2016-{m:02d}-01", f"2016-{m:02d}-15", f"2016-{m:02d}-14", 10, 0, "received"))
            i += 1
            rows.append((i, 2, 20, 10, 1.0, f"2016-{m:02d}-01", f"2016-{m:02d}-15", f"2016-{m:02d}-14", 10, 0, "received"))
    for m in (10, 11, 12):                     # supplier 1 turns late in the recent window, supplier 2 stays fine
        for _ in range(4):
            i += 1
            rows.append((i, 1, 10, 10, 1.0, f"2016-{m:02d}-01", f"2016-{m:02d}-10", f"2016-{m:02d}-20", 10, 0, "received"))
            i += 1
            rows.append((i, 2, 20, 10, 1.0, f"2016-{m:02d}-01", f"2016-{m:02d}-15", f"2016-{m:02d}-14", 10, 0, "received"))
    d = deterioration(_inputs(rows), D("2017-01-01"), cfg).set_index("supplier_id")
    assert bool(d.loc[1, "deteriorating"]) and d.loc[1, "recent_otd"] == 0
    assert not bool(d.loc[2, "deteriorating"])
