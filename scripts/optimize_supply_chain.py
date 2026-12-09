"""Phase 9: supply chain optimisation.

Replans the last full pre-break quarter's purchase orders and routing (baseline vs optimised), builds
live purchase-order and transfer proposals at the Phase 7 as-of date, runs the scenarios, checks every
plan independently, stores runs, proposals and scenarios, and writes reports/phase9.

Usage (repository root, database loaded, Phases 6-7 run, migrated to 0005):
    python scripts/optimize_supply_chain.py
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.app.database.session import get_engine  # noqa: E402
from backend.app.optimization import pipeline, report  # noqa: E402
from backend.app.optimization.data import load_config  # noqa: E402


def main() -> None:
    t0 = time.time()
    cfg = load_config()
    engine = get_engine()
    out = pipeline.run(engine, cfg)
    counts = pipeline.persist(engine, out)
    path = report.write(ROOT / "reports" / "phase9", out, counts)
    rep, lp = out["replan"], out["live_procurement"]
    print(f"replan: {rep['result'].status}, verified={rep['check']['ok'] if rep['check'] else False}, "
          f"cost {rep['baseline']['total_cost']:,.0f} -> {rep['optimized']['total_cost']:,.0f}")
    print(f"live purchase plan: {lp['result'].status}, shortfall allowed={lp['shortfall_allowed']}, "
          f"{counts['recommendations']} proposals stored (purchase orders and transfers)")
    print(f"{counts['runs']} runs, {counts['scenarios']} scenarios; report {path} ({time.time() - t0:.0f} s)")


if __name__ == "__main__":
    main()
