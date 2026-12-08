"""Scoring (FR-B-7, FR-B-8) and batch monitoring (FR-B-10).

DataCo has no open shipments, so the batch job replays a window of past orders as if they were open:
it scores them with the production model, stores the results in ml.risk_predictions with the model
id and a batch id, and logs the score distribution and feature drift against the training data.
The single-shipment API arrives in Phase 13 and calls score_shipments() with one id.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from sqlalchemy import Engine, text

from ml.shipment_delay.features import build_dataset, load_config
from ml.shipment_delay.model import DelayModelBundle
from ml.shipment_delay.registry import ROOT, load

REPORT_DIR = ROOT / "reports" / "ml" / "batches"


def psi(expected: np.ndarray, actual: np.ndarray) -> float:
    """Population stability index between two share vectors (same bins)."""
    e = np.clip(np.asarray(expected, float), 1e-4, None)
    a = np.clip(np.asarray(actual, float), 1e-4, None)
    e, a = e / e.sum(), a / a.sum()
    return float(np.sum((a - e) * np.log(a / e)))


def drift_report(bundle: DelayModelBundle, X: pd.DataFrame, p: np.ndarray) -> dict:
    out = {"numeric_psi": {}, "categorical_psi": {}}
    for c, ref in bundle.reference["numeric"].items():
        inner = np.asarray(ref["edges"], float)
        x = X[c].astype(float).dropna().to_numpy()
        act = np.bincount(np.searchsorted(inner, x, side="right"), minlength=len(inner) + 1)
        out["numeric_psi"][c] = round(psi(ref["shares"], act / max(act.sum(), 1)), 4)
    for c, ref in bundle.reference["categorical"].items():
        cur = X[c].astype(str).value_counts(normalize=True)
        keys = sorted(set(ref) | set(cur.index))
        out["categorical_psi"][c] = round(psi([ref.get(k, 0) for k in keys], [cur.get(k, 0) for k in keys]), 4)
    allpsi = {**out["numeric_psi"], **out["categorical_psi"]}
    out["max_psi_feature"] = max(allpsi, key=allpsi.get) if allpsi else None
    out["features_psi_over_0_2"] = sorted(k for k, v in allpsi.items() if v > 0.2)
    out["score_distribution"] = {"mean": round(float(p.mean()), 4),
                                 "quantiles": np.round(np.quantile(p, np.linspace(0, 1, 11)), 4).tolist()}
    return out


def score_shipments(engine: Engine, bundle: DelayModelBundle, shipment_ids: list[int] | None = None,
                    date_from: str | None = None, date_to: str | None = None,
                    data: pd.DataFrame | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Score shipments by id or by order-date window. Returns (scores, the feature rows used)."""
    df = data if data is not None else build_dataset(engine, load_config())
    sel = df
    if shipment_ids is not None:
        sel = sel[sel["shipment_id"].isin(shipment_ids)]
    if date_from:
        sel = sel[sel["order_ts"] >= pd.Timestamp(date_from)]
    if date_to:
        sel = sel[sel["order_ts"] < pd.Timestamp(date_to)]
    sel = sel[~sel["is_cancelled"]]
    return bundle.score(sel), sel


def run_batch(engine: Engine, name: str, date_from: str, date_to: str, batch_id: str | None = None,
              data: pd.DataFrame | None = None) -> dict:
    model_id, bundle = load(engine, name)
    batch_id = batch_id or f"{name}-{datetime.now(timezone.utc):%Y%m%dT%H%M%S}"
    scores, X = score_shipments(engine, bundle, date_from=date_from, date_to=date_to, data=data)
    rows = [{"s": int(r.shipment_id), "m": model_id, "p": float(r.probability), "c": int(r.predicted_class),
             "b": r.risk_band, "t": json.dumps(r.top_features + [{"intervention": r.intervention}]), "batch": batch_id}
            for r in scores.itertuples()]
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM ml.risk_predictions WHERE model_id = :m AND batch_id = :b"),
                     {"m": model_id, "b": batch_id})
        if rows:
            conn.execute(text("""INSERT INTO ml.risk_predictions
                                 (shipment_id, model_id, probability, predicted_class, risk_band, top_features, batch_id)
                                 VALUES (:s, :m, :p, :c, :b, CAST(:t AS jsonb), :batch)"""), rows)
    drift = drift_report(bundle, X, scores["probability"].to_numpy()) if len(scores) else {}
    summary = {"batch_id": batch_id, "model": name, "model_id": model_id, "version": bundle.version,
               "target": bundle.target, "window": [date_from, date_to], "scored": len(scores),
               "bands": scores["risk_band"].value_counts().to_dict() if len(scores) else {},
               "predicted_late": int(scores["predicted_class"].sum()) if len(scores) else 0, "drift": drift}
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    path = REPORT_DIR / f"{batch_id}.json"
    path.write_text(json.dumps(summary, indent=1, default=str), encoding="utf-8")
    _log_batch_to_mlflow(name, summary, path)
    return summary


def _log_batch_to_mlflow(name: str, summary: dict, path: Path) -> None:
    import mlflow
    from ml.shipment_delay.registry import _setup
    _setup(f"{name}-batches")
    with mlflow.start_run(run_name=summary["batch_id"]):
        mlflow.set_tags({"model_version": summary["version"], "target": summary["target"]})
        d = summary.get("drift", {})
        metrics = {"scored": summary["scored"], "predicted_late": summary["predicted_late"]}
        if d:
            metrics["score_mean"] = d["score_distribution"]["mean"]
            metrics.update({f"psi_{k}": v for k, v in {**d["numeric_psi"], **d["categorical_psi"]}.items()})
        mlflow.log_metrics(metrics)
        mlflow.log_artifact(str(path))
