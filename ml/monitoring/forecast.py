"""Accuracy of the demand forecast after the October 2017 break, by replaying forecasts at later dates and
comparing them with what was then sold. The models were chosen on pre-break data (limitation L4), so this is
the check that says whether that choice still holds."""

from __future__ import annotations

import pandas as pd

from ml.demand_forecasting.backtest import forecast_origin
from ml.demand_forecasting.backtest import metrics as fc_metrics
from ml.demand_forecasting.data import to_matrix


def status_of(wape: float, naive: float, ref: float | None, share: float | None, cfg: dict) -> tuple[str, list[str]]:
    why: list[str] = []
    status = "ok"
    if share is not None and share < cfg["min_share_of_units"]:
        why.append(f"only {share:.0%} of the units sold were of products that had a forecast")
        status = "act"
    if ref is not None and wape > ref + cfg["max_wape_increase"]:
        why.append(f"WAPE {wape:.3f} is more than {cfg['max_wape_increase']} above the backtest's {ref:.3f}")
        status = "act"
    if wape > naive - cfg["min_gain_over_naive"]:
        why.append(f"WAPE {wape:.3f} is not better than the naive forecast's {naive:.3f}")
        status = "act" if status == "act" else "watch"
    return status, why


def nothing_helps(rows: list[dict], cfg: dict) -> bool:
    """True when, in every period, the best candidate was no better than forecasting zero."""
    best = [min(r["metrics"]["candidate_wape"].values()) for r in rows if r["metrics"].get("candidate_wape")]
    return bool(best) and min(best) >= cfg["useless_wape"]


def run(weekly: pd.DataFrame, chosen: dict, fc_cfg: dict, cfg: dict) -> list[dict]:
    """`chosen` is the stored selection {segment: {model, wape, ...}} of the model version in use."""
    H = cfg["horizon_weeks"]
    M = to_matrix(weekly, fc_cfg["window"]["start"], fc_cfg["window"]["last_full_week"])
    regime = M.columns.get_loc(pd.Timestamp(fc_cfg["window"]["break"]))
    rows = []
    for o in (pd.Timestamp(x) for x in cfg["origins"]):
        t = M.columns.get_loc(o)
        fc, segs = forecast_origin(M, t, fc_cfg, regime_start=regime)
        fc = fc[fc["h"] <= H]
        act = M.iloc[:, t:t + H]
        fc["actual"] = [act.iat[act.index.get_loc(r.product_id), r.h - 1] for r in fc.itertuples()]
        use = pd.concat([g[g["model"] == chosen[s]["model"]] for s, g in fc.groupby("segment")])
        naive = fc[fc["model"] == "naive"]
        m = fc_metrics(use["yhat"].to_numpy(), use["actual"].to_numpy())
        nv = fc_metrics(naive["yhat"].to_numpy(), naive["actual"].to_numpy())
        by_seg = {}
        for s, g in use.groupby("segment"):
            n = naive[naive["segment"] == s]
            by_seg[s] = {"model": chosen[s]["model"], "products": int(g["product_id"].nunique()),
                         "units": float(g["actual"].sum()),
                         "wape": round(float(fc_metrics(g["yhat"].to_numpy(), g["actual"].to_numpy())["wape"]), 4),
                         "naive_wape": round(float(fc_metrics(n["yhat"].to_numpy(), n["actual"].to_numpy())["wape"]), 4),
                         "backtest_wape": chosen[s].get("wape")}
        # the backtest WAPE to compare with, weighted by the units each segment actually sold
        pairs = [(v["units"], v["backtest_wape"]) for v in by_seg.values() if v["backtest_wape"] is not None]
        ref = sum(u * w for u, w in pairs) / sum(u for u, _ in pairs) if sum(u for u, _ in pairs) else None
        total = float(act.to_numpy().sum())
        share = float(use["actual"].sum()) / total if total else None
        # every candidate on every product, whatever segment it belongs to: would another model have been useful?
        wapes = {k: round(float(fc_metrics(g["yhat"].to_numpy(), g["actual"].to_numpy())["wape"]), 4)
                 for k, g in fc.groupby("model") if g["product_id"].nunique() == use["product_id"].nunique()}
        status, why = status_of(m["wape"], nv["wape"], ref, share, cfg)
        rows.append({"period_start": o.date(), "period_end": (o + pd.Timedelta(weeks=H)).date(),
                     "n": int(use["product_id"].nunique()), "status": status, "reasons": why, "metrics": {
                         "wape": round(float(m["wape"]), 4), "naive_wape": round(float(nv["wape"]), 4),
                         "bias": round(float(m["bias"]), 4), "backtest_wape": round(ref, 4) if ref else None,
                         "share_of_units_forecast": round(share, 4) if share is not None else None,
                         "candidate_wape": wapes, "by_segment": by_seg}})
    return rows
