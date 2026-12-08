"""Registry and storage for Phase 7: MLflow run + ml.model_registry row (one production version of
`demand_forecast`), weekly forecasts in ml.inventory_forecasts, policies in analytics.inventory_policy and
transfer candidates in analytics.redistribution_candidates. Re-running replaces rows for the same as-of date."""

from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np
import pandas as pd
from sqlalchemy import Engine, text

from ml.shipment_delay.registry import _setup, data_snapshot, next_version, promote

os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")
import mlflow  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
MODEL_NAME = "demand_forecast"


def register(engine: Engine, cfg: dict, metrics: dict) -> dict:
    version = next_version(engine, MODEL_NAME)
    out_dir = ROOT / "artifacts" / "models" / MODEL_NAME / version
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "metrics.json").write_text(json.dumps(metrics, indent=1, default=str), encoding="utf-8")
    (out_dir / "config.json").write_text(json.dumps(cfg, indent=1, default=str), encoding="utf-8")
    _setup(MODEL_NAME)
    with mlflow.start_run(run_name=f"{MODEL_NAME}-{version}") as run:
        mlflow.set_tags({"data_origin": "real demand; synthetic warehouses, lead times and inventory",
                         "method_version": cfg["method_version"]})
        mlflow.log_params({f"chosen_{s}": c["model"] for s, c in metrics["chosen"].items()}
                          | {"n_origins": cfg["backtest"]["n_origins"], "horizon_weeks": cfg["horizon_weeks"],
                             "service_level": cfg["inventory"]["service_level"]})
        mlflow.log_metrics({f"wape_{s}": c["wape"] for s, c in metrics["chosen"].items() if c["wape"] is not None}
                           | {f"naive_wape_{s}": c["naive_wape"] for s, c in metrics["chosen"].items()
                              if c.get("naive_wape") is not None}
                           | {"stockout_brier": metrics["calibration"]["brier"],
                              "cycle_service_level_achieved": metrics["calibration"]["cycle_service_level_achieved"]})
        mlflow.log_artifact(str(out_dir / "metrics.json"))
        run_id = run.info.run_id
    with engine.begin() as conn:
        model_id = conn.execute(text("""
            INSERT INTO ml.model_registry (name, version, stage, mlflow_run_id, metrics, data_snapshot)
            VALUES (:n, :v, 'candidate', :r, CAST(:m AS jsonb), :d) RETURNING model_id"""),
            {"n": MODEL_NAME, "v": version, "r": run_id, "m": json.dumps(metrics, default=str),
             "d": data_snapshot(engine)}).scalar_one()
    # Every segment's chosen model is at least as good as the naive baseline on backtest WAPE (naive is
    # a candidate), so the new version replaces the previous one.
    promote(engine, MODEL_NAME, version)
    return {"model_id": model_id, "version": version, "run_id": run_id}


def _none(v):
    return None if v is None or (isinstance(v, float) and np.isnan(v)) else v


def store_forecasts(engine: Engine, model_id: int, origin: pd.Timestamp, product_fc: dict, intervals: dict,
                    segments: dict, sh: pd.DataFrame) -> int:
    rows = []
    for pid, f in product_fc.items():
        seg = segments[pid]
        for h, y in enumerate(f, start=1):
            lo, hi = intervals.get((seg, h), (np.nan, np.nan))
            date = (origin + pd.Timedelta(weeks=h - 1)).date()
            rows.append({"p": int(pid), "w": None, "m": model_id, "o": origin.date(), "d": date, "hd": 7 * h,
                         "y": round(float(y), 3),
                         "lo": _none(round(max(0.0, lo * (y + 1) - 1), 3)) if not np.isnan(lo) else None,
                         "hi": _none(round(hi * (y + 1) - 1, 3)) if not np.isnan(hi) else None})
    served = sh[(sh["share"] > 0) & sh["product_id"].isin(product_fc)]
    for r in served.itertuples(index=False):
        for h, y in enumerate(product_fc[r.product_id], start=1):
            rows.append({"p": int(r.product_id), "w": int(r.warehouse_id), "m": model_id, "o": origin.date(),
                         "d": (origin + pd.Timedelta(weeks=h - 1)).date(), "hd": 7 * h,
                         "y": round(float(y * r.share), 3), "lo": None, "hi": None})
    with engine.begin() as conn:
        conn.execute(text("""DELETE FROM ml.inventory_forecasts WHERE forecast_origin = :o AND model_id IN
                             (SELECT model_id FROM ml.model_registry WHERE name = :n)"""),
                     {"o": origin.date(), "n": MODEL_NAME})
        conn.execute(text("""INSERT INTO ml.inventory_forecasts (product_id, warehouse_id, model_id, forecast_origin,
                             forecast_date, horizon_days, yhat, yhat_lower, yhat_upper)
                             VALUES (:p, :w, :m, :o, :d, :hd, :y, :lo, :hi)"""), rows)
    return len(rows)


def store_policy(engine: Engine, pol: pd.DataFrame, as_of: pd.Timestamp, model_id: int, cfg: dict, lt: pd.DataFrame) -> int:
    meta = lt.set_index(["product_id", "warehouse_id"])[["supplier_id", "lead_days"]]
    rows = []
    for r in pol.itertuples(index=False):
        m = meta.loc[(r.product_id, r.warehouse_id)] if (r.product_id, r.warehouse_id) in meta.index else None
        comp = {"data_origin": "derived: real demand forecast, synthetic inventory and lead times",
                "primary_supplier_id": int(m["supplier_id"]) if m is not None else None,
                "lead_days": int(m["lead_days"]) if m is not None else None,
                "allocation_weeks": cfg["inventory"]["allocation_weeks"]}
        rows.append({"p": int(r.product_id), "w": int(r.warehouse_id), "a": as_of.date(), "s": r.segment,
                     "mn": r.model_name, "mid": model_id, "pw": int(r.protection_weeks), "sh": float(r.demand_share),
                     "e": round(float(r.expected_lt_demand), 3), "sd": round(float(r.sigma_lt_demand), 3),
                     "sl": float(r.service_level), "ss": round(float(r.safety_stock), 3),
                     "rop": round(float(r.reorder_point), 3), "oh": int(r.on_hand), "oo": int(r.on_order),
                     "po": None if pd.isna(r.stockout_probability) else round(float(r.stockout_probability), 5),
                     "dos": None if pd.isna(r.days_of_supply) else round(float(r.days_of_supply), 1),
                     "act": r.action, "c": json.dumps(comp), "v": cfg["method_version"]})
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM analytics.inventory_policy WHERE as_of_date = :a AND method_version = :v"),
                     {"a": as_of.date(), "v": cfg["method_version"]})
        if rows:
            conn.execute(text("""INSERT INTO analytics.inventory_policy (product_id, warehouse_id, as_of_date, segment,
                    model_name, model_id, protection_weeks, demand_share, expected_lt_demand, sigma_lt_demand,
                    service_level, safety_stock, reorder_point, on_hand, on_order, stockout_probability,
                    days_of_supply, action, components, method_version)
                    VALUES (:p, :w, :a, :s, :mn, :mid, :pw, :sh, :e, :sd, :sl, :ss, :rop, :oh, :oo, :po, :dos, :act,
                            CAST(:c AS jsonb), :v)"""), rows)
    return len(rows)


def store_redistribution(engine: Engine, red: pd.DataFrame, as_of: pd.Timestamp, cfg: dict) -> int:
    with engine.begin() as conn:
        conn.execute(text("""DELETE FROM analytics.redistribution_candidates
                             WHERE as_of_date = :a AND method_version = :v"""),
                     {"a": as_of.date(), "v": cfg["method_version"]})
        if len(red):
            conn.execute(text("""INSERT INTO analytics.redistribution_candidates (as_of_date, product_id,
                    from_warehouse_id, to_warehouse_id, units, route_id, transit_days, est_cost,
                    faster_than_supplier, method_version)
                    VALUES (:a, :p, :f, :t, :u, :r, :td, :c, :fs, :v)"""),
                [{"a": as_of.date(), "p": int(r.product_id), "f": int(r.from_warehouse_id), "t": int(r.to_warehouse_id),
                  "u": int(r.units), "r": int(r.route_id), "td": int(r.transit_days), "c": float(r.est_cost),
                  "fs": bool(r.faster_than_supplier), "v": cfg["method_version"]} for r in red.itertuples(index=False)])
    return len(red)
