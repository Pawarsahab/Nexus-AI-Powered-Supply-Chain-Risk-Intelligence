"""Phase 7 end to end: backtest, selection, checks, live forecast at the end of the data, inventory
policy, redistribution candidates, storage."""

from __future__ import annotations

import numpy as np
import pandas as pd
from sqlalchemy import Engine

from ml.demand_forecasting import backtest as B
from ml.demand_forecasting import inventory as I
from ml.demand_forecasting import store as S
from ml.demand_forecasting.data import to_matrix, weekly_demand


def live_origin(cfg: dict) -> pd.Timestamp:
    return pd.Timestamp(cfg["window"]["last_full_week"]) + pd.Timedelta(weeks=1)


def run(engine: Engine, cfg: dict, n_jobs: int = -1) -> dict:
    wp = weekly_demand(engine)
    wpw = weekly_demand(engine, by_warehouse=True)
    bt = B.run(wp, cfg, n_jobs)
    cf = B.chosen_forecasts(bt["forecasts"], bt["chosen"])
    PW = B.pre_break_matrix(wpw, cfg, key=["product_id", "warehouse_id"])
    we = B.warehouse_errors(cf, PW, cfg)
    origins = B.origins(cfg)
    half = len(origins) // 2
    fit, ev = origins[:half], origins[half:]

    # out-of-sample checks: distributions from the first half of the origins, judged on the second half
    lt = I.lead_times(engine, cfg["inventory"]["review_period_weeks"])
    cal_table, cal = I.calibration(cf, PW, lt, engine, B.ratio_dists(we, fit), cfg, ev, B.shares)
    coverage = B.interval_coverage(cf, B.product_interval_quantiles(cf, cfg, fit), ev)

    # live: all origins feed the distributions; models see the post-break regime only (L4)
    dists = B.ratio_dists(we, origins)
    q = B.product_interval_quantiles(cf, cfg, origins)
    origin = live_origin(cfg)
    last = cfg["window"]["last_full_week"]
    M = to_matrix(wp, cfg["window"]["start"], last)
    t = M.shape[1]
    regime_start = M.columns.get_loc(pd.Timestamp(cfg["window"]["break"]))
    live_all, segs = B.forecast_origin(M, t, cfg, n_jobs, regime_start=regime_start)
    models = {s: c["model"] for s, c in bt["chosen"].items()}
    live = pd.concat([g[g["model"] == models[s]] for s, g in live_all.groupby("segment")], ignore_index=True)
    product_fc = {p: g.sort_values("h")["yhat"].to_numpy() for p, g in live.groupby("product_id")}
    PWf = to_matrix(wpw, cfg["window"]["start"], last, ["product_id", "warehouse_id"])
    sh = B.shares(PWf, PWf.shape[1], cfg["inventory"]["allocation_weeks"])
    inv = I.inventory_at(engine, (origin - pd.Timedelta(days=1)).date())
    pol = I.policy(product_fc, segs, models, sh, lt, inv, dists, cfg, cfg["horizon_weeks"])
    red = I.redistribution(pol, product_fc, I.transfer_routes(engine), lt, cfg)

    summary = bt["summary"]
    metrics = {"method_version": cfg["method_version"], "chosen": bt["chosen"],
               "backtest": summary[summary["bucket"] == "all"].round(4).to_dict("records"),
               "calibration": cal, "interval_coverage": coverage.round(4).to_dict("records"),
               "live_origin": origin.date(), "live_regime": "post-break weeks only"}
    reg = S.register(engine, cfg, metrics)
    n_fc = S.store_forecasts(engine, reg["model_id"], origin, product_fc, q, segs, sh)
    n_pol = S.store_policy(engine, pol, origin, reg["model_id"], cfg, lt)
    n_red = S.store_redistribution(engine, red, origin, cfg)
    return {"bt": bt, "chosen_fc": cf, "warehouse_errors": we, "warehouse_wape": B.warehouse_wape(we, cfg),
            "calibration_table": cal_table, "calibration": cal, "coverage": coverage, "stl": B.stl_strength(bt["matrix"], cfg),
            "live": live, "live_segments": segs, "policy": pol, "redistribution": red, "registry": reg,
            "stored": {"forecast_rows": n_fc, "policy_rows": n_pol, "redistribution_rows": n_red},
            "origin": origin, "PW": PW, "eval_origins": ev, "fit_origins": fit,
            "weekly_total": wp.groupby("week")["units"].sum()}
