"""Run the Phase 4 exploratory analysis and write reports/phase4/{eda_report.md, eda_results.json, figures/}.

Usage (repository root, database loaded by scripts/run_etl.py):
    python scripts/run_eda.py
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.app.database.session import get_engine  # noqa: E402
from pipelines.eda.report import build  # noqa: E402


def main() -> None:
    t0 = time.time()
    out = ROOT / "reports" / "phase4"
    results = build(get_engine(), out)
    print(f"EDA done in {time.time() - t0:.1f}s: {len(results['figures'])} figures, "
          f"{len(results['kpis'])} KPIs -> {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
