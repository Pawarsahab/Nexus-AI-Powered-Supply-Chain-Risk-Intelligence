"""Train, select, calibrate and evaluate the shipment delay model (FR-B-3 to FR-B-6).

Protocol
1. Time split: train < 2017-01, validation 2017-01..06, test >= 2017-07 (config).
2. For each algorithm and class-weight option, fit on train and score validation; keep the class
   weight with the best validation PR-AUC (FR-B-5), then pick the algorithm with the best PR-AUC.
3. Validation is split by time into two halves. The calibrator (none / Platt / isotonic) is fitted
   on the first half and kept only if it lowers calibration error on the second half (FR-B-6).
   The operating threshold maximises the configured metric (accuracy) on the second half; baselines
   get their threshold the same way.
4. The chosen model stays as fitted on the training period; the test set is touched once, for the
   final numbers only.
5. Baselines (majority, mode-only, mode + Same Day cut-off) are scored on the same test set, with
   their probabilities estimated from the training period only.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from ml.evaluation.metrics import best_threshold, binary_metrics, expected_calibration_error
from ml.shipment_delay.features import feature_lists, split
from ml.shipment_delay.model import MODEL_NAMES, Calibrator, DelayModelBundle, build_pipeline

LABEL = {"real": "is_late", "demo": "is_late_demo"}


def baseline_scores(train: pd.DataFrame, other: pd.DataFrame, y: str) -> dict[str, np.ndarray]:
    """Rule baselines as probabilities learned from the training period only."""
    rate = train[y].mean()
    by_mode = train.groupby("shipping_mode")[y].mean()
    by_mode_noon = train.groupby(["shipping_mode", "same_day_after_noon"])[y].mean()
    key = pd.MultiIndex.from_frame(other[["shipping_mode", "same_day_after_noon"]])
    return {
        "majority class": np.full(len(other), rate),
        "shipping mode only": other["shipping_mode"].map(by_mode).fillna(rate).to_numpy(),
        "shipping mode + Same Day cut-off": pd.Series(by_mode_noon.reindex(key).to_numpy()).fillna(rate).to_numpy(),
    }


def train_and_evaluate(df: pd.DataFrame, cfg: dict, target: str = "real") -> tuple[DelayModelBundle, dict]:
    y = LABEL[target]
    cat, num = feature_lists(cfg, target)
    parts = split(df, cfg)
    tr, va, te = parts["train"], parts["valid"], parts["test"]
    seed = cfg["seed"]

    # 2. model and class-weight selection on validation
    candidates = []
    fitted = {}
    for name in MODEL_NAMES:
        for cw in cfg["class_weight_options"]:
            pipe = build_pipeline(name, cat, num, dict(cfg["models"][name]), cw, seed)
            pipe.fit(tr[cat + num], tr[y])
            pv = pipe.predict_proba(va[cat + num])[:, 1]
            m = binary_metrics(va[y], pv, 0.5)
            candidates.append({"algorithm": name, "class_weight": cw or "none", "valid_pr_auc": m["pr_auc"],
                               "valid_roc_auc": m["roc_auc"], "valid_f1_at_0.5": m["f1"], "valid_ece": m["ece"]})
            fitted[(name, cw or "none")] = pipe
    cand = pd.DataFrame(candidates)
    best_per_algo = cand.loc[cand.groupby("algorithm")["valid_pr_auc"].idxmax()].reset_index(drop=True)
    best = best_per_algo.loc[best_per_algo["valid_pr_auc"].idxmax()]
    algo, cw = best["algorithm"], best["class_weight"]

    # 3. calibration and threshold on time-ordered halves of validation
    va_sorted = va.sort_values("order_ts")
    half = len(va_sorted) // 2
    va_cal, va_sel = va_sorted.iloc[:half], va_sorted.iloc[half:]
    calib_report, per_algo_final = {}, {}
    for _, row in best_per_algo.iterrows():
        pipe = fitted[(row["algorithm"], row["class_weight"])]
        raw_cal = pipe.predict_proba(va_cal[cat + num])[:, 1]
        raw_sel = pipe.predict_proba(va_sel[cat + num])[:, 1]
        eces = {}
        cals = {}
        for method in ("none", "sigmoid", "isotonic"):
            c = Calibrator(method).fit(raw_cal, va_cal[y].to_numpy())
            cals[method] = c
            eces[method] = expected_calibration_error(va_sel[y], c.transform(raw_sel))
        method = min(eces, key=lambda k: (round(eces[k], 6), k != "none"))
        p_sel = cals[method].transform(raw_sel)
        thr = best_threshold(va_sel[y], p_sel, cfg["threshold_metric"])
        calib_report[row["algorithm"]] = {"ece_selection_half": eces, "chosen": method}
        per_algo_final[row["algorithm"]] = (pipe, cals[method], thr)

    # 4. test, touched once: every final candidate plus the baselines
    test_rows = {}
    for name, (pipe, cal, thr) in per_algo_final.items():
        p = np.clip(cal.transform(pipe.predict_proba(te[cat + num])[:, 1]), 0, 1)
        test_rows[name] = binary_metrics(te[y], p, thr)
    base = baseline_scores(tr, te, y)
    base_sel = baseline_scores(tr, va_sel, y)
    for bname, p in base.items():
        thr = best_threshold(va_sel[y], base_sel[bname], cfg["threshold_metric"])
        test_rows[f"baseline: {bname}"] = binary_metrics(te[y], p, thr)
    test_tbl = pd.DataFrame(test_rows).T

    pipe, cal, thr = per_algo_final[algo]
    p_test = np.clip(cal.transform(pipe.predict_proba(te[cat + num])[:, 1]), 0, 1)
    slices = {}
    for col in ("shipping_mode", "market"):
        slices[col] = {k: binary_metrics(g[y], p_test[te.index.get_indexer(g.index)], thr)
                       for k, g in te.groupby(col)}
    strongest = "baseline: shipping mode + Same Day cut-off"
    lift = {k: float(test_tbl.loc[algo, k] - test_tbl.loc[strongest, k])
            for k in ("accuracy", "pr_auc", "roc_auc", "f1", "brier")}
    lift_ci = paired_bootstrap(te[y].to_numpy(), p_test, base[strongest.removeprefix("baseline: ")],
                               thr, test_tbl.loc[strongest, "threshold"], seed=seed)

    reference = {
        "numeric": {c: _numeric_reference(tr[c]) for c in num},
        "categorical": {c: tr[c].astype(str).value_counts(normalize=True).round(6).to_dict() for c in cat},
        "score_quantiles_test": np.quantile(p_test, np.linspace(0, 1, 11)).tolist(),
    }
    if algo == "logistic_regression":
        Z = pipe.named_steps["pre"].transform(tr[cat + num].sample(100, random_state=seed))
        reference["background"] = (Z.toarray() if hasattr(Z, "toarray") else np.asarray(Z)).tolist()

    metrics = {
        "target": target, "label_column": y,
        "label_note": cfg["demo_target"]["label"] if target == "demo" else "Real DataCo late flag (actual > promised days)",
        "split": {k: {"n": int(len(v)), "from": str(v["order_ts"].min()), "to": str(v["order_ts"].max()),
                      "positive_rate": float(v[y].mean())} for k, v in parts.items()},
        "selection": cand.to_dict(orient="records"), "chosen": {"algorithm": algo, "class_weight": cw,
                                                                 "calibration": calib_report[algo]["chosen"],
                                                                 "threshold": thr},
        "calibration": calib_report, "test": test_tbl.to_dict(orient="index"),
        "test_slices": slices, "lift_vs_strongest_baseline": lift,
        "lift_95ci_paired_bootstrap": lift_ci,
    }
    name = "shipment_delay" if target == "real" else "shipment_delay_demo"
    bands = {k: (thr if v == "operating_threshold" else float(v)) for k, v in cfg["risk_bands"].items()}
    metrics["chosen"]["risk_bands"] = bands
    bundle = DelayModelBundle(name=name, version="", target=target, algorithm=algo, pipeline=pipe, calibrator=cal,
                              threshold=thr, bands=bands, categorical=cat, numeric=num,
                              reference=reference, metrics=metrics)
    return bundle, metrics


def paired_bootstrap(y: np.ndarray, p_model: np.ndarray, p_rule: np.ndarray, thr_model: float,
                     thr_rule: float, n: int = 300, seed: int = 42) -> dict:
    """95% interval of (model - rule) for accuracy, ROC-AUC and Brier, resampling test shipments."""
    from sklearn.metrics import roc_auc_score
    rng = np.random.default_rng(seed)
    d: dict = {"accuracy": [], "roc_auc": [], "brier": []}
    for _ in range(n):
        i = rng.integers(0, len(y), len(y))
        yy, pm, pr = y[i], p_model[i], p_rule[i]
        d["accuracy"].append(((pm >= thr_model) == yy).mean() - ((pr >= thr_rule) == yy).mean())
        d["roc_auc"].append(roc_auc_score(yy, pm) - roc_auc_score(yy, pr))
        d["brier"].append(((pm - yy) ** 2).mean() - ((pr - yy) ** 2).mean())
    return {k: [float(np.quantile(v, 0.025)), float(np.quantile(v, 0.975))] for k, v in d.items()}


def _numeric_reference(x: pd.Series) -> dict:
    """Decile edges of the training distribution and the training share in each bin (for PSI)."""
    v = x.astype(float).dropna().to_numpy()
    inner = np.unique(np.quantile(v, np.linspace(0.1, 0.9, 9)))
    shares = np.bincount(np.searchsorted(inner, v, side="right"), minlength=len(inner) + 1) / len(v)
    return {"edges": inner.tolist(), "shares": shares.round(6).tolist()}


def global_importance(bundle: DelayModelBundle, X: pd.DataFrame, n: int = 3000, seed: int = 42) -> pd.Series:
    sample = X.sample(min(n, len(X)), random_state=seed)
    return bundle.shap_values(sample).abs().mean().sort_values(ascending=False)
