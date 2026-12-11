"""Does the supplier risk score still rank suppliers by what happens next? Rank correlation between the stored
monthly score and the late rate of purchase orders due in the following three months (synthetic orders)."""

from __future__ import annotations

import pandas as pd
from scipy import stats

from ml.supplier_risk.backtest import realised_late_rate


def run(scores: pd.DataFrame, po: pd.DataFrame, cfg: dict, horizon_months: int = 3, min_pos: int = 3) -> list[dict]:
    """`scores`: supplier_id, as_of_date, risk_score, reliability_score. Dates whose future is not complete are skipped."""
    last = po["expected_date"].max() + pd.Timedelta(days=1)
    rows = []
    for t in sorted(pd.to_datetime(scores["as_of_date"]).unique()):
        t = pd.Timestamp(t)
        end = t + pd.DateOffset(months=horizon_months)
        if end > last:
            continue
        fut = realised_late_rate(po, t, horizon_months)
        fut = fut[fut["future_pos"] >= min_pos].assign(rate=lambda d: d["future_late"] / d["future_pos"])
        x = scores[pd.to_datetime(scores["as_of_date"]) == t].merge(fut, on="supplier_id")
        if len(x) < 10 or x["rate"].nunique() < 2:
            rows.append({"period_start": t.date(), "period_end": end.date(), "n": len(x), "status": "insufficient_data",
                         "reasons": ["too few suppliers with orders"], "metrics": {}})
            continue
        rho = float(stats.spearmanr(x["risk_score"], x["rate"]).statistic)
        rel = float(stats.spearmanr(100 - x["reliability_score"], x["rate"]).statistic)
        weak = rho < cfg["min_spearman"]
        rows.append({"period_start": t.date(), "period_end": end.date(), "n": len(x),
                     "status": "act" if weak else "ok",
                     "reasons": [f"rank correlation {rho:.2f} is below {cfg['min_spearman']}"] if weak else [],
                     "metrics": {"spearman_risk": round(rho, 4), "spearman_unreliability": round(rel, 4),
                                 "mean_late_rate": round(float(x["rate"].mean()), 4)}})
    return rows
