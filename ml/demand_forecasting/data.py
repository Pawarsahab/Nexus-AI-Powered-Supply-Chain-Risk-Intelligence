"""Demand aggregation (FR-E-1) and series classification.

Grains:
- product-day:            daily_product_demand()
- product-warehouse-week: weekly_demand(by_warehouse=True)
- product-week:           weekly_demand()  (the forecasting grain, see ADR 0005)

Weeks start on Monday. Missing weeks inside a series are zero demand.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from sqlalchemy import Engine, text

ROOT = Path(__file__).resolve().parents[2]


def load_config(path: Path | None = None) -> dict:
    return yaml.safe_load((path or ROOT / "configs" / "demand_forecast.yaml").read_text(encoding="utf-8"))


def daily_product_demand(engine: Engine) -> pd.DataFrame:
    sql = """SELECT product_id, demand_date, sum(units)::int AS units, sum(order_lines)::int AS order_lines
             FROM core.demand_history GROUP BY 1, 2 ORDER BY 1, 2"""
    with engine.connect() as conn:
        d = pd.read_sql(text(sql), conn)
    d["demand_date"] = pd.to_datetime(d["demand_date"])
    return d


def weekly_demand(engine: Engine, by_warehouse: bool = False) -> pd.DataFrame:
    keys = "product_id, warehouse_id" if by_warehouse else "product_id"
    sql = f"""SELECT {keys}, date_trunc('week', demand_date)::date AS week, sum(units)::int AS units
              FROM core.demand_history GROUP BY {keys}, week ORDER BY {keys}, week"""
    with engine.connect() as conn:
        d = pd.read_sql(text(sql), conn)
    d["week"] = pd.to_datetime(d["week"])
    return d


def to_matrix(weekly: pd.DataFrame, start: str, end: str, key: str | list = "product_id") -> pd.DataFrame:
    """Wide matrix (series x weeks) from `start` to `end` inclusive, zero-filled."""
    weeks = pd.date_range(start, end, freq="W-MON")
    m = weekly.pivot_table(index=key, columns="week", values="units", aggfunc="sum", fill_value=0)
    return m.reindex(columns=weeks, fill_value=0).astype(float)


def classify(history: np.ndarray, cfg: dict) -> str | None:
    """Segment of one series given its history up to (excluding) the origin. None = not active.

    History length counts from the first week with demand.
    """
    s = cfg["segments"]
    nz = np.flatnonzero(history > 0)
    if nz.size == 0 or history[-s["active_weeks"]:].sum() == 0:
        return None
    n = history.size - nz[0]
    hv = s["high_volume"]
    if n >= hv["min_history_weeks"] and history[-26:].mean() >= hv["min_mean_weekly_units"]:
        return "high_volume"
    if n >= s["long_tail"]["min_history_weeks"]:
        return "long_tail"
    return "insufficient_history"


def trimmed(history: np.ndarray) -> np.ndarray:
    """History from the first week with demand."""
    nz = np.flatnonzero(history > 0)
    return history[nz[0]:] if nz.size else history[:0]
