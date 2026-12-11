"""Create an API user (Phase 13). The password is never printed or logged.

    .venv\\Scripts\\python.exe scripts\\create_user.py --email you@example.com --role admin --name "Your Name"

Where the password comes from, in this order:
  1. --password-stdin            first line of stdin (for scripts)
  2. NEXUS_NEW_USER_PASSWORD     environment variable, if set
  3. a hidden prompt             in a real console (PowerShell, cmd, Windows Terminal)
  4. a small password window     where hidden prompts do not work (Git Bash, PowerShell ISE, some IDE
                                 consoles: there getpass waits on a console nobody can see), or with --gui
"""

from __future__ import annotations

import argparse
import getpass
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENV_VAR = "NEXUS_NEW_USER_PASSWORD"
sys.path.insert(0, str(ROOT))


def use_project_python() -> None:
    """Started with another Python (for example without activating .venv)? Run again with the project's."""
    venv = ROOT / ".venv"
    exe = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if exe.exists() and Path(sys.prefix).resolve() != venv.resolve():
        sys.exit(subprocess.run([str(exe), str(Path(__file__).resolve()), *sys.argv[1:]]).returncode)


def ask_in_window() -> str:
    try:
        import tkinter as tk
        from tkinter import simpledialog
        root = tk.Tk()
    except Exception:
        sys.exit(f"This terminal cannot show a hidden prompt. Run the command in PowerShell, or set {ENV_VAR} first.")
    print("This terminal cannot hide typing, so a password window has opened (look behind other windows).", flush=True)
    root.withdraw()
    root.attributes("-topmost", True)
    try:
        pw = simpledialog.askstring("NEXUS", "Password (at least 12 characters):", show="*", parent=root)
        again = simpledialog.askstring("NEXUS", "Repeat password:", show="*", parent=root) if pw else None
    finally:
        root.destroy()
    if not pw or again is None:
        sys.exit("cancelled; no user was created")
    if pw != again:
        sys.exit("passwords do not match; no user was created")
    return pw


def read_password(from_stdin: bool, gui: bool) -> str:
    if from_stdin:
        return sys.stdin.readline().rstrip("\r\n")
    if os.environ.get(ENV_VAR):
        print(f"using the password from {ENV_VAR}", flush=True)
        return os.environ[ENV_VAR]
    if gui or not (sys.stdin and sys.stdin.isatty()):
        return ask_in_window()
    print("Nothing appears while you type the password; type it and press Enter.", flush=True)
    pw = getpass.getpass("Password (at least 12 characters): ")
    if getpass.getpass("Repeat password: ") != pw:
        sys.exit("passwords do not match; no user was created")
    return pw


def main() -> None:
    use_project_python()
    if not {"-h", "--help"} & set(sys.argv):
        print("Starting (this can take a few seconds)...", flush=True)
    from sqlalchemy.exc import OperationalError

    from backend.app.database.session import get_engine
    from backend.app.services.audit import ROLES
    from backend.app.services.auth import AuthError, create_user

    ap = argparse.ArgumentParser()
    ap.add_argument("--email", required=True)
    ap.add_argument("--role", required=True, choices=ROLES)
    ap.add_argument("--name")
    ap.add_argument("--password-stdin", action="store_true", help="read the password from the first line of stdin")
    ap.add_argument("--gui", action="store_true", help="ask for the password in a window")
    a = ap.parse_args()
    try:
        with get_engine().connect():      # fail before asking for a password
            pass
        u = create_user(get_engine(), a.email, read_password(a.password_stdin, a.gui), a.role, a.name)
    except OperationalError:
        sys.exit("cannot reach the database; start Docker Desktop and the nexus-postgres container, then try again")
    except AuthError as e:
        sys.exit(f"not created: {e}")
    print(f"created user {u['user_id']} {u['email']} ({u['role']})")


if __name__ == "__main__":
    main()
