"""Model registry (FR-B-9): MLflow run + registered model version, and a row in ml.model_registry.

Only one version per model name is `production` at a time (enforced by the database index
ux_model_one_production and by promote(), which archives the previous one in the same transaction).
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import joblib
from sqlalchemy import Engine, text

from backend.app.services.audit import audit
from ml.shipment_delay.model import DelayModelBundle

os.environ.setdefault("MLFLOW_DISABLE_AGENT_HINT", "1")
import mlflow
from mlflow.tracking import MlflowClient

ROOT = Path(__file__).resolve().parents[2]
ARTIFACT_DIR = ROOT / "artifacts" / "models"


def tracking_uri() -> str:
    uri = os.environ.get("MLFLOW_TRACKING_URI")
    if uri:
        return uri
    (ROOT / "mlruns").mkdir(exist_ok=True)
    return "sqlite:///" + (ROOT / "mlruns" / "mlflow.db").as_posix()


def _setup(experiment: str) -> None:
    mlflow.set_tracking_uri(tracking_uri())
    if mlflow.get_experiment_by_name(experiment) is None:
        mlflow.create_experiment(experiment, artifact_location=(ROOT / "mlruns" / "artifacts" / experiment).as_uri())
    mlflow.set_experiment(experiment)


def next_version(engine: Engine, name: str) -> str:
    with engine.connect() as conn:
        n = conn.execute(text("SELECT count(*) FROM ml.model_registry WHERE name = :n"), {"n": name}).scalar_one()
    return f"v{n + 1}"


def data_snapshot(engine: Engine) -> str:
    with engine.connect() as conn:
        r = conn.execute(text("""SELECT max(load_id) FROM etl.load_runs WHERE status = 'succeeded'""")).scalar_one()
    return f"etl_load_id={r}"


def _flat(prefix: str, d: dict) -> dict:
    out = {}
    for k, v in d.items():
        key = f"{prefix}{k}".replace(" ", "_").replace(":", "").replace("+", "plus")
        if isinstance(v, (int, float)) and v is not None:
            out[key] = float(v)
    return out


def register(engine: Engine, bundle: DelayModelBundle, cfg: dict) -> dict:
    """Save the bundle, log an MLflow run, register an MLflow model version and insert the registry row."""
    bundle.version = next_version(engine, bundle.name)
    out_dir = ARTIFACT_DIR / bundle.name / bundle.version
    out_dir.mkdir(parents=True, exist_ok=True)
    model_path = out_dir / "model.joblib"
    explainer, bundle._explainer = bundle._explainer, None          # explainers are rebuilt on load
    joblib.dump(bundle, model_path)
    bundle._explainer = explainer
    (out_dir / "metrics.json").write_text(json.dumps(bundle.metrics, indent=1, default=str), encoding="utf-8")

    _setup(bundle.name)
    chosen = bundle.metrics["chosen"]
    with mlflow.start_run(run_name=f"{bundle.name}-{bundle.version}") as run:
        mlflow.set_tags({"target": bundle.target, "label_note": bundle.metrics["label_note"],
                         "data_origin": "real" if bundle.target == "real" else "synthetic-augmented"})
        mlflow.log_params({"algorithm": bundle.algorithm, "class_weight": chosen["class_weight"],
                           "calibration": chosen["calibration"], "threshold": round(chosen["threshold"], 6),
                           "train_end": cfg["split"]["train_end"], "valid_end": cfg["split"]["valid_end"],
                           "seed": cfg["seed"], "n_features": len(bundle.features)})
        test = bundle.metrics["test"]
        mlflow.log_metrics(_flat("test_", test[bundle.algorithm]))
        strongest = test["baseline: shipping mode + Same Day cut-off"]
        mlflow.log_metrics(_flat("baseline_mode_cutoff_", strongest))
        mlflow.log_artifact(str(model_path))
        mlflow.log_artifact(str(out_dir / "metrics.json"))
        run_id = run.info.run_id
        artifact_uri = mlflow.get_artifact_uri("model.joblib")

    client = MlflowClient(tracking_uri=tracking_uri())
    try:
        client.get_registered_model(bundle.name)
    except Exception:
        client.create_registered_model(bundle.name, description=bundle.metrics["label_note"])
    mv = client.create_model_version(bundle.name, source=artifact_uri, run_id=run_id)

    summary = {"algorithm": bundle.algorithm, "target": bundle.target, "label_note": bundle.metrics["label_note"],
               "threshold": chosen["threshold"], "calibration": chosen["calibration"],
               "test": test[bundle.algorithm], "baseline_mode_cutoff": strongest,
               "lift_vs_strongest_baseline": bundle.metrics["lift_vs_strongest_baseline"],
               "artifact_path": str(model_path.relative_to(ROOT).as_posix()),
               "mlflow_model_version": mv.version}
    with engine.begin() as conn:
        model_id = conn.execute(text("""
            INSERT INTO ml.model_registry (name, version, stage, mlflow_run_id, metrics, data_snapshot)
            VALUES (:n, :v, 'candidate', :r, CAST(:m AS jsonb), :d) RETURNING model_id"""),
            {"n": bundle.name, "v": bundle.version, "r": run_id, "m": json.dumps(summary, default=str),
             "d": data_snapshot(engine)}).scalar_one()
    return {"model_id": model_id, "version": bundle.version, "run_id": run_id,
            "mlflow_version": mv.version, "artifact": model_path.relative_to(ROOT).as_posix()}


def production(engine: Engine, name: str) -> dict | None:
    with engine.connect() as conn:
        r = conn.execute(text("""SELECT model_id, version, metrics FROM ml.model_registry
                                 WHERE name = :n AND stage = 'production'"""), {"n": name}).mappings().first()
    return dict(r) if r else None


def should_promote(engine: Engine, bundle: DelayModelBundle, gate: dict) -> tuple[bool, str]:
    """Promote when the model is no worse than the strongest rule baseline on test ROC-AUC and Brier
    (within the configured tolerance) and no worse than the current production version on ROC-AUC."""
    t = bundle.metrics["test"]
    m, b = t[bundle.algorithm], t["baseline: shipping mode + Same Day cut-off"]
    if m["roc_auc"] < b["roc_auc"] - gate["max_roc_auc_drop"] or m["brier"] > b["brier"] + gate["max_brier_increase"]:
        return False, "worse than the shipping mode + Same Day cut-off rule on ROC-AUC or Brier"
    cur = production(engine, bundle.name)
    if cur and m["roc_auc"] < cur["metrics"]["test"]["roc_auc"] - gate["max_roc_auc_drop"]:
        return False, f"current production {cur['version']} has higher test ROC-AUC"
    better = m["roc_auc"] > b["roc_auc"] and m["brier"] < b["brier"]
    return True, ("beats the strongest rule baseline on ROC-AUC and Brier" if better else
                  "matches the strongest rule baseline within tolerance (no real lift) and adds "
                  "per-shipment probabilities and drivers")


def promote(engine: Engine, name: str, version: str) -> None:
    with engine.begin() as conn:
        conn.execute(text("""UPDATE ml.model_registry SET stage = 'archived'
                             WHERE name = :n AND stage = 'production' AND version <> :v"""), {"n": name, "v": version})
        n = conn.execute(text("""UPDATE ml.model_registry SET stage = 'production'
                                 WHERE name = :n AND version = :v"""), {"n": name, "v": version}).rowcount
        if n != 1:      # inside the transaction, so the current production model is not archived
            raise ValueError(f"{name} {version} not found in ml.model_registry")
        audit(conn, None, "model_promoted", "model", f"{name} {version}")
    with engine.connect() as conn:
        mv = conn.execute(text("SELECT metrics->>'mlflow_model_version' FROM ml.model_registry WHERE name=:n AND version=:v"),
                          {"n": name, "v": version}).scalar_one()
    if mv:
        mlflow.set_tracking_uri(tracking_uri())
        MlflowClient(tracking_uri=tracking_uri()).set_registered_model_alias(name, "production", mv)


def load(engine: Engine, name: str, version: str | None = None) -> tuple[int, DelayModelBundle]:
    """Load the production bundle (or a given version)."""
    sql = ("SELECT model_id, metrics->>'artifact_path' AS path FROM ml.model_registry WHERE name = :n AND "
           + ("version = :v" if version else "stage = 'production'"))
    with engine.connect() as conn:
        r = conn.execute(text(sql), {"n": name, "v": version}).mappings().first()
    if r is None:
        raise LookupError(f"no {'version ' + version if version else 'production'} model for {name}")
    return r["model_id"], joblib.load(ROOT / r["path"])
