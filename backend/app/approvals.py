"""Deciding requests in the human approval queue (app.approval_requests). Requests come from the
agents (Phase 11), alert escalations and scenario plans (Phase 12). Only the roles configured for the
request's type may decide; nobody decides their own request; each decision is audited. Deciding a
request records a person's judgement: it does not change any operational table by itself."""

from __future__ import annotations

import json
from pathlib import Path

import yaml
from sqlalchemy import Engine, text

ROOT = Path(__file__).resolve().parents[2]


class ApprovalError(PermissionError):
    pass


def load_config(path: Path | None = None) -> dict:
    return yaml.safe_load((path or ROOT / "configs" / "approvals.yaml").read_text(encoding="utf-8"))


def decide(engine: Engine, request_id: int, user_id: int, decision: str, note: str | None = None,
           cfg: dict | None = None) -> dict:
    cfg = cfg or load_config()
    if decision not in ("approved", "rejected", "withdrawn"):
        raise ApprovalError("decision must be approved, rejected or withdrawn")
    with engine.begin() as c:
        u = c.execute(text("SELECT user_id, role, is_active FROM app.users WHERE user_id = :u"), {"u": user_id}).mappings().first()
        if u is None or not u["is_active"]:
            raise ApprovalError(f"user {user_id} does not exist or is inactive")
        r = c.execute(text("""SELECT request_id, action_type, status, requested_by FROM app.approval_requests
                              WHERE request_id = :r FOR UPDATE"""), {"r": request_id}).mappings().first()
        if r is None:
            raise ApprovalError(f"request {request_id} does not exist")
        if r["status"] != "pending":
            raise ApprovalError(f"request {request_id} is {r['status']}, not pending")
        if decision == "withdrawn":
            if r["requested_by"] != user_id and u["role"] != "admin":
                raise ApprovalError("only the requester or an admin may withdraw a request")
        else:
            if u["role"] not in cfg["decide_roles"].get(r["action_type"], []):
                raise ApprovalError(f"role {u['role']} may not decide {r['action_type']} requests")
            if r["requested_by"] is not None and r["requested_by"] == user_id:
                raise ApprovalError("a request cannot be decided by the person who made it")
        c.execute(text("""UPDATE app.approval_requests SET status = :d, decided_by = :u, decided_at = now(), decision_note = :n
                          WHERE request_id = :r"""), {"d": decision, "u": user_id, "n": note, "r": request_id})
        c.execute(text("""INSERT INTO app.audit_logs (user_id, action, entity_type, entity_id, details)
                          VALUES (:u, :a, 'approval_request', :e, CAST(:d AS jsonb))"""),
                  {"u": user_id, "a": f"request_{decision}", "e": str(request_id),
                   "d": json.dumps({"action_type": r["action_type"], "role": u["role"], "note": note})})
    return {"request_id": request_id, "status": decision}


def pending(engine: Engine, action_type: str | None = None, limit: int = 50) -> list[dict]:
    sql = """SELECT request_id, created_at, requested_by_role, requested_by, action_type, entity_type, entity_id, summary
             FROM app.approval_requests WHERE status = 'pending' {} ORDER BY created_at, request_id LIMIT :n"""
    with engine.connect() as c:
        return [dict(x) for x in c.execute(text(sql.format("AND action_type = :t" if action_type else "")),
                                           {"t": action_type, "n": limit}).mappings().all()]
