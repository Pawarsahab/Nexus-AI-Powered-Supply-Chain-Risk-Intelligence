"""Monitoring (Phase 15): is the incoming data still like the training data, do the models still work, and
how are the AI analyst and the API behaving. Drift figures are read from what scripts/monitor_models.py stored."""

import json
from typing import Literal

import yaml
from fastapi import APIRouter, Depends, Query

from backend.app.api.deps import ALL, Principal, authorize, read_db
from backend.app.api.query import envelope, fetch
from backend.app.core.config import ROOT
from backend.app.core.errors import not_found
from backend.app.core.request_stats import stats
from backend.app.monitoring import ai_usage

router = APIRouter(prefix="/monitoring", tags=["monitoring"])
_TECH = ("admin", "analyst", "data_scientist")
_EVALUATION = ROOT / "reports" / "phase15" / "evaluation_summary.json"


@router.get("/models", summary="Data drift, performance and the retraining decision for each monitored model")
def model_health(model: str | None = Query(None, max_length=60), p: Principal = Depends(authorize(*ALL))) -> dict:
    latest = fetch(read_db(), """SELECT DISTINCT ON (model_name) * FROM ml.monitoring_decisions
                                 ORDER BY model_name, as_of DESC, decided_at DESC""", {})
    sql = """SELECT model_name, model_version, check_type, period_start, period_end, n, status, reasons, metrics,
                    checked_at FROM ml.monitoring_results
             WHERE CAST(:m AS text) IS NULL OR model_name = :m ORDER BY model_name, check_type, period_start"""
    checks = fetch(read_db(), sql, {"m": model})
    if model and not checks:
        raise not_found(f"monitoring results for {model}")
    policy = yaml.safe_load((ROOT / "configs" / "monitoring.yaml").read_text(encoding="utf-8"))
    return envelope({"decisions": [d for d in latest if model in (None, d["model_name"])], "checks": checks,
                     "policy": {k: v for k, v in policy.items() if k != "llm"}},
                    origin="derived (written by scripts/monitor_models.py)",
                    notes=[] if checks else ["No monitoring results yet; run scripts/monitor_models.py."])


@router.get("/ai", summary="AI analyst usage: answers, rejected drafts, tool failures, response times, tokens and cost")
def ai(source: Literal["user", "evaluation", "test", "unlabelled", "all"] = Query("user"),
       p: Principal = Depends(authorize(*_TECH))) -> dict:
    src = list(ai_usage.SOURCES) if source == "all" else [source]
    return envelope(ai_usage.summary(read_db(), src), origin="derived (agent traces and document questions)",
                    notes=["Cost is what the tokens would cost at list price; the free tier charges nothing."])


@router.get("/requests", summary="Requests, errors and response times per endpoint since this API process started")
def requests(p: Principal = Depends(authorize(*_TECH))) -> dict:
    return envelope(stats.snapshot(), origin="derived (this API process)")


@router.get("/evaluation", summary="The latest stored results of the Phase 15 tests and evaluations")
def evaluation(p: Principal = Depends(authorize(*ALL))) -> dict:
    if not _EVALUATION.exists():
        return envelope(None, origin="derived", notes=["No evaluation stored yet; run scripts/evaluation_report.py."])
    return envelope(json.loads(_EVALUATION.read_text(encoding="utf-8")), origin="derived (reports/phase15)")
