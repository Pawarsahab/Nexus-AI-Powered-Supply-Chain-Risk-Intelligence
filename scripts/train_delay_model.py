"""Train, evaluate, register and (if it qualifies) promote the shipment delay models, then replay a
batch scoring run and write reports/phase5.

Usage (repository root, database loaded):
    python scripts/train_delay_model.py                 # real label and, if enabled, the synthetic demo label
    python scripts/train_delay_model.py --target real   # real label only
    python scripts/train_delay_model.py --no-batch      # skip the batch scoring replay
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.app.database.session import get_engine  # noqa: E402
from ml.shipment_delay import registry  # noqa: E402
from ml.shipment_delay.features import build_dataset, feature_lists, load_config, split  # noqa: E402
from ml.shipment_delay.report import write  # noqa: E402
from ml.shipment_delay.scoring import run_batch  # noqa: E402
from ml.shipment_delay.train import LABEL, global_importance, train_and_evaluate  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", choices=["real", "demo", "all"], default="all")
    ap.add_argument("--no-batch", action="store_true")
    args = ap.parse_args()

    t0 = time.time()
    cfg = load_config()
    engine = get_engine()
    targets = ["real", "demo"] if args.target == "all" else [args.target]
    if not cfg["demo_target"]["enabled"]:
        if "demo" in targets and args.target == "demo":
            sys.exit("demo_target.enabled is false in configs/delay_model.yaml")
        targets = [t for t in targets if t != "demo"]
    df = build_dataset(engine, cfg)
    test = split(df, cfg)["test"]
    results = {}
    for target in targets:
        bundle, metrics = train_and_evaluate(df, cfg, target)
        reg = registry.register(engine, bundle, cfg)
        ok, why = registry.should_promote(engine, bundle, cfg["promotion"])
        if ok:
            registry.promote(engine, bundle.name, bundle.version)
        imp = global_importance(bundle, test, seed=cfg["seed"])
        batch = None
        if not args.no_batch and registry.production(engine, bundle.name):
            batch = run_batch(engine, bundle.name, "2018-01-01", "2018-02-01",
                              batch_id=f"{bundle.name}-replay-2018-01", data=df)
        real_cat, real_num = feature_lists(cfg, "real")
        cat, num = feature_lists(cfg, target)
        results[target] = {"metrics": metrics, "importance": imp, "y_test": test[LABEL[target]].to_numpy(),
                           "p_test": bundle.predict_proba(test), "registry": {"name": bundle.name, **reg},
                           "promotion": ("promoted to production: " if ok else "kept as candidate: ") + why,
                           "batch": batch, "synthetic_features": sorted(set(cat + num) - set(real_cat + real_num))}
        a = metrics["chosen"]["algorithm"]
        t = metrics["test"]
        b = t["baseline: shipping mode + Same Day cut-off"]
        print(f"[{target}] {bundle.name} {bundle.version}: {a}, test accuracy {t[a]['accuracy']:.4f} "
              f"(rule {b['accuracy']:.4f}), ROC-AUC {t[a]['roc_auc']:.4f} (rule {b['roc_auc']:.4f}); "
              f"{results[target]['promotion']}")
    path = write(ROOT / "reports" / "phase5", results)
    print(f"done in {time.time() - t0:.0f}s -> {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
