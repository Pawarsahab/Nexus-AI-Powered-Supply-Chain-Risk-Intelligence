"""Run the NEXUS alert engine (Phase 12).

    python scripts/run_alerts.py                       # one run at the configured as-of date
    python scripts/run_alerts.py --as-of 2018-01-22
    python scripts/run_alerts.py --replay --reset      # clear alerts, then run each replay date in order
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import text  # noqa: E402

from backend.app.alerts import engine as E  # noqa: E402
from backend.app.database.session import get_engine  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--as-of")
    ap.add_argument("--replay", action="store_true")
    ap.add_argument("--reset", action="store_true", help="delete all alerts, alert events and runs first")
    a = ap.parse_args()
    eng, cfg = get_engine(), E.load_config()
    if a.reset:
        with eng.begin() as c:
            c.execute(text("DELETE FROM app.alert_events; DELETE FROM app.alerts; DELETE FROM app.alert_runs"))
    dates = cfg["replay_dates"] if a.replay else [a.as_of or cfg["as_of"]]
    for d in dates:
        print(json.dumps(E.run(eng, cfg, d), default=str))


if __name__ == "__main__":
    main()
