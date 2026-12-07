"""Load-run bookkeeping: one etl.load_runs row per step, with status, row counts and errors."""

from __future__ import annotations

import json
import logging
import subprocess
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import Connection, Engine, text

ROOT = Path(__file__).resolve().parents[2]
log = logging.getLogger("etl")


def code_version() -> str:
    """Current git commit (with -dirty if there are uncommitted changes), or 'unknown'."""
    try:
        sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True,
                             text=True, check=True).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT, capture_output=True,
                               text=True, check=True).stdout.strip()
        return f"{sha}-dirty" if dirty else sha
    except Exception:  # git missing or not a repository
        return "unknown"


@dataclass
class Run:
    load_id: int
    step: str
    rows_in: int | None = None
    rows_out: int | None = None
    extra: dict = field(default_factory=dict)


@contextmanager
def load_run(engine: Engine, pipeline: str, step: str, *, source_dataset: str | None = None,
             source_file: str | None = None, source_sha256: str | None = None, params: dict | None = None):
    """Create a 'running' row, yield a Run, then mark it succeeded or failed (in its own transaction)."""
    with engine.begin() as conn:
        load_id = conn.execute(
            text("""INSERT INTO etl.load_runs (pipeline, step, source_dataset, source_file, source_sha256,
                                               code_version, params)
                    VALUES (:p, :s, :ds, :sf, :sha, :cv, CAST(:params AS jsonb)) RETURNING load_id"""),
            {"p": pipeline, "s": step, "ds": source_dataset, "sf": source_file, "sha": source_sha256,
             "cv": code_version(), "params": json.dumps(params or {}, default=str)},
        ).scalar_one()
    run = Run(load_id=load_id, step=step)
    log.info("step %s started (load_id=%s)", step, load_id)
    try:
        yield run
    except Exception as exc:
        with engine.begin() as conn:
            conn.execute(text("""UPDATE etl.load_runs SET status='failed', error=:e, finished_at=now()
                                 WHERE load_id=:id"""), {"e": f"{type(exc).__name__}: {exc}"[:4000], "id": load_id})
        log.error("step %s failed (load_id=%s): %s", step, load_id, exc)
        raise
    with engine.begin() as conn:
        conn.execute(text("""UPDATE etl.load_runs SET status='succeeded', rows_in=:ri, rows_out=:ro,
                             finished_at=now() WHERE load_id=:id"""),
                     {"ri": run.rows_in, "ro": run.rows_out, "id": load_id})
    log.info("step %s succeeded (load_id=%s, rows_in=%s, rows_out=%s)", step, load_id, run.rows_in, run.rows_out)


def run_sql_file(conn: Connection, path: Path, params: dict) -> None:
    """Execute a multi-statement SQL file; statements are separated by lines containing only ';'-ended SQL.

    Parameters use :name syntax and are bound per statement (no string formatting of values).
    """
    sql = path.read_text(encoding="utf-8")
    for stmt in split_sql(sql):
        used = {k: v for k, v in params.items() if f":{k}" in stmt}
        conn.execute(text(stmt), used)


def split_sql(sql: str) -> list[str]:
    """Split on semicolons at line ends, ignoring '--' comment lines. Good enough for our own files."""
    statements, buf = [], []
    for line in sql.splitlines():
        if line.strip().startswith("--"):
            continue
        buf.append(line)
        if line.rstrip().endswith(";"):
            stmt = "\n".join(buf).strip().rstrip(";")
            if stmt:
                statements.append(stmt)
            buf = []
    tail = "\n".join(buf).strip()
    if tail:
        statements.append(tail)
    return statements
