"""Model definitions and the deployable bundle (pipeline + calibrator + threshold + explainer)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd
import shap
from lightgbm import LGBMClassifier
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, OrdinalEncoder, StandardScaler

from ml.shipment_delay.interventions import recommend

MODEL_NAMES = ("logistic_regression", "random_forest", "lightgbm")


def build_pipeline(name: str, cat: list[str], num: list[str], params: dict, class_weight, seed: int) -> Pipeline:
    if name == "logistic_regression":
        pre = ColumnTransformer([
            ("cat", OneHotEncoder(handle_unknown="ignore", min_frequency=20), cat),
            ("num", Pipeline([("imp", SimpleImputer(strategy="median", add_indicator=True)),
                              ("sc", StandardScaler())]), num)])
        clf = LogisticRegression(class_weight=class_weight, random_state=seed, **params)
    else:
        pre = ColumnTransformer([
            ("cat", OrdinalEncoder(handle_unknown="use_encoded_value", unknown_value=-1,
                                   encoded_missing_value=-1), cat),
            ("num", "passthrough", num)])
        if name == "random_forest":
            clf = RandomForestClassifier(class_weight=class_weight, random_state=seed, **params)
        elif name == "lightgbm":
            clf = LGBMClassifier(class_weight=class_weight, random_state=seed, **params)
        else:
            raise ValueError(name)
    return Pipeline([("pre", pre), ("clf", clf)], memory=None).set_output(transform="default")


class Calibrator:
    """Identity, Platt (sigmoid) or isotonic mapping of raw scores, fitted on calibration data."""

    def __init__(self, method: str):
        self.method = method
        self.model: Any = None

    def fit(self, p: np.ndarray, y: np.ndarray) -> Calibrator:
        if self.method == "isotonic":
            self.model = IsotonicRegression(out_of_bounds="clip", y_min=0, y_max=1).fit(p, y)
        elif self.method == "sigmoid":
            z = np.log(np.clip(p, 1e-6, 1 - 1e-6) / (1 - np.clip(p, 1e-6, 1 - 1e-6))).reshape(-1, 1)
            self.model = LogisticRegression(C=1e6, max_iter=1000).fit(z, y)
        return self

    def transform(self, p: np.ndarray) -> np.ndarray:
        if self.method == "isotonic":
            return self.model.predict(p)
        if self.method == "sigmoid":
            z = np.log(np.clip(p, 1e-6, 1 - 1e-6) / (1 - np.clip(p, 1e-6, 1 - 1e-6))).reshape(-1, 1)
            return self.model.predict_proba(z)[:, 1]
        return p


def risk_band(p: float, bands: dict) -> str:
    if p >= bands["critical"]:
        return "critical"
    if p >= bands["high"]:
        return "high"
    if p >= bands["medium"]:
        return "medium"
    return "low"


@dataclass
class DelayModelBundle:
    name: str                      # registry name: shipment_delay or shipment_delay_demo
    version: str
    target: str                    # real | demo
    algorithm: str
    pipeline: Pipeline
    calibrator: Calibrator
    threshold: float
    bands: dict
    categorical: list[str]
    numeric: list[str]
    reference: dict = field(default_factory=dict)   # training feature distribution for drift checks
    metrics: dict = field(default_factory=dict)
    _explainer: Any = field(default=None, repr=False)

    @property
    def features(self) -> list[str]:
        return self.categorical + self.numeric

    def predict_proba(self, X: pd.DataFrame) -> np.ndarray:
        raw = self.pipeline.predict_proba(X[self.features])[:, 1]
        return np.clip(self.calibrator.transform(raw), 0, 1)

    # ---------------------------------------------------------------- explanations
    def _feature_names_out(self) -> list[str]:
        return list(self.pipeline.named_steps["pre"].get_feature_names_out())

    def shap_values(self, X: pd.DataFrame, Z: Any = None) -> pd.DataFrame:
        """SHAP values on the raw-score scale, summed back to the original feature names. Z: X already transformed."""
        pre, clf = self.pipeline.named_steps["pre"], self.pipeline.named_steps["clf"]
        Z = pre.transform(X[self.features]) if Z is None else Z
        Z = Z.toarray() if hasattr(Z, "toarray") else np.asarray(Z, dtype=float)
        if self._explainer is None:
            if self.algorithm == "logistic_regression":
                bg = np.asarray(self.reference["background"], dtype=float)
                self._explainer = shap.LinearExplainer(clf, bg)
            else:
                self._explainer = shap.TreeExplainer(clf)
        sv = self._explainer.shap_values(Z)
        if isinstance(sv, list):
            sv = sv[1]
        sv = np.asarray(sv)
        if sv.ndim == 3:
            sv = sv[:, :, 1]
        names = self._feature_names_out()
        total, pos = np.zeros((len(X), len(self.features))), {f: k for k, f in enumerate(self.features)}
        for j, n in enumerate(names):
            orig = n.split("__", 1)[1]
            base = next((f for f in self.features if orig == f or orig.startswith(f + "_") or
                         orig == f"missingindicator_{f}"), None)
            if base is not None:
                total[:, pos[base]] += sv[:, j]
        return pd.DataFrame(total, index=X.index, columns=self.features)

    def score(self, X: pd.DataFrame, top_k: int = 5) -> pd.DataFrame:
        """FR-B-7: probability, class, band, top-k SHAP drivers and a recommended intervention."""
        Z = self.pipeline[:-1].transform(X[self.features])          # once, for the probability and the explanation
        p = np.clip(self.calibrator.transform(self.pipeline[-1].predict_proba(Z)[:, 1]), 0, 1)
        sv = self.shap_values(X, Z)
        rows = []
        for i, (idx, r) in enumerate(X.iterrows()):
            contrib = sv.loc[idx].sort_values(key=np.abs, ascending=False).head(top_k)
            top = [{"feature": f, "value": _plain(r[f]), "contribution": round(float(c), 4)} for f, c in contrib.items()]
            band = risk_band(float(p[i]), self.bands)
            rows.append({"shipment_id": int(r["shipment_id"]) if "shipment_id" in r else None,
                         "probability": round(float(p[i]), 5), "predicted_class": int(p[i] >= self.threshold),
                         "risk_band": band, "top_features": top,
                         "intervention": recommend(r.to_dict(), band, top)})
        return pd.DataFrame(rows, index=X.index)


def _plain(v):
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (np.floating, float)):
        return None if np.isnan(v) else round(float(v), 4)
    return v
