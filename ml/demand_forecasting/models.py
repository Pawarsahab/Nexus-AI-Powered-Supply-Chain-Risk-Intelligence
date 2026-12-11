"""Forecasting models (FR-E-3). Every model maps a weekly history (from the first week with demand,
ending the week before the origin) to `h` weekly forecasts, clipped at zero.

Statistical models fit one series at a time. LightGBM is one global model over all products,
trained on direct multi-horizon rows whose targets are all observed before the origin.
"""

from __future__ import annotations

import warnings

import lightgbm as lgb
import numpy as np
import pandas as pd


def naive(y: np.ndarray, h: int, cfg: dict) -> np.ndarray:
    return np.full(h, float(y[-1]))


def seasonal_naive(y: np.ndarray, h: int, cfg: dict) -> np.ndarray:
    if y.size < 52:
        raise ValueError("seasonal naive needs 52 weeks")
    idx = y.size - 52 + np.arange(h)
    return y[idx].astype(float)


def moving_average(y: np.ndarray, h: int, cfg: dict) -> np.ndarray:
    k = cfg["models"]["moving_average_weeks"]
    return np.full(h, float(y[-k:].mean()))


def exp_smoothing(y: np.ndarray, h: int, cfg: dict) -> np.ndarray:
    """Holt-Winters with damped additive trend and additive 52-week seasonality when there are two full
    cycles; damped Holt otherwise; simple exponential smoothing for very short series."""
    from statsmodels.tsa.holtwinters import ExponentialSmoothing, SimpleExpSmoothing

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        if y.size >= 104:
            m = ExponentialSmoothing(y, trend="add", damped_trend=True, seasonal="add", seasonal_periods=52,
                                     initialization_method="estimated").fit()
        elif y.size >= 10:
            m = ExponentialSmoothing(y, trend="add", damped_trend=True, initialization_method="estimated").fit()
        else:
            m = SimpleExpSmoothing(y, initialization_method="estimated").fit()
        return np.asarray(m.forecast(h), dtype=float)


def sarima(y: np.ndarray, h: int, cfg: dict) -> np.ndarray:
    from statsmodels.tsa.statespace.sarimax import SARIMAX

    if y.size < 104:
        raise ValueError("SARIMA needs 104 weeks")
    s = cfg["models"]["sarima"]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        m = SARIMAX(y, order=tuple(s["order"]), seasonal_order=tuple(s["seasonal_order"]), trend="n").fit(disp=False)
        return np.asarray(m.forecast(h), dtype=float)


STAT_MODELS = {"naive": naive, "seasonal_naive": seasonal_naive, "moving_average": moving_average,
               "exp_smoothing": exp_smoothing, "sarima": sarima}


def stat_forecast(name: str, y: np.ndarray, h: int, cfg: dict) -> tuple[np.ndarray, bool]:
    """Forecast with model `name`; falls back to the configured fallback if the model cannot fit.
    Returns (forecast, used_fallback)."""
    try:
        f = STAT_MODELS[name](y, h, cfg)
        if not np.all(np.isfinite(f)):
            raise ValueError("non-finite forecast")
        return np.clip(f, 0, None), False
    except Exception:
        return np.clip(STAT_MODELS[cfg["models"]["fallback"]](y, h, cfg), 0, None), True


# ---------------------------------------------------------------- LightGBM (global, direct multi-horizon)

class GlobalLGB:
    """Features at an origin t (first forecast week) use weeks < t only:
    lags, rolling means, rolling std, weeks since first sale, log scale; plus the horizon and the
    calendar of the target week. Target = demand / scale, weighted by scale so the loss tracks units.
    """

    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.lcfg = cfg["models"]["lightgbm"]
        self.model: lgb.LGBMRegressor | None = None

    # values: (series, weeks) with NaN before each series' first sale; weeks: DatetimeIndex
    def _features(self, values: np.ndarray, weeks: pd.DatetimeIndex, t: int, h: int,
                  brk: pd.Timestamp) -> tuple[np.ndarray, np.ndarray]:
        hist = values[:, :t]
        n = values.shape[0]
        cols = []
        for lag in self.lcfg["lags"]:
            cols.append(hist[:, t - lag] if t - lag >= 0 else np.full(n, np.nan))
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            for w in self.lcfg["rolling"]:
                cols.append(np.nanmean(hist[:, max(0, t - w):t], axis=1))
            cols.append(np.nanstd(hist[:, max(0, t - 8):t], axis=1))
            scale = np.nan_to_num(np.nanmean(hist[:, max(0, t - 13):t], axis=1)) + 1.0
        age = np.sum(~np.isnan(hist), axis=1).astype(float)
        target_week = weeks[t] + pd.Timedelta(weeks=h - 1)
        cols += [age, np.log(scale), np.full(n, h, float), np.full(n, target_week.isocalendar().week, float),
                 np.full(n, target_week.month, float), np.full(n, float(target_week >= brk))]
        X = np.column_stack(cols)
        for i, _lag in enumerate(self.lcfg["lags"]):       # lags as a share of scale (scale-free)
            X[:, i] = X[:, i] / scale
        for j in range(len(self.lcfg["rolling"]) + 1):
            X[:, len(self.lcfg["lags"]) + j] /= scale
        return X, scale

    def fit(self, values: np.ndarray, weeks: pd.DatetimeIndex, origin_idx: int, brk: pd.Timestamp,
            active: np.ndarray) -> GlobalLGB:
        """Train on every past origin t' and horizon h whose target week t'+h-1 < origin_idx.
        `active`: (series, weeks) bool, True where the series had demand in the 8 weeks before that week."""
        H = self.cfg["horizon_weeks"]
        Xs, ys, ws = [], [], []
        for tp in range(13, origin_idx):
            rows = active[:, tp]
            if not rows.any():
                continue
            for h in range(1, H + 1):
                tgt = tp + h - 1
                if tgt >= origin_idx:
                    break
                X, scale = self._features(values[rows], weeks, tp, h, brk)
                y = np.nan_to_num(values[rows, tgt])
                Xs.append(X); ys.append(y / scale); ws.append(scale)
        X, y, w = np.vstack(Xs), np.concatenate(ys), np.concatenate(ws)
        self.model = lgb.LGBMRegressor(n_estimators=self.lcfg["n_estimators"], learning_rate=self.lcfg["learning_rate"],
                                       num_leaves=self.lcfg["num_leaves"],
                                       min_child_samples=self.lcfg["min_child_samples"],
                                       random_state=self.cfg["seed"], n_jobs=4, verbose=-1)
        self.model.fit(X, y, sample_weight=w)
        self.n_train_rows = len(y)
        return self

    def predict(self, values: np.ndarray, weeks: pd.DatetimeIndex, origin_idx: int, brk: pd.Timestamp) -> np.ndarray:
        """(series, H) forecasts for the origin. `weeks` must extend H weeks past the origin."""
        if self.model is None:
            raise RuntimeError("predict() needs fit() first")
        H = self.cfg["horizon_weeks"]
        out = np.zeros((values.shape[0], H))
        for h in range(1, H + 1):
            X, scale = self._features(values, weeks, origin_idx, h, brk)
            out[:, h - 1] = np.clip(self.model.predict(X) * scale, 0, None)
        return out


def nan_before_first_sale(m: np.ndarray) -> np.ndarray:
    v = m.astype(float).copy()
    seen = np.cumsum(v > 0, axis=1) > 0
    v[~seen] = np.nan
    return v


def active_mask(m: np.ndarray, weeks_back: int) -> np.ndarray:
    """active[i, t] = series i had demand in weeks t-weeks_back .. t-1."""
    c = np.cumsum(np.pad(m > 0, ((0, 0), (1, 0))).astype(int), axis=1)
    t = np.arange(m.shape[1])
    lo = np.maximum(t - weeks_back, 0)
    return (c[:, t] - c[:, lo]) > 0
