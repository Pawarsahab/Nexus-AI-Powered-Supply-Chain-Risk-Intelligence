"""Scenario simulator (Module I): templates, run a what-if, stored results and submission for review."""

from fastapi import APIRouter, Depends

from backend.app.api.deps import ALL, BUSINESS, Principal, authorize, heavy_db, rate_limit, read_db, write_db
from backend.app.api.query import Page, Where, envelope, fetch, order_by, page_params, paged
from backend.app.core.errors import classify, not_found
from backend.app.schemas.api import NoteIn, ScenarioIn
from backend.app.simulation import model as M
from backend.app.simulation import run as S
from backend.app.simulation.spec import ScenarioSpec

router = APIRouter(prefix="/scenarios", tags=["scenarios"])
_CFG = M.load_config()


@router.get("/templates", summary="Ready-made scenarios, the shock types and their limits")
def templates(p: Principal = Depends(authorize(*ALL))) -> dict:
    return envelope({"templates": _CFG["templates"], "limits": _CFG["limits"], "submit_roles": _CFG["submit_roles"],
                     "spec_schema": ScenarioSpec.model_json_schema(), "method_version": _CFG["method_version"]},
                    origin="config")


@router.post("/simulate", dependencies=[Depends(rate_limit("heavy"))],
             summary="Run a what-if: baseline vs plan unchanged vs re-optimised (stored; identical runs are reused)")
def simulate(body: ScenarioIn, p: Principal = Depends(authorize(*BUSINESS))) -> dict:
    try:
        r = S.simulate(heavy_db(), body.spec, user_id=p.user_id, reuse=body.reuse)
    except S.ScenarioError as e:
        raise classify(ValueError(str(e))) from None
    return envelope(r, origin=r.get("data_origin", "derived"))


@router.get("", summary="Stored what-if scenarios")
def list_scenarios(page: Page = Depends(page_params), p: Principal = Depends(authorize(*ALL))):
    w = Where()
    w.add("scenario_type = 'what_if'")
    if page.q:
        w.add("name ILIKE :q", q=f"%{page.q}%")
    sql = """SELECT scenario_id, name, status, method_version, runtime_s::float AS runtime_s, created_by, created_at,
                    parameters FROM app.scenario_simulations"""
    order, label = order_by(page.sort, {k: k for k in ("created_at", "scenario_id", "name")}, "created_at DESC, scenario_id DESC")
    return paged(read_db(), sql, w, page, order, sort_label=label, origin="derived", filename="scenarios")


@router.get("/{scenario_id}", summary="One stored scenario with its impact table and all three views")
def get_scenario(scenario_id: int, p: Principal = Depends(authorize(*ALL))) -> dict:
    rows = fetch(read_db(), """SELECT scenario_id, name, status, results, created_by, created_at FROM app.scenario_simulations
                               WHERE scenario_id = :s AND scenario_type = 'what_if'""", {"s": scenario_id})
    if not rows:
        raise not_found(f"scenario {scenario_id}")
    r = rows[0]
    return envelope({**{k: v for k, v in r.items() if k != "results"}, **(r["results"] or {})},
                    origin=(r["results"] or {}).get("data_origin", "derived"))


@router.post("/{scenario_id}/submit", summary="File the re-optimised plan for human review")
def submit(scenario_id: int, body: NoteIn, p: Principal = Depends(authorize(*_CFG["submit_roles"]))) -> dict:
    try:
        rid = S.submit_plan(write_db(), scenario_id, p.user_id, body.note)
    except S.ScenarioError as e:
        msg = str(e)
        raise classify(PermissionError(msg)) from None
    return {"request_id": rid}
