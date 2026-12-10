"""Write to app.audit_logs (FR-P-5) inside the caller's transaction."""

from __future__ import annotations

import json

from sqlalchemy import text

ROLES = ("executive", "logistics_manager", "procurement_manager", "inventory_planner", "analyst",
         "data_scientist", "admin")


def audit(conn, user_id: int | None, action: str, entity_type: str | None = None, entity_id=None,
          details: dict | None = None) -> None:
    conn.execute(text("""INSERT INTO app.audit_logs (user_id, action, entity_type, entity_id, details)
                         VALUES (:u, :a, :t, :e, CAST(:d AS jsonb))"""),
                 {"u": user_id, "a": action, "t": entity_type, "e": None if entity_id is None else str(entity_id),
                  "d": json.dumps(details or {}, default=str)})
