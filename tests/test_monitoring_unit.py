"""The monitoring rules and measurements on made-up data (Phase 15)."""

import numpy as np
import pandas as pd
import pytest

from backend.app.core.request_stats import RequestStats, percentile
from ml.monitoring import forecast, policy, suppliers
from ml.monitoring.delay import intervals, measure

POL = policy.load_policy()
PERF, DRIFT, DEC = POL["shipment_delay"]["performance"], POL["shipment_delay"]["drift"], POL["decision"]
REF = {"roc_auc": 0.78, "brier": 0.17}


@pytest.mark.parametrize("psi,missing,expected", [
    ({"a": 0.05}, {}, "ok"), ({"a": 0.15}, {}, "watch"), ({"a": 0.25}, {}, "act"), ({"a": 0.01}, {"a": -0.5}, "act")])
def test_drift_status(psi, missing, expected):
    assert policy.drift_status(psi, missing, DRIFT)[0] == expected


def test_drift_reasons_name_the_worst_feature_first():
    assert "b, a" in policy.drift_status({"a": 0.3, "b": 0.9}, {}, DRIFT)[1][0]


def perf(auc, lo, hi, gap=0.0):
    return policy.performance_status({"roc_auc": auc, "brier": 0.17, "calibration_gap": gap}, REF,
                                     {"roc_auc": (lo, hi), "brier": (0.16, 0.18), "abs_calibration_gap": (abs(gap) - .01, abs(gap) + .01)}, PERF)


def test_performance_needs_the_whole_interval_beyond_the_limit():
    assert perf(0.78, 0.76, 0.80)[0] == "ok"
    assert perf(0.75, 0.73, 0.77) == ("watch", ["ROC-AUC 0.750 is below the limit 0.760 (within noise)"])
    assert perf(0.70, 0.68, 0.72)[0] == "act"
    assert perf(0.78, 0.76, 0.80, gap=-0.2)[0] == "act"          # too low counts as much as too high


@pytest.mark.parametrize("performance,drift,helps,expected", [
    (["ok", "ok"], ["ok"], False, "keep"), (["ok", "ok"], ["act"], False, "investigate"), (["ok", "ok"], ["watch"], False, "investigate"),
    (["act", "ok"], ["ok"], False, "investigate"), (["ok", "act"], ["ok"], False, "investigate"), (["ok", "act", "act"], ["ok"], False, "retrain"),
    (["act", "insufficient_data", "act"], [], False, "retrain"), (["act", "act"], [], True, "stop_using"), ([], [], False, "keep")])
def test_decision(performance, drift, helps, expected):
    assert policy.decide(performance, drift, DEC, helps)[0] == expected


def test_a_formula_is_never_told_to_retrain():
    assert policy.decide_heuristic(["act"] * 9)[0] == "investigate" and policy.decide_heuristic(["ok"])[0] == "keep"


def test_forecast_status_and_whether_any_model_helps():
    cfg = POL["demand_forecast"]
    assert forecast.status_of(0.5, 0.6, 0.4, 1.0, cfg) == ("ok", [])
    assert forecast.status_of(0.5, 0.6, 0.4, 0.3, cfg)[0] == "act"                # most sales had no forecast
    assert forecast.status_of(0.9, 1.2, 0.4, 1.0, cfg)[0] == "act"                # much worse than the backtest
    assert forecast.status_of(0.5, 0.4, 0.4, 1.0, cfg)[0] != "ok"                 # worse than the naive forecast
    period = lambda **w: {"metrics": {"candidate_wape": w}}
    assert forecast.nothing_helps([period(a=3.0, b=1.2)], cfg)
    assert not forecast.nothing_helps([period(a=3.0, b=1.2), period(a=3.0, b=0.8)], cfg)
    assert not forecast.nothing_helps([], cfg)


def test_bootstrap_interval_contains_the_estimate_and_is_repeatable():
    rng = np.random.default_rng(0)
    p = rng.uniform(size=800)
    y = (rng.uniform(size=800) < p).astype(int)
    m, ci = measure(y, p, 0.5), intervals(y, p, 100)
    assert ci["roc_auc"][0] < m["roc_auc"] < ci["roc_auc"][1] and ci["brier"][0] < m["brier"] < ci["brier"][1]
    assert ci == intervals(y, p, 100)


def test_supplier_score_check_tells_a_good_ranking_from_a_bad_one():
    rng = np.random.default_rng(1)
    n, t = 20, pd.Timestamp("2017-01-01")
    late = np.linspace(0.05, 0.95, n)
    po = pd.DataFrame([{"supplier_id": s, "expected_date": t + pd.Timedelta(days=int(d)), "late": int(rng.uniform() < late[s])}
                       for s in range(n) for d in rng.integers(0, 120, 60)])
    po["received_date"] = po["expected_date"] + pd.to_timedelta(po["late"] * 5, unit="D")
    score = lambda x: pd.DataFrame({"supplier_id": range(n), "as_of_date": t, "risk_score": x, "reliability_score": 100 - x})
    good = suppliers.run(score(late * 100), po, POL["supplier_risk"])
    bad = suppliers.run(score(100 - late * 100), po, POL["supplier_risk"])
    assert good[0]["status"] == "ok" and good[0]["metrics"]["spearman_risk"] > 0.8
    assert bad[0]["status"] == "act" and bad[0]["metrics"]["spearman_risk"] < -0.8


def test_percentiles_and_request_counts():
    assert percentile([], 0.5) is None and percentile([3, 1, 2], 0.5) == 2 and percentile(list(range(101)), 0.95) == 95
    s = RequestStats(keep=3)
    route = type("R", (), {"path": "/api/v1/x/{id}"})()
    for status, ms in ((200, 1), (404, 2), (500, 3), (200, 40)):
        s.record("GET", {"route": route}, status, ms)
    s.record("GET", {}, 404, 1)
    row = next(r for r in s.snapshot()["endpoints"] if r["endpoint"] == "GET /x/{id}")
    assert (row["requests"], row["client_errors"], row["server_errors"], row["max_ms"]) == (4, 1, 1, 40)
    assert s.snapshot()["requests"] == 5
