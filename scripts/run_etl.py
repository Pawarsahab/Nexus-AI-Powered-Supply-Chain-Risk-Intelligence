"""Run the NEXUS full-refresh ETL against the database configured in .env.

Usage (repository root, database up, migrations applied):
    docker compose up -d
    alembic -c backend/alembic.ini upgrade head
    python scripts/run_etl.py [--seed 42]

Logs are JSON lines on stdout and in reports/etl/etl_<timestamp>.log.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.app.database.session import get_engine  # noqa: E402
from pipelines.etl import pipeline  # noqa: E402


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return json.dumps({"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                           "level": record.levelname, "logger": record.name, "msg": record.getMessage()})


def setup_logging() -> Path:
    log_dir = ROOT / "reports" / "etl"
    log_dir.mkdir(parents=True, exist_ok=True)
    path = log_dir / f"etl_{datetime.now():%Y%m%d_%H%M%S}.log"
    fmt = JsonFormatter()
    handlers = [logging.StreamHandler(sys.stdout), logging.FileHandler(path, encoding="utf-8")]
    for h in handlers:
        h.setFormatter(fmt)
    logging.basicConfig(level=logging.INFO, handlers=handlers)
    return path


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--seed", type=int, default=None, help="synthetic data seed (default: env or config)")
    args = ap.parse_args()
    log_path = setup_logging()
    log = logging.getLogger("run_etl")
    t0 = time.perf_counter()
    try:
        summary = pipeline.run(get_engine(), seed=args.seed)
    except pipeline.ValidationFailed as exc:
        log.error("validation failed: %s", exc)
        return 2
    except Exception as exc:
        log.exception("ETL failed: %s", exc)
        return 1
    summary["seconds"] = round(time.perf_counter() - t0, 1)
    out = ROOT / "reports" / "etl" / "last_run_summary.json"
    out.write_text(json.dumps(summary, indent=2, default=str), encoding="utf-8")
    log.info("ETL succeeded in %ss; summary at %s; log at %s", summary["seconds"],
             out.relative_to(ROOT), log_path.relative_to(ROOT))
    return 0


if __name__ == "__main__":
    sys.exit(main())
