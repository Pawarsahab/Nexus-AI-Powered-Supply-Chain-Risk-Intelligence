"""Create an API user (Phase 13). The password is typed at a hidden prompt (or read from stdin with
--password-stdin) and is never printed or logged.

    python scripts/create_user.py --email you@example.com --role admin --name "Your Name"
"""

from __future__ import annotations

import argparse
import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.app.database.session import get_engine  # noqa: E402
from backend.app.services.audit import ROLES  # noqa: E402
from backend.app.services.auth import AuthError, create_user  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--email", required=True)
    ap.add_argument("--role", required=True, choices=ROLES)
    ap.add_argument("--name")
    ap.add_argument("--password-stdin", action="store_true", help="read the password from the first line of stdin")
    a = ap.parse_args()
    if a.password_stdin:
        pw = sys.stdin.readline().rstrip("\n")
    else:
        pw = getpass.getpass("Password (at least 12 characters): ")
        if getpass.getpass("Repeat password: ") != pw:
            sys.exit("passwords do not match")
    try:
        u = create_user(get_engine(), a.email, pw, a.role, a.name)
    except AuthError as e:
        sys.exit(f"not created: {e}")
    print(f"created user {u['user_id']} {u['email']} ({u['role']})")


if __name__ == "__main__":
    main()
