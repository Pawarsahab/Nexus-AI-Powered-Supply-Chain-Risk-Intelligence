"""Risk alerts (Module H): list, detail, acknowledge, resolve, escalate, thresholds and on-demand runs."""

from typing import Literal

from fastapi import APIRouter, Depends, Query

from backend.app.alerts import engine as AE
from backend.app.alerts import lifecycle as L
from backend.app.api.deps import ADMIN, ALL, Principal, authorize, heavy_db, rate_limit, read_db, write_db
from backend.app.api.query import Page, Where, envelope, fetch, order_by, page_params, paged
from backend.app.core.cache import cache
from backend.app.core.errors import classify, not_found
from backend.app.schemas.api import AlertRunIn, NoteIn, ResolveIn, ThresholdIn

router = APIRouter(prefix="/alerts", tags=["alerts"])
_CFG = AE.load_config()
_ACTORS = tuple(sorted({r for rs in _CFG["roles"].values() for r in rs} | set(_CFG["admin_roles"])))
_TYPES = Literal["shipment_delay", "supplier_deterioration", "demand_spike", "stockout_risk", "warehouse_capacity",
                 "route_disruption", "supplier_concentration"]
_SQL = """SELECT a.alert_id, a.alert_type, a.severity, a.priority::float AS priority, a.status, a.title, a.entity_type,
                 a.entity_id, a.recommended_action, a.evidence, a.as_of_date, a.occurrences, a.missed_runs, a.created_at,
                 a.updated_at, a.last_seen_at, a.acknowledged_by, a.acknowledged_at, a.resolved_by, a.resolved_at,
                 a.resolution_note, a.rule_version
          FROM app.alerts a"""
_ORIGIN = "mixed: real orders and demand, synthetic supply side; each alert's evidence names its own source; rules read only data up to the as-of date"


def _act(fn, *a):
    try:
        return fn(*a)
    except L.AlertError as e:
        raise classify(e) from None


@router.get("", summary="Alerts by priority, with filters, search, pagination and CSV export")
def list_alerts(page: Page = Depends(page_params),
                status: Literal["unresolved", "open", "acknowledged", "resolved", "all"] = "unresolved",
                alert_type: _TYPES | None = None, severity: Literal["low", "medium", "high", "critical"] | None = None,
                entity_id: str | None = Query(None, max_length=80), p: Principal = Depends(authorize(*ALL))):
    w = Where()
    if status == "unresolved":
        w.add("status <> 'resolved'")
    elif status != "all":
        w.add("status = :st", st=status)
    w.applied["status"] = status
    for k, v in (("alert_type", alert_type), ("severity", severity), ("entity_id", entity_id)):
        if v:
            w.add(f"{k} = :{k}", **{k: v}); w.applied[k] = v
    if page.q:
        w.add("(title ILIKE :q OR entity_id ILIKE :q)", q=f"%{page.q}%")
    order, label = order_by(page.sort, {k: k for k in ("priority", "created_at", "updated_at", "severity", "alert_id")},
                            "priority DESC NULLS LAST, alert_id")
    return paged(read_db(), _SQL, w, page, order, sort_label=label, origin=_ORIGIN, filename="alerts")


@router.get("/summary", summary="Unresolved alerts counted by type and severity")
def summary(p: Principal = Depends(authorize(*ALL))) -> dict:
    rows = fetch(read_db(), """SELECT alert_type, severity, status, count(*) AS n FROM app.alerts
                               WHERE status <> 'resolved' GROUP BY 1, 2, 3 ORDER BY 1, 2, 3""", {})
    return envelope(rows, origin=_ORIGIN)


@router.get("/settings", summary="Thresholds in force (configs/alerts.yaml plus admin overrides)")
def settings(p: Principal = Depends(authorize(*ALL))) -> dict:
    overrides = fetch(read_db(), "SELECT rule, key, value::float AS value, updated_by, updated_at FROM app.alert_settings", {})
    return envelope({"thresholds": AE.thresholds(read_db(), _CFG), "defaults": _CFG["rules"], "overrides": overrides,
                     "roles": _CFG["roles"], "method_version": _CFG["method_version"]}, origin="config")


@router.put("/settings/{rule}/{key}", summary="Change one threshold (admin; audited; null resets)")
def set_threshold(rule: str, key: str, body: ThresholdIn, p: Principal = Depends(authorize(*ADMIN))) -> dict:
    return _act(L.set_threshold, write_db(), p.user_id, rule, key, body.value, _CFG)


@router.post("/run", dependencies=[Depends(rate_limit("heavy"))],
             summary="Evaluate the rules now for an as-of date (admin; idempotent per date)")
def run(body: AlertRunIn, p: Principal = Depends(authorize(*ADMIN))) -> dict:
    try:
        r = AE.run(heavy_db(), _CFG, body.as_of, body.rules)
    except (KeyError, ValueError) as e:
        raise classify(ValueError(str(e))) from None
    cache.clear()
    return envelope(r, origin=_ORIGIN)


@router.get("/{alert_id}", summary="One alert with its history")
def get_alert(alert_id: int, p: Principal = Depends(authorize(*ALL))) -> dict:
    rows = fetch(read_db(), f"{_SQL} WHERE a.alert_id = :a", {"a": alert_id})
    if not rows:
        raise not_found(f"alert {alert_id}")
    events = fetch(read_db(), """SELECT e.event, e.user_id, u.email AS user_email, e.details, e.created_at
                                 FROM app.alert_events e LEFT JOIN app.users u USING (user_id)
                                 WHERE e.alert_id = :a ORDER BY e.created_at, e.event_id""", {"a": alert_id})
    return envelope({**rows[0], "events": events, "you_may_act": L.allowed(p.role, rows[0]["alert_type"], _CFG)},
                    origin=_ORIGIN)


@router.post("/{alert_id}/acknowledge", summary="Acknowledge an open alert (audited)")
def acknowledge(alert_id: int, body: NoteIn, p: Principal = Depends(authorize(*_ACTORS))) -> dict:
    return _act(L.acknowledge, write_db(), alert_id, p.user_id, _CFG, body.note)


@router.post("/{alert_id}/resolve", summary="Resolve an alert with a note on what was done (audited)")
def resolve(alert_id: int, body: ResolveIn, p: Principal = Depends(authorize(*_ACTORS))) -> dict:
    return _act(L.resolve, write_db(), alert_id, p.user_id, _CFG, body.note)


@router.post("/{alert_id}/escalate", summary="Send an alert to the approval queue for a decision")
def escalate(alert_id: int, body: NoteIn, p: Principal = Depends(authorize(*_ACTORS))) -> dict:
    return {"request_id": _act(L.escalate, write_db(), alert_id, p.user_id, _CFG, body.note)}
