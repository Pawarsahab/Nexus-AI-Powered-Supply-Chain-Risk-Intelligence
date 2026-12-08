"""Score all suppliers monthly, backtest the scores, store them and write reports/phase6.

Usage (repository root, database loaded):
    python scripts/score_suppliers.py
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.app.analytics import supplier_risk as S  # noqa: E402
from backend.app.database.session import get_engine  # noqa: E402
from ml.supplier_risk import backtest as B  # noqa: E402
from ml.supplier_risk.report import write  # noqa: E402


def main() -> None:
    t0 = time.time()
    cfg = S.load_config()
    engine = get_engine()
    inp = S.load_inputs(engine)
    hist = S.compute_history(inp, cfg)
    tr = B.truth(engine)
    bt = B.run(hist, inp["po"], tr, cfg)
    tiers = B.tier_check(bt["pooled"], hist)
    det = B.deterioration_check(hist, tr)
    stored = S.store(engine, hist, cfg, bt["labels"])

    latest = S.latest_scores(engine, cfg["method_version"]).sort_values("risk_score", ascending=False)
    compare = S.compare_suppliers(engine, latest["supplier_id"].head(4).tolist(), cfg["method_version"])
    sp = inp["supplier_products"]
    multi = sp[sp["suppliers_for_product"] == sp["suppliers_for_product"].max()]["product_id"].min()
    single = sp[sp["suppliers_for_product"] == 1]["product_id"].min()
    alts = {int(p): S.alternatives(engine, int(p), cfg["method_version"]) for p in (multi, single)}
    codes = dict(zip(inp["suppliers"]["supplier_id"], inp["suppliers"]["code"]))
    path = write(ROOT / "reports" / "phase6", cfg, hist, bt, tiers, det, compare, alts, codes, stored)
    s = bt["summary"]
    print(f"{stored} scores stored; backtest mean Spearman: reliability {s['unreliability']['mean_spearman']:.3f} "
          f"({bt['labels']['reliability']}), risk {s['risk_score']['mean_spearman']:.3f} ({bt['labels']['risk']}); "
          f"deterioration episodes detected {sum(e['detected'] for e in det['episodes'])}/{len(det['episodes'])}; "
          f"done in {time.time() - t0:.0f}s -> {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
