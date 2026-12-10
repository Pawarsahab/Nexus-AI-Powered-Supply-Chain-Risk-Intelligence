"""The human approval queue (app.approval_requests): requests from agents, alert escalations and
scenario plans. Deciding roles per request type are in configs/approvals.yaml; nobody decides their own
request; every decision is audited."""

from typing import Literal

from fastapi import APIRouter, Depends, Query

from backend.app import approvals as AP
from backend.app.api.deps import ALL, Principal, authorize, read_db, write_db
from backend.app.api.query import Page, Where, envelope, fetch, order_by, page_params, paged
from backend.app.core.errors import classify, not_found
from backend.app.schemas.api import DecisionIn

router = APIRouter(prefix="/approvals", tags=["approvals"])
_CFG = AP.load_config()
_SQL = """SELECT r.request_id, r.created_at, r.action_type, r.entity_type, r.entity_id, r.summary, r.evidence, r.status,
                 r.requested_by_role, r.requested_by, r.trace_id, r.decided_by, r.decided_at, r.decision_note
          FROM app.approval_requests r"""


@router.get("", summary="Approval requests (pending by default)")
def list_requests(page: Page = Depends(page_params),
                  status: Literal["pending", "approved", "rejected", "withdrawn", "all"] = "pending",
                  action_type: str | None = Query(None, max_length=60), mine: bool = False,
                  p: Principal = Depends(authorize(*ALL))):
    w = Where()
    if status != "all":
        w.add("status = :st", st=status)
    w.applied["status"] = status
    if action_type:
        w.add("action_type = :at", at=action_type); w.applied["action_type"] = action_type
    if mine:
        w.add("requested_by = :me", me=p.user_id); w.applied["mine"] = True
    order, label = order_by(page.sort, {k: k for k in ("created_at", "request_id", "action_type")}, "created_at, request_id")
    return paged(read_db(), _SQL, w, page, order, sort_label=label, origin="derived", filename="approvals",
                 notes=[f"Who may decide: {_CFG['decide_roles']}"])


@router.get("/{request_id}", summary="One request, with whether you may decide it")
def get_request(request_id: int, p: Principal = Depends(authorize(*ALL))) -> dict:
    rows = fetch(read_db(), f"{_SQL} WHERE r.request_id = :r", {"r": request_id})
    if not rows:
        raise not_found(f"request {request_id}")
    r = rows[0]
    may = (r["status"] == "pending" and p.role in _CFG["decide_roles"].get(r["action_type"], [])
           and r["requested_by"] != p.user_id)
    return envelope({**r, "you_may_decide": may}, origin="derived")


@router.post("/{request_id}/decision", summary="Approve, reject or withdraw a request (audited)")
def decide(request_id: int, body: DecisionIn, p: Principal = Depends(authorize(*ALL))) -> dict:
    try:
        return AP.decide(write_db(), request_id, p.user_id, body.decision, body.note, _CFG)
    except AP.ApprovalError as e:
        raise classify(e) from None
