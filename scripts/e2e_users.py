"""Temporary accounts for the browser tests (frontend/e2e). Not for real use.

    create   makes one user per role with random passwords and prints them as JSON to the test runner
    delete   removes those users and everything they wrote, found by the run's tag
"""

import json
import re
import secrets
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import text  # noqa: E402

from backend.app.database.session import get_engine  # noqa: E402
from backend.app.services import auth  # noqa: E402

ROLES = ("admin", "analyst", "procurement_manager", "logistics_manager")


def create() -> dict:
    tag = secrets.token_hex(4)
    users = {}
    for r in ROLES:
        email, pw = f"e2e.{r}.{tag}@example.com", secrets.token_urlsafe(18)
        auth.create_user(get_engine(), email, pw, r, f"Test {r.replace('_', ' ')}")
        users[r] = {"email": email, "password": pw}
    return {"tag": tag, "users": users}


def delete(tag: str) -> int:
    if not re.fullmatch(r"[0-9a-f]{8}", tag):
        raise SystemExit("not a test tag")
    with get_engine().begin() as c:
        rows = c.execute(text("SELECT user_id, created_at FROM app.users WHERE email LIKE :p"),
                         {"p": f"e2e.%.{tag}@example.com"}).all()
        if not rows:
            return 0
        u = {"u": [r[0] for r in rows]}
        c.execute(text("DELETE FROM app.approval_requests WHERE requested_by = ANY(:u) OR decided_by = ANY(:u)"), u)
        c.execute(text("UPDATE app.scenario_simulations SET created_by = NULL WHERE created_by = ANY(:u)"), u)
        c.execute(text("DELETE FROM app.alert_settings WHERE updated_by = ANY(:u)"), u)
        # agent traces hold no user id: remove the one fixed question the tests ask, since this run began
        c.execute(text("DELETE FROM app.agent_traces WHERE created_at >= :t AND question = :q"),
                  {"t": min(r[1] for r in rows), "q": "Which products may run out of stock soon? (browser test)"})
        c.execute(text("DELETE FROM app.audit_logs WHERE user_id = ANY(:u)"), u)
        return c.execute(text("DELETE FROM app.users WHERE user_id = ANY(:u)"), u).rowcount


if __name__ == "__main__":
    if sys.argv[1:] == ["create"]:
        print(json.dumps(create()))
    elif len(sys.argv) == 3 and sys.argv[1] == "delete":
        print(json.dumps({"deleted": delete(sys.argv[2])}))
    else:
        raise SystemExit(__doc__)
