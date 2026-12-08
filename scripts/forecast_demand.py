"""Backtest demand models, forecast from the end of the data, set inventory policies and write reports/phase7.

Usage (repository root, database loaded and migrated to 0003):
    python scripts/forecast_demand.py
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")

from sqlalchemy import text  # noqa: E402

from backend.app.database.session import get_engine  # noqa: E402
from ml.demand_forecasting import pipeline  # noqa: E402
from ml.demand_forecasting.data import load_config  # noqa: E402
from ml.demand_forecasting.report import write  # noqa: E402


def main() -> None:
    t0 = time.time()
    cfg = load_config()
    engine = get_engine()
    r = pipeline.run(engine, cfg)
    with engine.connect() as conn:
        codes = dict(conn.execute(text("SELECT warehouse_id, code FROM core.warehouses")).all())
    path = write(ROOT / "reports" / "phase7", cfg, r, r["PW"], codes)
    c = r["bt"]["chosen"]
    chosen = ", ".join(f"{s} {v['model']} WAPE {v['wape']:.3f} (naive {v['naive_wape']:.3f})"
                       for s, v in c.items() if v["wape"] is not None)
    print(f"chosen: {chosen}; stockout Brier {r['calibration']['brier']:.4f} "
          f"(base rate {r['calibration']['brier_base_rate']:.4f}); stored {r['stored']}; "
          f"done in {time.time() - t0:.0f}s -> {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
