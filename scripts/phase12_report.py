"""Write reports/phase12/phase12_report.md from the stored alerts and scenarios.

    python scripts/run_alerts.py --replay --reset
    python scripts/run_scenarios.py
    python scripts/phase12_report.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.app.database.session import get_engine  # noqa: E402
from backend.app.simulation.report import write  # noqa: E402

if __name__ == "__main__":
    print(write(get_engine(), Path(__file__).resolve().parents[1] / "reports" / "phase12"))
