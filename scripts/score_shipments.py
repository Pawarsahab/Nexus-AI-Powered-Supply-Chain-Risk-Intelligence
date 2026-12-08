"""Batch-score shipments with the production delay model and log score distribution and drift (FR-B-8, FR-B-10).

DataCo has no open shipments, so a window of past orders is replayed as if open.

Usage (repository root):
    python scripts/score_shipments.py --from 2018-01-01 --to 2018-02-01
    python scripts/score_shipments.py --model shipment_delay_demo --from 2018-01-01 --to 2018-02-01
    python scripts/score_shipments.py --shipment 65001        # one shipment, printed as JSON
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.app.database.session import get_engine  # noqa: E402
from ml.shipment_delay.registry import load  # noqa: E402
from ml.shipment_delay.scoring import run_batch, score_shipments  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="shipment_delay", choices=["shipment_delay", "shipment_delay_demo"])
    ap.add_argument("--from", dest="date_from")
    ap.add_argument("--to", dest="date_to")
    ap.add_argument("--shipment", type=int)
    ap.add_argument("--batch-id")
    args = ap.parse_args()
    engine = get_engine()
    if args.shipment is not None:
        _, bundle = load(engine, args.model)
        scores, _ = score_shipments(engine, bundle, shipment_ids=[args.shipment])
        print(json.dumps(scores.to_dict(orient="records"), indent=1, default=str))
        return
    if not (args.date_from and args.date_to):
        ap.error("--from and --to are required for a batch")
    s = run_batch(engine, args.model, args.date_from, args.date_to, args.batch_id)
    print(json.dumps({k: s[k] for k in ("batch_id", "model", "version", "scored", "predicted_late", "bands")}, default=str))
    print("features with PSI > 0.2:", s["drift"].get("features_psi_over_0_2"))


if __name__ == "__main__":
    main()
