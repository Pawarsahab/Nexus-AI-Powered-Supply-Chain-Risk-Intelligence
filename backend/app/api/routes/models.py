"""Model monitoring (FR-B-9, FR-B-10, NFR-ML-3): registered models with their stored evaluation
metrics, and the drift reports of batch scoring runs. Figures are read from what training stored,
never typed in."""

import json

from fastapi import APIRouter, Depends

from backend.app.api.deps import ALL, Principal, authorize, read_db
from backend.app.api.query import envelope, fetch
from backend.app.core.config import ROOT
from backend.app.core.errors import not_found

router = APIRouter(prefix="/models", tags=["models"])
_BATCHES = ROOT / "reports" / "ml" / "batches"


@router.get("", summary="Registered models, their stage and headline metrics")
def models(p: Principal = Depends(authorize(*ALL))) -> dict:
    rows = fetch(read_db(), """SELECT model_id, name, version, stage, mlflow_run_id, data_snapshot, trained_at,
                                      metrics->'test' AS test_metrics, metrics->'chosen' AS chosen,
                                      metrics->>'target' AS target, metrics->>'label_note' AS label_note
                               FROM ml.model_registry ORDER BY name, model_id""", {})
    return envelope(rows, origin="derived (stored at training time in ml.model_registry and MLflow)")


@router.get("/monitoring/batches", summary="Score distribution and feature drift (PSI) of each batch scoring run")
def batches(p: Principal = Depends(authorize(*ALL))) -> dict:
    out = []
    for f in sorted(_BATCHES.glob("*.json")) if _BATCHES.exists() else []:
        try:
            out.append({"file": f.name, **json.loads(f.read_text(encoding="utf-8"))})
        except (OSError, ValueError):
            out.append({"file": f.name, "error": "unreadable"})
    return envelope(out, origin="derived (written by scripts/score_shipments.py and train_delay_model.py)",
                    notes=[] if out else ["No batch reports yet; run scripts/score_shipments.py."])


@router.get("/{model_id}", summary="One model with every stored metric")
def model(model_id: int, p: Principal = Depends(authorize(*ALL))) -> dict:
    rows = fetch(read_db(), "SELECT * FROM ml.model_registry WHERE model_id = :m", {"m": model_id})
    if not rows:
        raise not_found(f"model {model_id}")
    r = rows[0]
    r["metrics"] = {k: v for k, v in (r["metrics"] or {}).items() if k != "artifact_path"}
    n = fetch(read_db(), """SELECT batch_id, count(*) AS predictions, min(predicted_at) AS scored_at,
                                   avg(probability)::float AS mean_probability
                            FROM ml.risk_predictions WHERE model_id = :m GROUP BY batch_id ORDER BY 3""", {"m": model_id})
    return envelope({**r, "prediction_batches": n}, origin="derived")
