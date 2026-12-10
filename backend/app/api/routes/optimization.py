"""Optimisation centre (Module F): solver runs, recommendations and their approval (FR-F-5)."""

from typing import Literal

from fastapi import APIRouter, Depends, Query

from backend.app.api.deps import ALL, Principal, authorize, read_db, write_db
from backend.app.api.query import Page, Where, envelope, fetch, order_by, page_params, paged
from backend.app.core.cache import cache
from backend.app.core.errors import classify, not_found
from backend.app.optimization import store
from backend.app.schemas.api import RecDecisionIn
from backend.app.services import runtime

router = APIRouter(prefix="/optimization", tags=["optimization"])
_ORIGIN = "derived (Phase 9 OR-Tools models on the synthetic supply network and real demand)"


@router.get("/runs", summary="Optimisation runs with status, objective and verification")
def runs(page: Page = Depends(page_params), model: str | None = Query(None, max_length=40),
         purpose: str | None = Query(None, max_length=40), p: Principal = Depends(authorize(*ALL))):
    w = Where()
    for k, v in (("model", model), ("purpose", purpose)):
        if v:
            w.add(f"{k} = :{k}", **{k: v}); w.applied[k] = v
    if page.q:
        w.add("scenario ILIKE :q", q=f"%{page.q}%")
    sql = """SELECT run_id, model, scenario, purpose, as_of_date, window_start, window_end, solver, status,
                    objective::float AS objective, mip_gap::float AS mip_gap, solve_seconds::float AS solve_seconds, verified,
                    (baseline->>'total_cost')::float AS baseline_cost, (optimized->>'total_cost')::float AS optimized_cost,
                    method_version, created_at FROM analytics.optimization_runs"""
    order, label = order_by(page.sort, {k: k for k in ("created_at", "run_id", "objective", "solve_seconds")},
                            "created_at DESC, run_id DESC")
    return paged(read_db(), sql, w, page, order, sort_label=label, origin=_ORIGIN, filename="optimization_runs")


@router.get("/runs/{run_id}", summary="One run with baseline, optimised result, violations and diagnosis")
def run(run_id: int, p: Principal = Depends(authorize(*ALL))) -> dict:
    rows = fetch(read_db(), "SELECT * FROM analytics.optimization_runs WHERE run_id = :r", {"r": run_id})
    if not rows:
        raise not_found(f"run {run_id}")
    return envelope(rows[0], origin=_ORIGIN)


@router.get("/recommendations", summary="Recommendations (purchase orders, transfers, routes) and their status")
def recommendations(page: Page = Depends(page_params),
                    status: Literal["proposed", "approved", "rejected", "superseded"] | None = None,
                    rec_type: Literal["purchase_order", "transfer", "route"] | None = None,
                    run_id: int | None = Query(None, ge=1), p: Principal = Depends(authorize(*ALL))):
    w = Where()
    for k, v in (("status", status), ("rec_type", rec_type), ("run_id", run_id)):
        if v is not None:
            w.add(f"{k} = :{k}", **{k: v}); w.applied[k] = v
    sql = """SELECT r.rec_id, r.run_id, r.rec_type, r.product_id, pr.name AS product_name, r.supplier_id, s.code AS supplier_code,
                    r.from_warehouse_id, r.to_warehouse_id, r.route_id, r.units, r.est_cost::float AS est_cost, r.detail,
                    r.status, r.decided_by, r.decided_at, r.decision_note, r.created_at
             FROM analytics.optimization_recommendations r LEFT JOIN core.products pr USING (product_id)
             LEFT JOIN core.suppliers s USING (supplier_id)"""
    order, label = order_by(page.sort, {k: k for k in ("rec_id", "est_cost", "units", "created_at")}, "rec_id")
    return paged(read_db(), sql, w, page, order, sort_label=label, origin=_ORIGIN, filename="recommendations")


@router.post("/recommendations/decision", summary="Approve or reject recommendations (roles per type, audited)")
def decide(body: RecDecisionIn, p: Principal = Depends(authorize("procurement_manager", "inventory_planner",
                                                                  "logistics_manager", "admin"))) -> dict:
    roles = runtime.config("optimization.yaml")["approval_roles"]
    try:
        n = store.decide(write_db(), body.rec_ids, p.user_id, body.decision, roles, body.note)
    except Exception as e:  # ApprovalError, ValueError
        raise classify(e) from None
    cache.clear()
    return {"decided": n, "decision": body.decision}
