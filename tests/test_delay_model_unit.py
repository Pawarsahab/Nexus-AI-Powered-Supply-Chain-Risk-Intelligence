"""Unit tests for Phase 5 feature building, metrics, bands and interventions (no database)."""

import numpy as np
import pandas as pd
import pytest

from ml.evaluation.metrics import average_precision_random_ties, best_threshold, expected_calibration_error
from ml.shipment_delay.features import add_customer_history, add_demo_target, add_route_utilisation, load_config, split
from ml.shipment_delay.interventions import recommend
from ml.shipment_delay.model import Calibrator, risk_band


def _orders():
    ts = pd.to_datetime(["2016-01-01 10:00", "2016-01-03 09:00", "2016-01-05 09:00", "2016-01-05 12:00",
                         "2016-01-04 08:00"]).astype("datetime64[us]")
    df = pd.DataFrame({
        "shipment_id": [1, 2, 3, 4, 5], "order_id": [11, 12, 13, 14, 15], "customer_id": [7, 7, 7, 7, 8],
        "order_ts": ts, "is_cancelled": [False, False, False, False, False], "is_late": [1, 0, 1, 1, 0],
        "actual_date": pd.to_datetime(["2016-01-03", "2016-01-05", "2016-01-09", "2016-01-09", "2016-01-06"]).astype("datetime64[us]"),
    })
    df["order_date"] = df["order_ts"].dt.normalize()
    return df


def test_customer_history_uses_only_strictly_earlier_deliveries():
    h = add_customer_history(_orders()).set_index("shipment_id")
    assert h.loc[1, "customer_prior_orders"] == 0 and np.isnan(h.loc[1, "customer_prior_late_rate"])
    # order 2 is placed on Jan 3, the day order 1 is delivered: same-day delivery is NOT yet known
    assert h.loc[2, "customer_prior_orders"] == 1 and np.isnan(h.loc[2, "customer_prior_late_rate"])
    # orders 3 and 4 (Jan 5) see order 1 (delivered Jan 3) but not order 2 (delivered Jan 5)
    assert h.loc[3, "customer_prior_late_rate"] == 1.0 and h.loc[4, "customer_prior_late_rate"] == 1.0
    assert h.loc[3, "customer_prior_orders"] == 2 and h.loc[4, "customer_prior_orders"] == 3
    assert h.loc[5, "customer_prior_orders"] == 0


def test_route_utilisation_uses_previous_week_only():
    ts = pd.to_datetime(["2016-01-05", "2016-01-06", "2016-01-12", "2016-01-13"]).astype("datetime64[us]")
    df = pd.DataFrame({"shipment_id": [1, 2, 3, 4], "order_ts": ts, "route_id": [9, 9, 9, 9],
                       "units": [10, 30, 5, 100], "weekly_capacity_units": [100] * 4})
    u = add_route_utilisation(df).set_index("shipment_id")["route_prev_week_utilisation"]
    assert u[1] == 0 and u[2] == 0             # no previous week
    assert u[3] == pytest.approx(0.40) and u[4] == pytest.approx(0.40)   # week 1 total 40 / 100


def _demo_frame(n=2000, seed=0):
    rng = np.random.default_rng(seed)
    return pd.DataFrame({
        "shipment_id": np.arange(n), "carrier_code": rng.choice(["CR-METRO", "CR-CONTI"], n),
        "route_distance_km": rng.uniform(300, 6000, n), "route_prev_week_utilisation": rng.uniform(0, 1, n),
        "order_month": rng.integers(1, 13, n), "actual_transit_days": rng.integers(2, 7, n),
        "promised_transit_days": 4, "is_cancelled": False, "is_late": 0})


def test_demo_target_is_separate_deterministic_and_follows_the_carrier_effect():
    cfg = load_config()
    a, b = add_demo_target(_demo_frame(), cfg), add_demo_target(_demo_frame(), cfg)
    assert (a["is_late_demo"] == b["is_late_demo"]).all()
    assert (a["is_late"] == 0).all()                                    # real label untouched
    assert (a["is_late_demo"] >= (a["actual_transit_days"] > 4)).all()  # extra delay only adds lateness
    m = a.groupby("carrier_code")["demo_extra_days"].apply(lambda x: (x > 0).mean())
    assert m["CR-METRO"] > m["CR-CONTI"]


def test_time_split_has_no_overlap_and_drops_cancelled():
    cfg = load_config()
    ts = pd.to_datetime(["2016-12-31 23:59", "2017-01-01 00:00", "2017-06-30 23:59", "2017-07-01 00:00", "2017-08-01 00:00"])
    df = pd.DataFrame({"order_ts": ts, "is_cancelled": [False, False, False, False, True]})
    s = split(df, cfg)
    assert len(s["train"]) == 1 and len(s["valid"]) == 2 and len(s["test"]) == 1
    assert s["train"]["order_ts"].max() < s["valid"]["order_ts"].min() <= s["valid"]["order_ts"].max() < s["test"]["order_ts"].min()


def test_ece_and_threshold():
    y = np.array([0, 0, 1, 1])
    assert expected_calibration_error(y, np.array([0.05, 0.05, 0.95, 0.95])) == pytest.approx(0.05)
    p = np.array([0.1, 0.2, 0.8, 0.9])
    assert best_threshold(y, p, "accuracy") == pytest.approx(0.8)
    assert best_threshold(y, p, "youden") == pytest.approx(0.8)


def test_average_precision_with_ties_matches_random_order_expectation():
    # one tied block of 4 with 2 positives: random order expectation is > the block-end precision 0.5
    y, p = np.array([1, 0, 1, 0]), np.full(4, 0.5)
    ap = average_precision_random_ties(y, p, repeats=50)
    assert 0.5 < ap < 0.9


def test_calibrators_are_monotone_and_bounded():
    rng = np.random.default_rng(1)
    p = rng.uniform(0, 1, 2000); y = (rng.uniform(0, 1, 2000) < p ** 2).astype(int)
    for m in ("none", "sigmoid", "isotonic"):
        q = Calibrator(m).fit(p, y).transform(np.linspace(0, 1, 50))
        assert np.all(np.diff(q) >= -1e-9) and q.min() >= 0 and q.max() <= 1


def test_risk_bands_and_interventions():
    bands = {"medium": 0.45, "high": 0.6, "critical": 0.8}
    assert [risk_band(x, bands) for x in (0.1, 0.45, 0.7, 0.95)] == ["low", "medium", "high", "critical"]
    assert recommend({}, "low", []).startswith("No action")
    assert "re-quote" in recommend({"shipping_mode": "First Class", "promised_transit_days": 1}, "critical", [])
    assert "cut-off" in recommend({"shipping_mode": "Same Day", "same_day_after_noon": 1}, "critical", [])
    carrier = [{"feature": "carrier_code", "contribution": 0.3}]
    assert "alternative carrier" in recommend({"shipping_mode": "Standard Class", "carrier_code": "CR-METRO"}, "high", carrier)
