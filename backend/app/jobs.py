"""Run a script as a job: one at a time, with a time limit, and recorded in app.job_runs (Phase 16)."""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import time
from collections.abc import Callable

from sqlalchemy import Engine, text

from backend.app.core.config import ROOT

log = logging.getLogger("nexus.jobs")
Runner = Callable[[list[str], int], tuple[int, str]]


def run_script(command: list[str], timeout_s: int) -> tuple[int, str]:
    """Each job has its own process, so its memory is freed when it ends. Output goes to the log as it is."""
    tail: list[str] = []
    p = subprocess.Popen([sys.executable, *command], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                         encoding="utf-8", errors="replace", env={**os.environ, "PYTHONPATH": str(ROOT), "PYTHONUNBUFFERED": "1"})
    start = time.monotonic()
    try:
        out, _ = p.communicate(timeout=timeout_s)
    except subprocess.TimeoutExpired:
        p.kill()
        out, _ = p.communicate()
        tail.append(f"stopped after {time.monotonic() - start:.0f} s (time limit)")
    print(out, flush=True)
    tail = [*out.strip().splitlines()[-8:], *tail]
    return p.returncode, "\n".join(tail)[-2000:]


def run_job(engine: Engine, name: str, command: list[str], timeout_s: int = 3600, runner: Runner = run_script) -> str:
    """Returns 'succeeded', 'failed' or 'skipped' (the same job is running somewhere else)."""
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as c:
        if not c.execute(text("SELECT pg_try_advisory_lock(hashtext(:k))"), {"k": f"nexus_job:{name}"}).scalar_one():
            log.warning("%s is already running; skipped", name)
            return "skipped"
        try:
            # Holding the lock proves that an older 'running' row belongs to a process that died.
            c.execute(text("""UPDATE app.job_runs SET status = 'failed', finished_at = now(), detail = 'the process ended early'
                              WHERE job = :j AND status = 'running'"""), {"j": name})
            rid = c.execute(text("INSERT INTO app.job_runs (job, status) VALUES (:j, 'running') RETURNING run_id"),
                            {"j": name}).scalar_one()
            t = time.monotonic()
            try:
                code, detail = runner(command, timeout_s)
            except Exception as e:
                code, detail = 1, f"{type(e).__name__}: {e}"
            status = "succeeded" if code == 0 else "failed"
            c.execute(text("UPDATE app.job_runs SET status = :s, finished_at = now(), detail = :d WHERE run_id = :r"),
                      {"s": status, "d": detail, "r": rid})
            (log.info if code == 0 else log.error)("%s %s in %.0f s", name, status, time.monotonic() - t)
            return status
        finally:
            c.execute(text("SELECT pg_advisory_unlock(hashtext(:k))"), {"k": f"nexus_job:{name}"})
