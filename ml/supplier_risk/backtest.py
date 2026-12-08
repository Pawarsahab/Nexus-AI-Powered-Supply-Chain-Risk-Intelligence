"""Supplier risk backtest (FR-C-5, FR-C-8) and deterioration-detection check (FR-C-4).

At each as-of date t the score uses only information known before t. It is compared with what
happened next: the late rate of purchase orders due in [t, t + horizon). Spearman rank correlation
is computed at every date; summary statistics use non-overlapping horizons only.

The generator's hidden parameters (synthetic_truth) are read here, and only here, as a reference:
how well could any score do if it knew each supplier's true late probability?
"""

from __future__ import annotations

import numpy as np
import pandas as pd
from scipy import stats
from sqlalchemy import Engine, text


def realised_late_rate(po: pd.DataFrame, t: pd.Timestamp, months: int) -> pd.DataFrame:
    end = t + pd.DateOffset(months=months)
    due = po[(po["expected_date"] >= t) & (po["expected_date"] < end)]
    late = due["received_date"].isna() | (due["received_date"] >= end) | (due["received_date"] > due["expected_date"])
    return (due.assign(late=late.astype(int)).groupby("supplier_id")["late"].agg(["sum", "count"])
            .rename(columns={"sum": "future_late", "count": "future_pos"}).reset_index())


def truth(engine: Engine) -> pd.DataFrame:
    with engine.connect() as conn:
        t = pd.read_sql(text("""SELECT supplier_id, late_prob::float AS late_prob, deterioration_start,
                                       deterioration_end, deterioration_factor::float AS deterioration_factor
                                FROM synthetic_truth.supplier_profiles"""), conn)
    for c in ("deterioration_start", "deterioration_end"):
        t[c] = pd.to_datetime(t[c])
    return t


def _true_late_prob(tr: pd.DataFrame, t: pd.Timestamp, months: int) -> pd.Series:
    """Mean effective late probability over the horizon (deterioration factor applied by day)."""
    days = pd.date_range(t, t + pd.DateOffset(months=months) - pd.Timedelta(days=1), freq="D")
    out = {}
    for r in tr.itertuples():
        f = np.ones(len(days))
        if pd.notna(r.deterioration_start):
            f[(days >= r.deterioration_start) & (days <= r.deterioration_end)] = r.deterioration_factor
        out[r.supplier_id] = float(np.mean(np.minimum(r.late_prob * f, 0.95)))
    return pd.Series(out, name="true_late_prob")


def run(hist: pd.DataFrame, po: pd.DataFrame, tr: pd.DataFrame, cfg: dict) -> dict:
    b = cfg["backtest"]
    rows, pooled = [], []
    dates = sorted(hist["as_of_date"].unique())
    for t in dates:
        t = pd.Timestamp(t)
        fut = realised_late_rate(po, t, b["horizon_months"])
        fut = fut[fut["future_pos"] >= b["min_future_pos"]]
        if t + pd.DateOffset(months=b["horizon_months"]) > po["expected_date"].max() + pd.Timedelta(days=1):
            continue                                             # horizon not fully observed
        h = hist[hist["as_of_date"] == t].merge(fut, on="supplier_id")
        if len(h) < 8:
            continue
        h["future_rate"] = h["future_late"] / h["future_pos"]
        h["prev_late_rate_raw"] = 1 - h["otd_raw"]
        h = h.merge(_true_late_prob(tr, t, b["horizon_months"]), left_on="supplier_id", right_index=True)
        rec = {"as_of_date": t, "suppliers": len(h)}
        for name, col in [("risk_score", "risk_score"), ("unreliability", "reliability_score"),
                          ("naive_prev_late_rate", "prev_late_rate_raw"), ("hidden_true_late_prob", "true_late_prob")]:
            x = -h[col] if col == "reliability_score" else h[col]
            ok = x.notna()
            rec[name] = float(stats.spearmanr(x[ok], h.loc[ok, "future_rate"]).statistic) if ok.sum() >= 8 else np.nan
        rows.append(rec)
        pooled.append(h[["as_of_date", "supplier_id", "risk_score", "reliability_score", "future_rate", "future_pos"]])
    per_date = pd.DataFrame(rows)
    first = per_date["as_of_date"].min()
    step = per_date[((per_date["as_of_date"].dt.year - first.year) * 12
                     + per_date["as_of_date"].dt.month - first.month) % b["step_months"] == 0]
    summary = {}
    for name in ("risk_score", "unreliability", "naive_prev_late_rate", "hidden_true_late_prob"):
        v = step[name].dropna()
        tt = stats.ttest_1samp(v, 0.0) if len(v) >= 3 else None
        summary[name] = {"mean_spearman": round(float(v.mean()), 4), "median": round(float(v.median()), 4),
                         "share_positive": round(float((v > 0).mean()), 4), "dates": int(len(v)),
                         "p_value_mean_gt_0": (float(tt.pvalue / 2) if tt is not None and tt.statistic > 0 else 1.0)}
    rule = cfg["label_rule"]

    def label_for(key: str) -> str:
        s = summary[key]
        return "backtested" if (s["mean_spearman"] >= rule["min_mean_spearman"]
                                and s["p_value_mean_gt_0"] <= rule["max_p_value"]) else "heuristic"

    labels = {"reliability": label_for("unreliability"), "risk": label_for("risk_score")}
    return {"per_date": per_date, "summary": summary, "labels": labels,
            "pooled": pd.concat(pooled, ignore_index=True) if pooled else pd.DataFrame()}


def tier_check(pooled: pd.DataFrame, hist: pd.DataFrame) -> pd.DataFrame:
    """Realised next-horizon late rate by risk category (pooled over dates, PO-weighted)."""
    m = pooled.merge(hist[["as_of_date", "supplier_id", "risk_category"]], on=["as_of_date", "supplier_id"])
    m["future_late"] = m["future_rate"] * m["future_pos"]
    g = m.groupby("risk_category").agg(supplier_dates=("supplier_id", "size"), future_pos=("future_pos", "sum"),
                                       future_late=("future_late", "sum"))
    g["realised_late_rate"] = (g["future_late"] / g["future_pos"]).round(4)
    order = ["low", "medium", "high", "critical"]
    return g.reindex([o for o in order if o in g.index]).drop(columns=["future_late"])


def deterioration_check(hist: pd.DataFrame, tr: pd.DataFrame, grace_months: int = 3) -> dict:
    """Compare deterioration flags with the generator's hidden deterioration windows."""
    flags = hist[hist["deteriorating"]][["supplier_id", "as_of_date"]]
    tested = hist[hist["p_value"].notna()][["supplier_id", "as_of_date"]]
    det = tr[tr["deterioration_start"].notna()]
    episodes = []
    true_pos = set()
    for r in det.itertuples():
        lo, hi = r.deterioration_start, r.deterioration_end + pd.DateOffset(months=grace_months)
        f = flags[(flags["supplier_id"] == r.supplier_id) & (flags["as_of_date"] >= lo) & (flags["as_of_date"] <= hi)]
        n_tested = int(((tested["supplier_id"] == r.supplier_id) & (tested["as_of_date"] >= lo)
                        & (tested["as_of_date"] <= hi)).sum())
        first = f["as_of_date"].min() if len(f) else None
        episodes.append({"supplier_id": int(r.supplier_id), "start": r.deterioration_start.date(),
                         "end": r.deterioration_end.date(), "factor": r.deterioration_factor,
                         "dates_testable": n_tested, "detected": first is not None,
                         "first_flag": first.date() if first is not None else None,
                         "days_to_detect": int((first - r.deterioration_start).days) if first is not None else None})
        true_pos |= {(r.supplier_id, d) for d in f["as_of_date"]}
    false_flags = [(s, d) for s, d in flags.itertuples(index=False) if (s, d) not in true_pos]
    neg_tests = len(tested) - sum(1 for s, d in tested.itertuples(index=False) if any(
        (s == r.supplier_id) and (r.deterioration_start <= d <= r.deterioration_end + pd.DateOffset(months=grace_months))
        for r in det.itertuples()))
    return {"episodes": episodes, "flags": int(len(flags)), "false_flags": len(false_flags),
            "tests_outside_episodes": int(neg_tests),
            "false_flag_rate": round(len(false_flags) / neg_tests, 4) if neg_tests else None}
