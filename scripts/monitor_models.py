"""Check every monitored model for data drift and lost performance, and say whether to keep, investigate,
retrain or stop using it. Policy: configs/monitoring.yaml. Results: ml.monitoring_results, ml.monitoring_decisions and
reports/phase15/monitoring.json. Safe to run again: rows for the same period are replaced.

    python scripts/monitor_models.py
    python scripts/monitor_models.py --no-challenger     # skip the monthly retraining comparison (faster)
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pandas as pd
from sqlalchemy import Engine, text

from backend.app.analytics.supplier_risk import load_config as load_supplier_config
from backend.app.analytics.supplier_risk import load_inputs
from backend.app.database.session import get_engine
from ml.demand_forecasting.data import load_config as load_forecast_config
from ml.demand_forecasting.data import weekly_demand
from ml.monitoring import delay, forecast, policy, store, suppliers
from ml.shipment_delay.features import build_dataset
from ml.shipment_delay.features import load_config as load_delay_config
from ml.shipment_delay.registry import load, production

OUT = ROOT / "reports" / "phase15"


def statuses(rows: list[dict]) -> list[str]:
    return [r["status"] for r in rows]


def check_delay(engine: Engine, pol: dict, with_challenger: bool) -> list[dict]:
    cfg, tc = pol["shipment_delay"], load_delay_config()
    df = build_dataset(engine, tc)
    out = []
    for name in cfg["models"]:
        _, bundle = load(engine, name)
        r = delay.run(df, bundle, tc, cfg, with_challenger)
        decision, why = policy.decide(statuses(r["performance"]), statuses(r["data_drift"]), pol["decision"])
        ev = {"reference_validation_period": r["reference"], "importance_share": r["importance_share"]}
        gains = [x["metrics"]["challenger_gain"] for x in r["performance"] if "challenger_gain" in x["metrics"]]
        if gains:
            mean = sum(gains) / len(gains)
            ev |= {"challenger_mean_gain_roc_auc": round(mean, 5), "challenger_needed_gain": cfg["challenger_min_gain"],
                   "retraining_would_help": mean >= cfg["challenger_min_gain"]}
            why.append(f"a model retrained every month changes ROC-AUC by {mean:+.4f} on average "
                       f"({'worth' if ev['retraining_would_help'] else 'not worth'} it at a limit of {cfg['challenger_min_gain']})")
        out.append({"model": name, "version": bundle.version, "decision": decision, "reasons": why, "evidence": ev,
                    "checks": {"data_drift": r["data_drift"], "performance": r["performance"]}})
    return out


def check_forecast(engine: Engine, pol: dict) -> dict:
    prod = production(engine, "demand_forecast")
    if prod is None:
        raise SystemExit("no production demand_forecast model; run scripts/forecast_demand.py first")
    rows = forecast.run(weekly_demand(engine), prod["metrics"]["chosen"], load_forecast_config(), pol["demand_forecast"])
    decision, why = policy.decide(statuses(rows), [], pol["decision"],
                                  forecast.nothing_helps(rows, pol["demand_forecast"]))
    return {"model": "demand_forecast", "version": prod["version"], "decision": decision, "reasons": why,
            "evidence": {"chosen": {k: v["model"] for k, v in prod["metrics"]["chosen"].items()}},
            "checks": {"forecast_accuracy": rows}}


def check_suppliers(engine: Engine, pol: dict) -> dict:
    cfg = load_supplier_config()
    with engine.connect() as c:
        scores = pd.read_sql(text("""SELECT supplier_id, as_of_date, risk_score::float AS risk_score,
                                            reliability_score::float AS reliability_score
                                     FROM analytics.supplier_risk_scores WHERE method_version = :v"""), c,
                             params={"v": cfg["method_version"]})
    rows = suppliers.run(scores, load_inputs(engine)["po"], pol["supplier_risk"], cfg["backtest"]["horizon_months"],
                         cfg["backtest"]["min_future_pos"])
    decision, why = policy.decide_heuristic(statuses(rows))
    return {"model": "supplier_risk_score", "version": cfg["method_version"], "decision": decision, "reasons": why,
            "evidence": {"data_origin": "synthetic purchase orders"}, "checks": {"score_validity": rows}}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-challenger", action="store_true")
    a = ap.parse_args()
    t0 = time.time()
    pol, engine = policy.load_policy(), get_engine()
    results = [*check_delay(engine, pol, not a.no_challenger), check_forecast(engine, pol), check_suppliers(engine, pol)]
    for r in results:
        store.save(engine, r["model"], r["version"], r["checks"], r["decision"], r["reasons"], r["evidence"],
                   pol["policy_version"])
        print(f"{r['model']} {r['version']}: {r['decision'].upper()}. " + "; ".join(r["reasons"]))
        for check, rows in r["checks"].items():
            print("  " + check + ": " + ", ".join(f"{x['period_start']} {x['status']}" for x in rows))
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "monitoring.json").write_text(json.dumps(
        {"generated_at": datetime.now(UTC).isoformat(timespec="seconds"), "policy_version": pol["policy_version"],
         "seconds": round(time.time() - t0, 1), "models": results}, indent=1, default=str), encoding="utf-8")
    print(f"wrote {(OUT / 'monitoring.json').relative_to(ROOT)} in {time.time() - t0:.0f} s")


if __name__ == "__main__":
    main()
