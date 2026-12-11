"""Unit tests for demand forecasting and inventory policy (no database)."""

import numpy as np
import pandas as pd
import pytest
from scipy import stats

from ml.demand_forecasting import backtest as B
from ml.demand_forecasting import inventory as I
from ml.demand_forecasting.data import classify, load_config, trimmed
from ml.demand_forecasting.models import active_mask, moving_average, naive, seasonal_naive, stat_forecast


@pytest.fixture(scope="module")
def cfg():
    return load_config()


def test_classify_by_history_and_volume(cfg):
    assert classify(np.r_[np.zeros(10), np.full(110, 30.0)], cfg) == "high_volume"
    assert classify(np.r_[np.zeros(10), np.full(110, 3.0)], cfg) == "long_tail"     # long but low volume
    assert classify(np.r_[np.zeros(100), np.full(20, 30.0)], cfg) == "long_tail"    # high volume, short history
    assert classify(np.r_[np.zeros(110), np.full(10, 30.0)], cfg) == "insufficient_history"
    assert classify(np.r_[np.full(100, 5.0), np.zeros(20)], cfg) is None            # stopped selling
    assert trimmed(np.array([0, 0, 3, 0, 2.0])).tolist() == [3, 0, 2]


def test_baseline_models(cfg):
    y = np.arange(1, 61, dtype=float)
    assert naive(y, 3, cfg).tolist() == [60, 60, 60]
    assert seasonal_naive(y, 3, cfg).tolist() == [9, 10, 11]                        # same weeks a year earlier
    assert moving_average(y, 2, cfg).tolist() == [y[-8:].mean()] * 2
    f, fb = stat_forecast("sarima", y[:30], 13, cfg)                                 # too short -> fallback
    assert fb and np.allclose(f, y[:30][-8:].mean())
    f, _ = stat_forecast("exp_smoothing", np.r_[np.full(20, 10.0), np.zeros(10)], 13, cfg)
    assert (f >= 0).all()


def test_backtest_origins_stay_before_the_break(cfg):
    o = B.origins(cfg)
    assert len(o) == cfg["backtest"]["n_origins"] and o == sorted(o)
    assert o[-1] + pd.Timedelta(weeks=cfg["horizon_weeks"] - 1) < pd.Timestamp(cfg["window"]["break"])
    bad = cfg | {"backtest": cfg["backtest"] | {"last_origin": "2017-08-07"}}
    with pytest.raises(ValueError):
        B.origins(bad)


def test_metrics():
    m = B.metrics(np.array([12.0, 8.0, 10.0]), np.array([10.0, 10.0, 10.0]))
    assert m["wape"] == pytest.approx(4 / 30) and m["bias"] == pytest.approx(0) and m["mae"] == pytest.approx(4 / 3)


def _panel(n=10, T=130, seed=0):
    rng = np.random.default_rng(seed)
    weeks = pd.date_range("2015-01-05", periods=T, freq="W-MON")
    base = rng.uniform(5, 60, size=(n, 1))
    vals = rng.poisson(base * (1 + 0.2 * np.sin(np.arange(T) / 8)), size=(n, T)).astype(float)
    vals[0, :100] = 0                                                                # a younger product
    return pd.DataFrame(vals, index=pd.Index(range(1, n + 1), name="product_id"), columns=weeks)


def test_forecasts_do_not_depend_on_the_future(cfg):
    """Changing every week from the origin on leaves all forecasts (statistical and LightGBM) unchanged."""
    M = _panel()
    t = 120
    a, segs_a = B.forecast_origin(M, t, cfg, n_jobs=1)
    M2 = M.copy()
    M2.iloc[:, t:] = 999.0
    b, segs_b = B.forecast_origin(M2, t, cfg, n_jobs=1)
    assert segs_a == segs_b and set(a["model"]) >= {"naive", "lightgbm"}
    pd.testing.assert_frame_equal(a.reset_index(drop=True), b.reset_index(drop=True))


def test_active_mask_uses_past_weeks_only():
    m = np.array([[0, 5, 0, 0, 0, 0]], float)
    assert active_mask(m, 2)[0].tolist() == [False, False, True, True, False, False]


def test_shares_sum_to_one_per_product():
    idx = pd.MultiIndex.from_tuples([(1, 1), (1, 2), (2, 1)], names=["product_id", "warehouse_id"])
    PW = pd.DataFrame([[1, 3, 0, 9], [3, 1, 0, 9], [0, 0, 0, 9]], index=idx, columns=range(4), dtype=float)
    sh = B.shares(PW, 3, 2).set_index(["product_id", "warehouse_id"])["share"]
    assert sh[(1, 1)] == pytest.approx(0.75) and sh[(1, 2)] == pytest.approx(0.25) and sh[(2, 1)] == 0


def test_policy_formulas_and_actions(cfg):
    fc = {1: np.full(13, 10.0)}
    sh = pd.DataFrame({"product_id": [1, 1, 1], "warehouse_id": [1, 2, 3], "share": [0.5, 0.5, 0.0]})
    lt = pd.DataFrame({"product_id": [1, 1, 1], "warehouse_id": [1, 2, 3], "supplier_id": [7, 7, 7],
                       "lead_days": [30, 30, 30], "lead_weeks": [5, 5, 5], "protection_weeks": [6, 6, 6]})
    inv = pd.DataFrame({"product_id": [1, 1, 1], "warehouse_id": [1, 2, 3], "on_hand": [5, 200, 40],
                        "on_order": [0, 0, 0]})
    ratios = np.linspace(0.5, 1.5, 101)
    dists = {("long_tail", 6): ratios}
    p = I.policy(fc, {1: "long_tail"}, {"long_tail": "lightgbm"}, sh, lt, inv, dists, cfg, 13).set_index("warehouse_id")
    E = 0.5 * 60
    z = stats.norm.ppf(cfg["inventory"]["service_level"])
    assert p.loc[1, "expected_lt_demand"] == pytest.approx(E)
    assert p.loc[1, "safety_stock"] == pytest.approx(z * ratios.std() * E)
    assert p.loc[1, "reorder_point"] == pytest.approx(E + z * ratios.std() * E)
    assert p.loc[1, "stockout_probability"] == pytest.approx(1.0) and p.loc[1, "action"] == "reorder"
    assert p.loc[2, "stockout_probability"] == 0 and p.loc[2, "action"] == "ok"
    assert p.loc[3, "action"] == "not_served"


def test_cum_forecast_extends_past_the_horizon():
    f = np.arange(1, 14, dtype=float)
    assert I.cum_forecast(f, 3) == 6
    assert I.cum_forecast(f, 15) == pytest.approx(f.sum() + 2 * f[-4:].mean())


def test_redistribution_moves_surplus_to_deficit(cfg):
    pol = pd.DataFrame({"product_id": [1, 1, 1], "warehouse_id": [1, 2, 3], "action": ["ok", "reorder", "not_served"],
                        "reorder_point": [20.0, 50.0, 0.0], "demand_share": [0.5, 0.5, 0.0],
                        "on_hand": [100, 5, 30], "on_order": [0, 0, 0]})
    routes = pd.DataFrame({"route_id": [11, 12], "origin_warehouse_id": [1, 3], "dest_warehouse_id": [2, 2],
                           "transit_days": [5, 3], "cost_per_unit": [2.0, 1.0]})
    lt = pd.DataFrame({"product_id": [1], "warehouse_id": [2], "lead_days": [40]})
    r = I.redistribution(pol, {1: np.full(13, 4.0)}, routes, lt, cfg)
    assert r.iloc[0]["from_warehouse_id"] == 3 and r.iloc[0]["units"] == 30             # cheapest lane first
    assert r["units"].sum() <= 45 and (r["units"] >= cfg["redistribution"]["min_units"]).all()
    assert r["faster_than_supplier"].all()


def test_stl_finds_a_yearly_season_and_not_in_noise():
    rng = np.random.default_rng(3)
    t = np.arange(156)
    season = 100 + 40 * np.sin(2 * np.pi * t / 52) + rng.normal(0, 3, 156)
    M = pd.DataFrame([season, 100 + rng.normal(0, 20, 156)], index=[1, 2])
    r = B.stl_strength(M, {}).set_index("product_id")
    assert r.loc[1, "seasonal_strength"] > 0.9 and r.loc[1, "year_over_year_corr"] > 0.9
    assert r.loc[2, "year_over_year_corr"] < 0.5 and r.loc[2, "seasonal_strength"] < r.loc[1, "seasonal_strength"]
