"""Background jobs on a schedule (Phase 16; APScheduler in its own container, as chosen in Phase 1).

    python -m backend.app.worker               # run the schedule in configs/schedule.yaml until stopped
    python -m backend.app.worker --run NAME    # run one job now
    python -m backend.app.worker --list        # the jobs, their times and their last run
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
import tempfile
from pathlib import Path

import yaml
from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger
from sqlalchemy import text

from backend.app.core import logging as nexus_logging
from backend.app.core.config import ROOT
from backend.app.database.session import get_engine
from backend.app.jobs import run_job

log = logging.getLogger("nexus.worker")
HEARTBEAT = Path(tempfile.gettempdir()) / "nexus-worker-alive"     # the container's health check reads its age


def load_schedule() -> dict:
    cfg = yaml.safe_load((ROOT / "configs" / "schedule.yaml").read_text(encoding="utf-8"))
    for name, j in cfg["jobs"].items():
        CronTrigger.from_crontab(j["cron"], timezone=cfg["timezone"])
        if not (ROOT / j["command"][0]).is_file():
            raise ValueError(f"job {name}: {j['command'][0]} does not exist")
    return cfg


def build(cfg: dict) -> BlockingScheduler:
    s = BlockingScheduler(timezone=cfg["timezone"])
    for name, j in cfg["jobs"].items():
        s.add_job(run_job, CronTrigger.from_crontab(j["cron"], timezone=cfg["timezone"]), id=name,
                  args=[get_engine(), name, j["command"]], coalesce=True, max_instances=1, misfire_grace_time=3600)
    s.add_job(HEARTBEAT.touch, "interval", seconds=30, id="heartbeat")
    return s


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()
    nexus_logging.setup(os.getenv("NEXUS_LOG_LEVEL", "INFO"))
    cfg = load_schedule()
    if a.list:
        with get_engine().connect() as c:
            last = {r.job: r for r in c.execute(text("""SELECT DISTINCT ON (job) job, status, started_at FROM app.job_runs
                                                        ORDER BY job, started_at DESC"""))}
        for name, j in cfg["jobs"].items():
            r = last.get(name)
            print(f"{name:18} {j['cron']:14} {cfg['timezone']}  last run: " + (f"{r.status}, {r.started_at:%Y-%m-%d %H:%M}" if r else "never"))
        return
    if a.run:
        if a.run not in cfg["jobs"]:
            sys.exit(f"unknown job {a.run}; jobs: {', '.join(cfg['jobs'])}")
        sys.exit(run_job(get_engine(), a.run, cfg["jobs"][a.run]["command"]) != "succeeded")
    HEARTBEAT.touch()
    log.info("worker started: %s", ", ".join(f"{n} ({j['cron']})" for n, j in cfg["jobs"].items()))
    build(cfg).start()


if __name__ == "__main__":
    main()
