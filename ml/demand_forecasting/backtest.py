"""Rolling-origin backtest (FR-E-4), model selection per segment (FR-E-5), trend and seasonality
(FR-E-2), error distributions for intervals and lead-time demand.

Everything runs inside the pre-break window (data limitation L4). At each origin, models see only
weeks before the origin; the segment of a series is decided from the same history.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from joblib import Parallel, delayed

from ml.demand_forecasting.data import classify, to_matrix, trimmed
from ml.demand_forecasting.models import GlobalLGB, active_mask, nan_before_first_sale, stat_forecast

SEGMENTS = ["high_volume", "long_tail", "insufficient_history"]


def origins(cfg: dict) -> list[pd.Timestamp]:
    b = cfg["backtest"]
    last = pd.Timestamp(b["last_origin"])
    out = [last - pd.Timedelta(weeks=b["step_weeks"] * i) for i in range(b["n_origins"])][::-1]
    end = out[-1] + pd.Timedelta(weeks=cfg["horizon_weeks"] - 1)
    if end >= pd.Timestamp(cfg["window"]["break"]):
        raise ValueError("backtest horizon crosses the regime break")
    return out


def pre_break_matrix(weekly: pd.DataFrame, cfg: dict, key="product_id") -> pd.DataFrame:
    end = pd.Timestamp(cfg["window"]["break"]) - pd.Timedelta(weeks=1)
    return to_matrix(weekly, cfg["window"]["start"], str(end.date()), key)


def _stat_task(o, pid, seg, y, models, H, cfg):
    out = []
    for m in models:
        f, fb = stat_forecast(m, y, H, cfg)
        out.append((o, pid, seg, m, f, fb))
    return out


def forecast_origin(M: pd.DataFrame, t: int, cfg: dict, n_jobs: int = -1, regime_start: int = 0,
                    lgb_model: GlobalLGB | None = None) -> tuple[pd.DataFrame, dict]:
    """Forecast every active product at origin index t (weeks < t are history).

    regime_start: first column the statistical models may use (the live run uses the post-break
    regime only). Returns (long frame of forecasts, segments).
    """
    H = cfg["horizon_weeks"]
    vals = M.to_numpy()
    o = M.columns[t] if t < M.shape[1] else M.columns[-1] + pd.Timedelta(weeks=t - M.shape[1] + 1)
    segs, tasks = {}, []
    for i, pid in enumerate(M.index):
        hist = vals[i, regime_start:t]
        seg = classify(hist, cfg)
        if seg is None:
            continue
        segs[pid] = seg
        models = [m for m in cfg["models"]["candidates"][seg] if m != "lightgbm"]
        tasks.append(delayed(_stat_task)(o, pid, seg, trimmed(hist), models, H, cfg))
    res = Parallel(n_jobs=n_jobs)(tasks) if tasks else []
    rows = [r for batch in res for r in batch]
    need_lgb = [pid for pid, s in segs.items() if "lightgbm" in cfg["models"]["candidates"][s]]
    if need_lgb:
        brk = pd.Timestamp(cfg["window"]["break"])
        weeks = pd.DatetimeIndex(list(M.columns[:t]) + [M.columns[0] + pd.Timedelta(weeks=t + k) for k in range(H)])
        v = nan_before_first_sale(vals[:, :t])
        v = np.hstack([v, np.full((v.shape[0], H), np.nan)])
        model = lgb_model or GlobalLGB(cfg).fit(v, weeks, t, brk, active_mask(np.nan_to_num(v), cfg["segments"]["active_weeks"]))
        pred = model.predict(v, weeks, t, brk)
        idx = {pid: i for i, pid in enumerate(M.index)}
        rows += [(o, pid, segs[pid], "lightgbm", pred[idx[pid]], False) for pid in need_lgb]
    long = pd.DataFrame([(o, pid, seg, m, h + 1, float(f[h]), fb) for o, pid, seg, m, f, fb in rows for h in range(H)],
                        columns=["origin", "product_id", "segment", "model", "h", "yhat", "fallback"])
    return long, segs


def run(weekly_p: pd.DataFrame, cfg: dict, n_jobs: int = -1) -> dict:
    M = pre_break_matrix(weekly_p, cfg)
    H = cfg["horizon_weeks"]
    frames, unforecast = [], []
    for o in origins(cfg):
        t = M.columns.get_loc(o)
        fc, segs = forecast_origin(M, t, cfg, n_jobs)
        act = M.iloc[:, t:t + H]
        a = act.stack().rename("actual").reset_index()
        a.columns = ["product_id", "week", "actual"]
        a["h"] = ((a["week"] - o).dt.days // 7 + 1).astype(int)
        frames.append(fc.merge(a[["product_id", "h", "actual"]], on=["product_id", "h"], how="left"))
        tot = act.to_numpy().sum()
        new = act.loc[[p for p in act.index if p not in segs]].to_numpy().sum()
        unforecast.append({"origin": o.date(), "horizon_units": int(tot), "units_from_unforecast_products": int(new),
                           "share": round(new / tot, 4) if tot else 0.0})
    fc = pd.concat(frames, ignore_index=True)
    summary = summarise(fc, cfg)
    chosen = select(summary, cfg)
    return {"forecasts": fc, "summary": summary, "chosen": chosen, "unforecast": pd.DataFrame(unforecast),
            "per_origin": per_origin(fc, chosen), "matrix": M}


def metrics(yhat: np.ndarray, actual: np.ndarray) -> dict:
    e = yhat - actual
    s = actual.sum()
    return {"n": int(len(e)), "actual_units": float(s), "mae": float(np.abs(e).mean()),
            "rmse": float(np.sqrt((e ** 2).mean())),
            "wape": float(np.abs(e).sum() / s) if s > 0 else np.nan, "bias": float(e.sum() / s) if s > 0 else np.nan}


def summarise(fc: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    rows = []
    buckets = {"all": [1, cfg["horizon_weeks"]], **cfg["horizon_buckets"]}
    for (seg, m), g in fc.groupby(["segment", "model"]):
        for b, (lo, hi) in buckets.items():
            x = g[(g["h"] >= lo) & (g["h"] <= hi)]
            rows.append({"segment": seg, "model": m, "bucket": b, "series": int(x["product_id"].nunique()),
                         "fallbacks": int(x.drop_duplicates(["origin", "product_id"])["fallback"].sum()),
                         **metrics(x["yhat"].to_numpy(), x["actual"].to_numpy())})
    s = pd.DataFrame(rows)
    naive = s[s["model"] == "naive"].set_index(["segment", "bucket"])["wape"]
    s["wape_vs_naive"] = s.apply(lambda r: r["wape"] / naive.get((r["segment"], r["bucket"]), np.nan), axis=1)
    return s


def select(summary: pd.DataFrame, cfg: dict) -> dict:
    """Best model per segment on backtest WAPE over horizons 1-13 (FR-E-5)."""
    out = {}
    for seg in SEGMENTS:
        s = summary[(summary["segment"] == seg) & (summary["bucket"] == "all")
                    & summary["model"].isin(cfg["models"]["candidates"][seg])].dropna(subset=["wape"])
        if s.empty:
            out[seg] = {"model": cfg["models"]["fallback"], "wape": None, "reason": "no backtest data; fallback"}
            continue
        best = s.sort_values(["wape", "model"]).iloc[0]
        naive = s[s["model"] == "naive"]["wape"]
        out[seg] = {"model": best["model"], "wape": round(float(best["wape"]), 4), "bias": round(float(best["bias"]), 4),
                    "naive_wape": round(float(naive.iloc[0]), 4) if len(naive) else None,
                    "series": int(best["series"]), "reason": "lowest backtest WAPE"}
    return out


def per_origin(fc: pd.DataFrame, chosen: dict) -> pd.DataFrame:
    rows = []
    for seg, c in chosen.items():
        for o, g in fc[fc["segment"] == seg].groupby("origin"):
            m = g[g["model"] == c["model"]]; n = g[g["model"] == "naive"]
            if m.empty or n.empty:
                continue
            rows.append({"segment": seg, "origin": o.date(), "chosen": c["model"],
                         "wape_chosen": metrics(m["yhat"].to_numpy(), m["actual"].to_numpy())["wape"],
                         "wape_naive": metrics(n["yhat"].to_numpy(), n["actual"].to_numpy())["wape"]})
    return pd.DataFrame(rows)


def chosen_forecasts(fc: pd.DataFrame, chosen: dict) -> pd.DataFrame:
    keep = [(s, c["model"]) for s, c in chosen.items()]
    mask = np.zeros(len(fc), bool)
    for s, m in keep:
        mask |= (fc["segment"] == s).to_numpy() & (fc["model"] == m).to_numpy()
    return fc[mask]


# ------------------------------------------------------------------ warehouse allocation and errors

def shares(PW: pd.DataFrame, t: int, weeks: int) -> pd.DataFrame:
    """Each warehouse's share of its product's demand in the `weeks` weeks before column t.
    PW is indexed by (product_id, warehouse_id)."""
    w = PW.iloc[:, max(0, t - weeks):t].sum(axis=1)
    tot = w.groupby(level=0).transform("sum")
    return (w / tot.replace(0, np.nan)).fillna(0.0).rename("share").reset_index()


def warehouse_errors(chosen_fc: pd.DataFrame, PW: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    """Cumulative k-week forecasts vs actuals at product-warehouse level for every backtest origin.
    Rows: origin, product, warehouse, segment, k, forecast_k, actual_k, share."""
    H = cfg["horizon_weeks"]
    rows = []
    for o, g in chosen_fc.groupby("origin"):
        t = PW.columns.get_loc(o)
        sh = shares(PW, t, cfg["inventory"]["allocation_weeks"])
        act = PW.iloc[:, t:t + H].to_numpy().cumsum(axis=1)
        act_idx = {k: i for i, k in enumerate(PW.index)}
        prod = g.pivot(index="product_id", columns="h", values="yhat").reindex(columns=range(1, H + 1))
        segs = g.drop_duplicates("product_id").set_index("product_id")["segment"]
        cum = prod.to_numpy().cumsum(axis=1)
        pidx = {p: i for i, p in enumerate(prod.index)}
        for r in sh.itertuples(index=False):
            if r.product_id not in pidx:
                continue
            f = cum[pidx[r.product_id]] * r.share
            a = act[act_idx[(r.product_id, r.warehouse_id)]]
            for k in range(H):
                rows.append((o, r.product_id, r.warehouse_id, segs[r.product_id], k + 1, f[k], a[k], r.share))
    return pd.DataFrame(rows, columns=["origin", "product_id", "warehouse_id", "segment", "k", "forecast_k",
                                       "actual_k", "share"])


def ratio_dists(we: pd.DataFrame, origins_used) -> dict:
    """Empirical distribution of actual/forecast for k-week demand at served pairs (share > 0),
    by segment and k: the forecast distribution used for stockout probability (FR-E-7)."""
    x = we[(we["share"] > 0) & (we["forecast_k"] > 0) & we["origin"].isin(origins_used)]
    out = {}
    for (seg, k), g in x.groupby(["segment", "k"]):
        out[(seg, int(k))] = np.sort((g["actual_k"] / g["forecast_k"]).to_numpy())
    return out


def warehouse_wape(we: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    """Weekly-equivalent WAPE at product-warehouse level, k = 1 (next week) and k = 13 (whole horizon),
    including demand that appears at warehouses with zero allocated share."""
    rows = []
    for (seg, k), g in we[we["k"].isin([1, 4, cfg["horizon_weeks"]])].groupby(["segment", "k"]):
        a = g["actual_k"].sum()
        rows.append({"segment": seg, "k_weeks": int(k), "pairs": len(g),
                     "wape": float((g["forecast_k"] - g["actual_k"]).abs().sum() / a) if a else np.nan,
                     "share_of_actual_at_unallocated_pairs": float(g.loc[g["share"] == 0, "actual_k"].sum() / a) if a else np.nan})
    return pd.DataFrame(rows)


def product_interval_quantiles(chosen_fc: pd.DataFrame, cfg: dict, origins_used) -> dict:
    """Per segment and horizon: quantiles of (actual + 1) / (yhat + 1) for the product-level interval."""
    c = cfg["interval_coverage"]
    lo_q, hi_q = (1 - c) / 2, 1 - (1 - c) / 2
    x = chosen_fc[chosen_fc["origin"].isin(origins_used)]
    out = {}
    for (seg, h), g in x.groupby(["segment", "h"]):
        r = (g["actual"] + 1) / (g["yhat"] + 1)
        out[(seg, int(h))] = (float(r.quantile(lo_q)), float(r.quantile(hi_q)))
    return out


def interval_coverage(chosen_fc: pd.DataFrame, q: dict, origins_used) -> pd.DataFrame:
    x = chosen_fc[chosen_fc["origin"].isin(origins_used)].copy()
    lo = np.array([q.get((s, h), (np.nan, np.nan))[0] for s, h in zip(x["segment"], x["h"])])
    hi = np.array([q.get((s, h), (np.nan, np.nan))[1] for s, h in zip(x["segment"], x["h"])])
    x["inside"] = ((x["actual"] + 1) >= lo * (x["yhat"] + 1)) & ((x["actual"] + 1) <= hi * (x["yhat"] + 1))
    x = x[~np.isnan(lo)]
    return x.groupby("segment")["inside"].agg(["mean", "size"]).rename(columns={"mean": "coverage", "size": "n"}).reset_index()


# ------------------------------------------------------------------ STL (FR-E-2)

def stl_strength(M: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    """Trend and seasonal strength (Hyndman's F_T, F_S in [0, 1]) per product with two full yearly cycles.

    With fewer than three cycles STL's seasonal component also absorbs noise, so the year-over-year
    correlation of the first two years' weekly demand is reported beside it: a pattern that repeats
    shows up there too."""
    from statsmodels.tsa.seasonal import STL

    rows = []
    for pid, row in M.iterrows():
        y = trimmed(row.to_numpy())
        if y.size < 104:
            continue
        r = STL(y, period=52, robust=True).fit()
        var_r = np.var(r.resid)
        ft = max(0.0, 1 - var_r / np.var(r.resid + r.trend))
        fs = max(0.0, 1 - var_r / np.var(r.resid + r.seasonal))
        rows.append({"product_id": pid, "weeks": int(y.size), "units": int(y.sum()),
                     "trend_strength": round(ft, 3), "seasonal_strength": round(fs, 3),
                     "year_over_year_corr": round(float(np.corrcoef(y[:52], y[52:104])[0, 1]), 3)})
    return pd.DataFrame(rows).sort_values("units", ascending=False)
