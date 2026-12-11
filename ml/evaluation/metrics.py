"""Classification metrics shared by the NEXUS models (Phase 5 onwards)."""

from __future__ import annotations

import numpy as np
from sklearn.metrics import (
    accuracy_score,
    average_precision_score,
    brier_score_loss,
    f1_score,
    precision_recall_curve,
    precision_score,
    recall_score,
    roc_auc_score,
)


def expected_calibration_error(y: np.ndarray, p: np.ndarray, bins: int = 10) -> float:
    """Mean |observed rate - mean probability| over equal-width bins, weighted by bin size."""
    y, p = np.asarray(y, float), np.asarray(p, float)
    idx = np.minimum((p * bins).astype(int), bins - 1)
    ece = 0.0
    for b in range(bins):
        m = idx == b
        if m.any():
            ece += m.mean() * abs(y[m].mean() - p[m].mean())
    return float(ece)


def average_precision_random_ties(y, p, repeats: int = 5) -> float:
    """Average precision with tied scores broken at random (mean over a few fixed orders).

    sklearn's average precision scores a block of tied scores at the block's final precision, which
    penalises rule baselines (few distinct scores) against models with continuous scores. Breaking
    ties at random makes the two comparable. Continuous scores are unaffected."""
    y, p = np.asarray(y, int), np.asarray(p, float)
    if len(np.unique(p)) > 0.5 * len(p):
        return float(average_precision_score(y, p))
    vals = []
    for s in range(repeats):
        noise = np.random.default_rng(s).random(len(p)) * 1e-9
        vals.append(average_precision_score(y, p + noise))
    return float(np.mean(vals))


def binary_metrics(y, p, threshold: float) -> dict:
    y, p = np.asarray(y, int), np.asarray(p, float)
    pred = (p >= threshold).astype(int)
    out: dict = {"n": int(len(y)), "positive_rate": float(y.mean()), "threshold": float(threshold),
           "accuracy": float(accuracy_score(y, pred)),
           "precision": float(precision_score(y, pred, zero_division=0)),
           "recall": float(recall_score(y, pred, zero_division=0)),
           "f1": float(f1_score(y, pred, zero_division=0)),
           "brier": float(brier_score_loss(y, p)), "ece": expected_calibration_error(y, p)}
    if 0 < y.mean() < 1:
        out["pr_auc"] = average_precision_random_ties(y, p)
        out["roc_auc"] = float(roc_auc_score(y, p))
    else:
        out["pr_auc"] = out["roc_auc"] = None
    return out


def best_threshold(y, p, metric: str = "accuracy") -> float:
    """Threshold on validation scores that maximises accuracy, F1 or Youden's J (TPR - FPR)."""
    y, p = np.asarray(y, int), np.asarray(p, float)
    if metric == "f1":
        return best_f1_threshold(y, p)
    best, best_t = -np.inf, 0.5
    pos, neg = y.sum(), (1 - y).sum()
    order = np.argsort(-p)
    ps, ys = p[order], y[order]
    tp = np.cumsum(ys); fp = np.cumsum(1 - ys)
    last = np.r_[ps[1:] != ps[:-1], True]           # predict 1 for scores >= ps[i]
    for i in np.flatnonzero(last):
        if metric == "accuracy":
            v = (tp[i] + (neg - fp[i])) / len(y)
        elif metric == "youden":
            v = tp[i] / pos - fp[i] / neg
        else:
            raise ValueError(metric)
        if v > best:
            best, best_t = v, ps[i]
    return float(best_t)


def best_f1_threshold(y, p) -> float:
    prec, rec, thr = precision_recall_curve(np.asarray(y, int), np.asarray(p, float))
    f1 = np.where(prec + rec > 0, 2 * prec * rec / np.maximum(prec + rec, 1e-12), 0)[:-1]
    return float(thr[int(np.argmax(f1))])
