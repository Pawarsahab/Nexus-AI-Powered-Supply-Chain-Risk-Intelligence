"""Monthly data drift and performance of the shipment delay model, by replaying the months after training
(FR-B-10, NFR-OBS-3). Each month is scored with the production model as it is, then compared with the labels.

Two comparisons answer different questions:
- against the training data (drift) and the validation period (performance): has something changed?
- against a challenger retrained every month on all deliveries known by then: would retraining have helped?

A month's labels are complete only after its last delivery, up to about a week later. The replay has them all; a
live job would judge a month once its deliveries are in.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score

from ml.evaluation.metrics import binary_metrics
from ml.monitoring.policy import drift_status, performance_status
from ml.shipment_delay.features import split
from ml.shipment_delay.model import Calibrator, DelayModelBundle, build_pipeline
from ml.shipment_delay.scoring import drift_report
from ml.shipment_delay.train import LABEL, baseline_scores, global_importance


def measure(y: np.ndarray, p: np.ndarray, threshold: float) -> dict:
    m = binary_metrics(y, p, threshold)
    m["calibration_gap"] = float(p.mean() - y.mean())
    return m


def intervals(y: np.ndarray, p: np.ndarray, n: int, seed: int = 42) -> dict:
    """95% bootstrap intervals of ROC-AUC, Brier score and the absolute calibration gap."""
    rng = np.random.default_rng(seed)
    auc, brier, gap = [], [], []
    for _ in range(n):
        i = rng.integers(0, len(y), len(y))
        yy, pp = y[i], p[i]
        if 0 < yy.mean() < 1:
            auc.append(roc_auc_score(yy, pp))
        brier.append(((pp - yy) ** 2).mean())
        gap.append(abs(pp.mean() - yy.mean()))
    q = lambda v: (float(np.quantile(v, 0.025)), float(np.quantile(v, 0.975)))
    return {"roc_auc": q(auc) if auc else (0.0, 1.0), "brier": q(brier), "abs_calibration_gap": q(gap)}


def months(df: pd.DataFrame, first: str) -> list[pd.Timestamp]:
    m = df.loc[df["order_ts"] >= pd.Timestamp(first), "order_ts"].dt.to_period("M").dt.start_time
    return sorted(m.unique())


def challenger(df: pd.DataFrame, month: pd.Timestamp, b: DelayModelBundle, cfg: dict) -> np.ndarray:
    """Probabilities for `month` from the same algorithm refitted on every delivery completed before it.
    The newest 20% of those deliveries set the calibration, as in the original training."""
    y = LABEL[b.target]
    known = df[(~df["is_cancelled"]) & (df["actual_date"] < month) & (df["order_ts"] < month)].sort_values("order_ts")
    cut = int(len(known) * 0.8)
    fit, cal = known.iloc[:cut], known.iloc[cut:]
    cw = b.metrics["chosen"]["class_weight"]
    pipe = build_pipeline(b.algorithm, b.categorical, b.numeric, dict(cfg["models"][b.algorithm]),
                          None if cw == "none" else cw, cfg["seed"])
    pipe.fit(fit[b.features], fit[y])
    c = Calibrator(b.metrics["chosen"]["calibration"]).fit(pipe.predict_proba(cal[b.features])[:, 1], cal[y].to_numpy())
    cur = _month(df, month)
    return np.clip(c.transform(pipe.predict_proba(cur[b.features])[:, 1]), 0, 1)


def _month(df: pd.DataFrame, month: pd.Timestamp) -> pd.DataFrame:
    return df[(~df["is_cancelled"]) & (df["order_ts"] >= month) & (df["order_ts"] < month + pd.offsets.MonthBegin(1))]


def run(df: pd.DataFrame, bundle: DelayModelBundle, train_cfg: dict, cfg: dict, with_challenger: bool = True) -> dict:
    """`df` is the Phase 5 feature table. Returns one drift row and one performance row per month."""
    y = LABEL[bundle.target]
    parts = split(df, train_cfg)
    va = parts["valid"]
    ref = measure(va[y].to_numpy(), bundle.predict_proba(va), bundle.threshold)
    miss_ref = parts["train"][bundle.features].isna().mean()
    importance = global_importance(bundle, va, n=1500)
    share = (importance / importance.sum()).to_dict()
    drift: list[dict] = []
    perf: list[dict] = []
    for m in months(df, cfg["first_month"]):
        cur = _month(df, m)
        end = (m + pd.offsets.MonthBegin(1)).date()
        base = {"period_start": m.date(), "period_end": end, "n": len(cur)}
        if len(cur) < cfg["min_shipments"]:
            for rows in (drift, perf):
                rows.append({**base, "status": "insufficient_data", "reasons": ["too few shipments to judge"], "metrics": {}})
            continue
        p = bundle.predict_proba(cur)
        d = drift_report(bundle, cur, p)
        psi = {**d["numeric_psi"], **d["categorical_psi"]}
        missing = (cur[bundle.features].isna().mean() - miss_ref).round(4).to_dict()
        status, why = drift_status(psi, missing, cfg["drift"])
        drifted = [k for k, v in psi.items() if v > cfg["drift"]["act"]]
        drift.append({**base, "status": status, "reasons": why, "metrics": {
            "psi": psi, "missing_share_change": {k: v for k, v in missing.items() if v},
            "features_over_act": len(drifted), "max_psi": max(psi.values()), "max_psi_feature": d["max_psi_feature"],
            "model_weight_of_drifted_features": round(sum(share.get(k, 0.0) for k in drifted), 4),
            "mean_score": d["score_distribution"]["mean"]}})
        yy = cur[y].to_numpy()
        met = measure(yy, p, bundle.threshold)
        ci = intervals(yy, p, cfg["performance"]["bootstrap"])
        status, why = performance_status(met, ref, ci, cfg["performance"])
        rule = baseline_scores(parts["train"], cur, y)["shipping mode + Same Day cut-off"]
        extra = {"rule_roc_auc": binary_metrics(yy, rule, 0.5)["roc_auc"]}
        if with_challenger:
            pc = challenger(df, m, bundle, train_cfg)
            cm = measure(yy, pc, bundle.threshold)
            extra |= {"challenger_roc_auc": cm["roc_auc"], "challenger_brier": cm["brier"],
                      "challenger_calibration_gap": cm["calibration_gap"],
                      "challenger_gain": cm["roc_auc"] - met["roc_auc"]}
        perf.append({**base, "status": status, "reasons": why, "metrics": {
            **{k: round(float(v), 5) for k, v in {**met, **extra}.items() if v is not None},
            "roc_auc_ci": [round(x, 4) for x in ci["roc_auc"]], "brier_ci": [round(x, 4) for x in ci["brier"]]}})
    return {"reference": {k: round(float(v), 5) for k, v in ref.items() if v is not None},
            "importance_share": {k: round(float(v), 4) for k, v in share.items()}, "data_drift": drift, "performance": perf}
