"""People acting on alerts (FR-H-5) and admin thresholds (FR-H-4). Every action checks the user's role,
writes the alert's own history (app.alert_events) and the audit log (app.audit_logs) in the same
transaction, and changes nothing if a check fails."""

from __future__ import annotations

import json

from sqlalchemy import Engine, text

from backend.app.alerts.engine import thresholds


class AlertError(PermissionError):
    pass


def _js(v) -> str:
    return json.dumps(v, default=str, sort_keys=True)


def _user(conn, user_id: int) -> dict:
    u = conn.execute(text("SELECT user_id, role, is_active FROM app.users WHERE user_id = :u"), {"u": user_id}).mappings().first()
    if u is None or not u["is_active"]:
        raise AlertError(f"user {user_id} does not exist or is inactive")
    return dict(u)


def allowed(role: str, alert_type: str, cfg: dict) -> bool:
    return role in cfg["admin_roles"] or role in cfg["roles"].get(alert_type, [])


def _act(engine: Engine, alert_id: int, user_id: int, cfg: dict, action: str, note: str | None) -> dict:
    with engine.begin() as conn:
        u = _user(conn, user_id)
        a = conn.execute(text("SELECT alert_id, alert_type, status FROM app.alerts WHERE alert_id = :a FOR UPDATE"),
                         {"a": alert_id}).mappings().first()
        if a is None:
            raise AlertError(f"alert {alert_id} does not exist")
        if not allowed(u["role"], a["alert_type"], cfg):
            raise AlertError(f"role {u['role']} may not act on {a['alert_type']} alerts")
        if action == "acknowledged":
            if a["status"] != "open":
                raise AlertError(f"alert {alert_id} is {a['status']}; only open alerts can be acknowledged")
            conn.execute(text("""UPDATE app.alerts SET status = 'acknowledged', acknowledged_by = :u, acknowledged_at = now(),
                                        updated_at = now() WHERE alert_id = :a"""), {"u": user_id, "a": alert_id})
        else:
            if a["status"] == "resolved":
                raise AlertError(f"alert {alert_id} is already resolved")
            note = (note or "").strip()
            if not note:
                raise AlertError("resolving an alert needs a note saying what was done")
            conn.execute(text("""UPDATE app.alerts SET status = 'resolved', resolved_at = now(), resolved_by = :u,
                                        resolution_note = :n, updated_at = now() WHERE alert_id = :a"""),
                         {"u": user_id, "n": note, "a": alert_id})
        details = {"role": u["role"], "from": a["status"], "note": note}
        conn.execute(text("""INSERT INTO app.alert_events (alert_id, event, user_id, details)
                             VALUES (:a, :e, :u, CAST(:d AS jsonb))"""), {"a": alert_id, "e": action, "u": user_id, "d": _js(details)})
        conn.execute(text("""INSERT INTO app.audit_logs (user_id, action, entity_type, entity_id, details)
                             VALUES (:u, :act, 'alert', :e, CAST(:d AS jsonb))"""),
                     {"u": user_id, "act": f"alert_{action}", "e": str(alert_id), "d": _js({**details, "alert_type": a["alert_type"]})})
    return {"alert_id": alert_id, "status": "acknowledged" if action == "acknowledged" else "resolved"}


def acknowledge(engine: Engine, alert_id: int, user_id: int, cfg: dict, note: str | None = None) -> dict:
    return _act(engine, alert_id, user_id, cfg, "acknowledged", note)


def resolve(engine: Engine, alert_id: int, user_id: int, cfg: dict, note: str) -> dict:
    return _act(engine, alert_id, user_id, cfg, "resolved", note)


_UNIT = ("probability", "utilisation", "increase", "q_value")      # thresholds that are shares, in (0, 1]
_ORDERED = {   # severity cut-offs that must stay in order
    "shipment_delay": ("min_shipments", "high_shipments", "critical_shipments"),
    "demand_spike": ("min_ratio", "high_ratio", "critical_ratio"),
    "stockout_risk": ("medium_probability", "high_probability", "critical_probability"),
    "warehouse_capacity": ("medium_utilisation", "high_utilisation", "critical_utilisation"),
    "route_disruption": ("min_increase", "high_increase", "critical_increase"),
    "supplier_concentration": ("min_exposure_value", "high_exposure_value", "critical_exposure_value"),
}


def set_threshold(engine: Engine, user_id: int, rule: str, key: str, value: float | None, cfg: dict) -> dict:
    """Set (or with value=None, remove) an admin override. Admin only; validated; audited."""
    if rule not in cfg["rules"] or key not in cfg["rules"][rule]:
        raise AlertError(f"unknown threshold {rule}.{key}")
    if value is not None:
        value = float(value)
        if not value > 0:
            raise AlertError("thresholds must be positive")
        if key.endswith(_UNIT):  # shares run to 1; min_risk_increase is in points of the 0-100 risk score
            top = 1 if cfg["rules"][rule][key] <= 1 else 100
            if value > top:
                raise AlertError(f"{key} must be at most {top}")
        if isinstance(cfg["rules"][rule][key], int) and not value.is_integer():
            raise AlertError(f"{key} must be a whole number")
    old = thresholds(engine, cfg)[rule]
    new = dict(old)
    new[key] = cfg["rules"][rule][key] if value is None else value
    if rule in _ORDERED:
        a, b, c = (new[k] for k in _ORDERED[rule])
        if not a <= b <= c:
            raise AlertError(f"{rule}: {' <= '.join(_ORDERED[rule])} must hold, got {a}, {b}, {c}")
    with engine.begin() as conn:
        u = _user(conn, user_id)
        if u["role"] not in cfg["admin_roles"]:
            raise AlertError(f"role {u['role']} may not change alert thresholds")
        if value is None:
            conn.execute(text("DELETE FROM app.alert_settings WHERE rule = :r AND key = :k"), {"r": rule, "k": key})
        else:
            conn.execute(text("""INSERT INTO app.alert_settings (rule, key, value, updated_by) VALUES (:r, :k, :v, :u)
                                 ON CONFLICT (rule, key) DO UPDATE SET value = EXCLUDED.value, updated_by = EXCLUDED.updated_by,
                                                                       updated_at = now()"""),
                         {"r": rule, "k": key, "v": value, "u": user_id})
        conn.execute(text("""INSERT INTO app.audit_logs (user_id, action, entity_type, entity_id, details)
                             VALUES (:u, 'alert_threshold_changed', 'alert_rule', :e, CAST(:d AS jsonb))"""),
                     {"u": user_id, "e": f"{rule}.{key}", "d": _js({"from": old[key], "to": new[key], "reset": value is None})})
    return {"rule": rule, "key": key, "from": old[key], "to": new[key]}


def list_alerts(engine: Engine, status: str | None = "unresolved", alert_type: str | None = None,
                severity: str | None = None, limit: int = 50) -> list[dict]:
    where: list[str] = []
    p: dict = {"n": limit}
    if status == "unresolved":
        where.append("status <> 'resolved'")
    elif status:
        where.append("status = :st"); p["st"] = status
    if alert_type:
        where.append("alert_type = :t"); p["t"] = alert_type
    if severity:
        where.append("severity = :s"); p["s"] = severity
    sql = f"""SELECT alert_id, alert_type, severity, priority::float AS priority, status, title, entity_type, entity_id,
                     recommended_action, evidence, as_of_date, occurrences, missed_runs, created_at, updated_at,
                     acknowledged_by, resolved_by, resolution_note
              FROM app.alerts {'WHERE ' + ' AND '.join(where) if where else ''}
              ORDER BY priority DESC NULLS LAST, alert_id LIMIT :n"""
    with engine.connect() as c:
        return [dict(r) for r in c.execute(text(sql), p).mappings().all()]


def escalate(engine: Engine, alert_id: int, user_id: int, cfg: dict, note: str | None = None) -> int:
    """Send an unresolved alert to the human approval queue (action review_alert), for a decision that
    needs someone else, e.g. qualifying a second supplier. One pending request per alert."""
    with engine.begin() as conn:
        u = _user(conn, user_id)
        a = conn.execute(text("""SELECT alert_id, alert_type, status, title, recommended_action, evidence, severity
                                 FROM app.alerts WHERE alert_id = :a FOR UPDATE"""), {"a": alert_id}).mappings().first()
        if a is None:
            raise AlertError(f"alert {alert_id} does not exist")
        if not allowed(u["role"], a["alert_type"], cfg):
            raise AlertError(f"role {u['role']} may not act on {a['alert_type']} alerts")
        if a["status"] == "resolved":
            raise AlertError(f"alert {alert_id} is resolved")
        dup = conn.execute(text("""SELECT request_id FROM app.approval_requests WHERE status = 'pending'
                                   AND action_type = 'review_alert' AND entity_id = :e"""), {"e": str(alert_id)}).first()
        if dup is not None:
            raise AlertError(f"alert {alert_id} already has pending request {dup[0]}")
        rid = conn.execute(text("""
            INSERT INTO app.approval_requests (requested_by_role, requested_by, action_type, entity_type, entity_id, summary, evidence)
            VALUES (:r, :u, 'review_alert', 'alert', :e, :s, CAST(:ev AS jsonb)) RETURNING request_id"""),
            {"r": u["role"], "u": user_id, "e": str(alert_id), "s": f"{a['title']}. Proposed: {a['recommended_action']}"[:400],
             "ev": _js({"alert_id": alert_id, "severity": a["severity"], "note": note, "evidence": a["evidence"]})}).scalar_one()
        conn.execute(text("""INSERT INTO app.audit_logs (user_id, action, entity_type, entity_id, details)
                             VALUES (:u, 'alert_escalated', 'alert', :e, CAST(:d AS jsonb))"""),
                     {"u": user_id, "e": str(alert_id), "d": _js({"request_id": rid, "note": note})})
    return rid
