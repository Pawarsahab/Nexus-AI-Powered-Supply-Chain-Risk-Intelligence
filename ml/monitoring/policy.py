"""Turns measurements into statuses and statuses into one decision per model (configs/monitoring.yaml).

Pure functions: no database and no model, so every rule has a unit test.
"""

from __future__ import annotations

from pathlib import Path

import yaml

CONFIG = Path(__file__).resolve().parents[2] / "configs" / "monitoring.yaml"


def load_policy(path: Path = CONFIG) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def drift_status(psi: dict[str, float], missing_change: dict[str, float], cfg: dict) -> tuple[str, list[str]]:
    act = sorted((k for k, v in psi.items() if v > cfg["act"]), key=lambda k: -psi[k])
    watch = sorted((k for k, v in psi.items() if cfg["watch"] < v <= cfg["act"]), key=lambda k: -psi[k])
    gaps = sorted(k for k, v in missing_change.items() if abs(v) > cfg["missing_share_act"])
    why = []
    if act:
        why.append(f"{len(act)} feature(s) above PSI {cfg['act']}: {', '.join(act)}")
    if gaps:
        why.append(f"share of missing values changed: {', '.join(gaps)}")
    if watch:
        why.append(f"{len(watch)} feature(s) above PSI {cfg['watch']}: {', '.join(watch)}")
    return ("act" if act or gaps else "watch" if watch else "ok"), why


def performance_status(m: dict, ref: dict, ci: dict, cfg: dict) -> tuple[str, list[str]]:
    """`act` when the whole 95% interval is beyond a limit, `watch` when only the point estimate is."""
    tests = [
        ("ROC-AUC", m["roc_auc"], ci["roc_auc"], ref["roc_auc"] - cfg["max_roc_auc_drop"], "below"),
        ("Brier score", m["brier"], ci["brier"], ref["brier"] + cfg["max_brier_increase"], "above"),
        ("calibration gap", abs(m["calibration_gap"]), ci["abs_calibration_gap"], cfg["max_calibration_gap"], "above"),
    ]
    status, why = "ok", []
    for name, value, (lo, hi), limit, side in tests:
        if value is None:
            continue
        beyond = value < limit if side == "below" else value > limit
        surely = hi < limit if side == "below" else lo > limit
        if beyond:
            why.append(f"{name} {value:.3f} is {side} the limit {limit:.3f}" + ("" if surely else " (within noise)"))
            status = "act" if surely or status == "act" else "watch"
    return status, why


def longest_run_at_end(statuses: list[str], bad: str = "act") -> int:
    n = 0
    for s in reversed(statuses):
        if s != bad:
            break
        n += 1
    return n


def decide_heuristic(validity: list[str]) -> tuple[str, list[str]]:
    """For a score that is computed by a formula and not trained: there is nothing to retrain."""
    judged = [s for s in validity if s != "insufficient_data"]
    bad = judged.count("act")
    if bad:
        return "investigate", [f"the score did not rank suppliers by later lateness in {bad} of {len(judged)} periods; "
                               "it is labelled heuristic for this reason (ADR 0004) and is not retrained"]
    return "keep", ["no limit is broken"]


def decide(performance: list[str], drift: list[str], cfg: dict, nothing_helps: bool = False) -> tuple[str, list[str]]:
    """keep | investigate | retrain | stop_using from the judged periods, oldest first. `nothing_helps` says no
    available model would have been useful in those periods, so retraining is not the answer."""
    perf = [s for s in performance if s != "insufficient_data"]
    need = cfg["consecutive_periods"]
    run = longest_run_at_end(perf)
    if run >= need and nothing_helps:
        return "stop_using", [f"accuracy broke its limits in the last {run} judged periods (limit {need}), and none of the "
                              "candidate models beats having no forecast"]
    if run >= need:
        return "retrain", [f"performance broke its limits in the last {run} judged periods (limit {need})"]
    why = []
    if "act" in perf:
        why.append(f"performance broke a limit in {perf.count('act')} of {len(perf)} periods, not {need} in a row at the end")
    if drift and drift[-1] == "act":
        why.append("the latest inputs differ from the training data")
    elif drift and drift[-1] == "watch":
        why.append("the latest inputs differ slightly from the training data")
    if not why:
        return "keep", ["no limit is broken"]
    return "investigate", why
