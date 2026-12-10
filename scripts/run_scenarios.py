"""Run what-if scenarios (Phase 12) and store them in app.scenario_simulations.

    python scripts/run_scenarios.py                    # every template in configs/scenarios.yaml
    python scripts/run_scenarios.py --spec '{"name": "S-128 out", "shocks": [{"type": "supplier_unavailable", "supplier": "S-128"}]}'
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.app.database.session import get_engine  # noqa: E402
from backend.app.simulation import model as M  # noqa: E402
from backend.app.simulation import run as S  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--spec", help="a scenario as JSON")
    ap.add_argument("--reuse", action="store_true", help="return a stored result for an identical request")
    a = ap.parse_args()
    eng = get_engine()
    specs = [json.loads(a.spec)] if a.spec else M.load_config()["templates"]
    for s in specs:
        r = S.simulate(eng, s, reuse=a.reuse)
        print(f"\n{r['name']}  status={r['status']}  scenario_id={r.get('scenario_id')}  {r['runtime_s']}s  reused={r['reused']}")
        for x in r["impact"]:
            print(f"  {x['kpi'][:48]:<48} {x['baseline']!s:>12} {x['scenario']!s:>12} {x['reoptimised']!s:>12}")


if __name__ == "__main__":
    main()
