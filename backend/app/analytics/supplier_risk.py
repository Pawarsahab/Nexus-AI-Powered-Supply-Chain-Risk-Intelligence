"""Supplier risk intelligence (Module C, FR-C-1 to FR-C-4, FR-C-6, FR-C-7).

Scores are computed "as of" a date from purchase orders whose outcome was known before that date:
received before it, or already past their expected date and still open (known to be late).
Nothing after the as-of date is read, so the backtest in ml/supplier_risk/backtest.py is honest.
All supplier data is synthetic (Phase 3); every score row says so in its components.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import yaml
from scipy import stats
from sqlalchemy import Engine, text

ROOT = Path(__file__).resolve().parents[3]
CONFIG_PATH = ROOT / "configs" / "supplier_risk.yaml"


def load_config(path: Path = CONFIG_PATH) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


# ------------------------------------------------------------------ data

def load_inputs(engine: Engine) -> dict[str, pd.DataFrame]:
    with engine.connect() as conn:
        po = pd.read_sql(text("""
            SELECT po.po_id, po.supplier_id, po.product_id, po.qty, po.unit_price::float AS unit_price,
                   po.order_date, po.expected_date, po.received_date, po.received_qty, po.defect_qty, po.status
            FROM core.purchase_orders po ORDER BY po.po_id"""), conn)
        sup = pd.read_sql(text("""
            SELECT s.supplier_id, s.code, s.name, s.country, s.region, s.tier, d.name AS department
            FROM core.suppliers s JOIN core.departments d USING (department_id) ORDER BY s.supplier_id"""), conn)
        sp = pd.read_sql(text("""
            SELECT sp.supplier_id, sp.product_id, sp.unit_cost::float AS unit_cost, sp.lead_time_days, sp.moq,
                   sp.capacity_per_month, sp.is_primary,
                   count(*) OVER (PARTITION BY sp.product_id) AS suppliers_for_product
            FROM core.supplier_products sp"""), conn)
    for c in ("order_date", "expected_date", "received_date"):
        po[c] = pd.to_datetime(po[c])
    return {"po": po, "suppliers": sup, "supplier_products": sp}


# ------------------------------------------------------------------ KPIs (FR-C-1)

def _goodness(x, worst, best):
    return np.clip((x - worst) / (best - worst), 0, 1)


def _shrink(total, n, prior, k):
    return (total + k * prior) / (n + k)


def kpis_as_of(inp: dict, as_of: pd.Timestamp, cfg: dict) -> pd.DataFrame:
    po, sup, sp = inp["po"], inp["suppliers"], inp["supplier_products"]
    start = as_of - pd.DateOffset(months=cfg["window_months"])
    k = cfg["shrinkage_pseudo_count"]
    dis = cfg["disruption"]

    received = po[(po["received_date"] < as_of) & (po["received_date"] >= start)].copy()
    overdue = po[(po["expected_date"] < as_of) & (po["expected_date"] >= start)
                 & (po["received_date"].isna() | (po["received_date"] >= as_of))].copy()
    received["late"] = (received["received_date"] > received["expected_date"]).astype(int)
    received["delay"] = (received["received_date"] - received["expected_date"]).dt.days.clip(lower=0)
    received["fill"] = received["received_qty"] / received["qty"]
    received["defect"] = received["defect_qty"] / received["received_qty"].where(received["received_qty"] > 0)
    overdue["late"] = 1
    overdue["delay"] = (as_of - overdue["expected_date"]).dt.days
    known = pd.concat([received[["supplier_id", "late", "delay"]].assign(fill=received["fill"]),
                       overdue[["supplier_id", "late", "delay"]].assign(fill=np.nan)], ignore_index=True)
    known["disruption"] = ((known["delay"] >= dis["delay_days_at_least"])
                           | (known["fill"] < dis["fill_rate_below"])).astype(int)

    ordered = po[(po["order_date"] < as_of) & (po["order_date"] >= start)].copy()
    ordered["spend"] = ordered["qty"] * ordered["unit_price"]
    ordered["lead"] = (ordered["expected_date"] - ordered["order_date"]).dt.days
    cv = (ordered.groupby(["supplier_id", "product_id"])["unit_price"].agg(["std", "mean", "count"])
          .query("count >= 2"))
    cv = (cv["std"] / cv["mean"]).groupby(level=0).agg(["sum", "count"]).rename(columns={"sum": "cv_sum", "count": "cv_n"})

    g = known.groupby("supplier_id").agg(known_pos=("late", "size"), late=("late", "sum"),
                                         disruptions=("disruption", "sum"))
    gl = known[known["late"] == 1].groupby("supplier_id")["delay"].agg(delay_sum="sum", late_n="size")
    gr = received.groupby("supplier_id").agg(received_pos=("fill", "size"), fill_sum=("fill", "sum"),
                                             defect_sum=("defect", "sum"), defect_n=("defect", "count"),
                                             units_received=("received_qty", "sum"))
    go = ordered.groupby("supplier_id").agg(pos_ordered=("po_id", "size"), spend=("spend", "sum"),
                                            lead_time_days=("lead", "mean"),
                                            cancelled=("status", lambda s: int((s == "cancelled").sum())))
    df = sup.set_index("supplier_id").join([g, gl, gr, go, cv]).reset_index()
    for c in ("known_pos", "late", "disruptions", "delay_sum", "late_n", "received_pos", "fill_sum", "defect_sum",
              "defect_n", "pos_ordered", "spend", "cancelled", "cv_sum", "cv_n", "units_received"):
        df[c] = df[c].fillna(0)

    # priors: pooled over all suppliers in the same window
    pr_otd = 1 - known["late"].mean() if len(known) else 0.85
    pr_delay = known.loc[known["late"] == 1, "delay"].mean() if (known["late"] == 1).any() else 3.0
    pr_fill = received["fill"].mean() if len(received) else 0.98
    pr_def = received["defect"].mean() if received["defect"].notna().any() else 0.02
    pr_cv = (cv["cv_sum"].sum() / cv["cv_n"].sum()) if len(cv) and cv["cv_n"].sum() else 0.03
    pr_dis = known["disruption"].mean() if len(known) else 0.05

    df["otd_raw"] = np.where(df["known_pos"] > 0, 1 - df["late"] / df["known_pos"].replace(0, np.nan), np.nan)
    df["otd"] = _shrink(df["known_pos"] - df["late"], df["known_pos"], pr_otd, k)
    df["delay_frequency"] = 1 - df["otd"]
    df["mean_delay_days"] = _shrink(df["delay_sum"], df["late_n"], pr_delay, k)
    df["fill_rate"] = _shrink(df["fill_sum"], df["received_pos"], pr_fill, k)
    df["defect_rate"] = _shrink(df["defect_sum"], df["defect_n"], pr_def, k)
    df["price_cv"] = _shrink(df["cv_sum"], df["cv_n"], pr_cv, k)
    df["disruption_rate"] = _shrink(df["disruptions"], df["known_pos"], pr_dis, k)
    df["cancellation_rate"] = np.where(df["pos_ordered"] > 0, df["cancelled"] / df["pos_ordered"].replace(0, np.nan), 0.0)

    dept_spend = df.groupby("department")["spend"].transform("sum")
    df["spend_share"] = np.where(dept_spend > 0, df["spend"] / dept_spend.replace(0, np.nan), 0.0)
    country_spend = df.groupby(["department", "country"])["spend"].transform("sum")
    df["country_share"] = np.where(dept_spend > 0, country_spend / dept_spend.replace(0, np.nan), 0.0)
    ss = sp.groupby("supplier_id").agg(products=("product_id", "size"),
                                       sole_source_products=("suppliers_for_product", lambda s: int((s == 1).sum())),
                                       contract_lead_time=("lead_time_days", "mean"))
    df = df.merge(ss, on="supplier_id", how="left")
    df["sole_source_share"] = df["sole_source_products"] / df["products"]
    df["lead_time_days"] = df["lead_time_days"].fillna(df["contract_lead_time"])
    df["as_of_date"] = as_of
    return df


# ------------------------------------------------------------------ scores (FR-C-2, FR-C-3)

def score(df: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    rel = cfg["reliability"]
    total_w = sum(v["weight"] for v in rel.values())
    good = pd.DataFrame({k: _goodness(df[k], v["worst"], v["best"]) for k, v in rel.items()})
    df = df.copy()
    df["reliability_score"] = (100 * sum(good[k] * v["weight"] for k, v in rel.items()) / total_w).round(2)
    r = cfg["risk"]
    dep = r["dependency"]
    df["dependency_score"] = (100 * np.maximum(np.clip(df["spend_share"] / dep["spend_share_full_at"], 0, 1),
                                                np.clip(df["sole_source_share"] / dep["sole_source_full_at"], 0, 1))).round(2)
    ex = r["exposure"]
    df["exposure_score"] = (100 * (np.clip(df["lead_time_days"] / ex["lead_time_days_full_at"], 0, 1)
                                   + np.clip(df["country_share"] / ex["country_share_full_at"], 0, 1)) / 2).round(2)
    w = r["weights"]
    df["risk_score"] = ((w["unreliability"] * (100 - df["reliability_score"]) + w["dependency"] * df["dependency_score"]
                         + w["exposure"] * df["exposure_score"]) / sum(w.values())).round(2)
    cats = r["categories"]
    df["risk_category"] = np.select([df["risk_score"] >= cats["critical"], df["risk_score"] >= cats["high"],
                                     df["risk_score"] >= cats["medium"]], ["critical", "high", "medium"], "low")
    for k in rel:
        df[f"goodness_{k}"] = good[k].round(4)
    return df


# ------------------------------------------------------------------ deterioration (FR-C-4)

def deterioration(inp: dict, as_of: pd.Timestamp, cfg: dict) -> pd.DataFrame:
    """One-sided two-proportion z-test: is recent OTD lower than in the prior window?"""
    d = cfg["deterioration"]
    po = inp["po"]
    rec_start = as_of - pd.DateOffset(months=d["recent_months"])
    pri_start = rec_start - pd.DateOffset(months=d["prior_months"])
    # outcome date = received date, or expected date for POs still open after it (known late)
    out_date = po["received_date"].where(po["received_date"] < as_of, po["expected_date"])
    known = (po["received_date"] < as_of) | (po["expected_date"] < as_of)
    late = (po["received_date"].isna() | (po["received_date"] >= as_of) | (po["received_date"] > po["expected_date"]))
    x = pd.DataFrame({"supplier_id": po["supplier_id"], "date": out_date, "late": late.astype(int)})[known]
    rec = x[(x["date"] >= rec_start) & (x["date"] < as_of)].groupby("supplier_id")["late"].agg(["sum", "count"])
    pri = x[(x["date"] >= pri_start) & (x["date"] < rec_start)].groupby("supplier_id")["late"].agg(["sum", "count"])
    t = rec.merge(pri, left_index=True, right_index=True, suffixes=("_recent", "_prior"), how="inner")
    t = t[(t["count_recent"] >= d["min_recent_pos"]) & (t["count_prior"] >= d["min_prior_pos"])]
    otd_r = 1 - t["sum_recent"] / t["count_recent"]
    otd_p = 1 - t["sum_prior"] / t["count_prior"]
    pool = 1 - (t["sum_recent"] + t["sum_prior"]) / (t["count_recent"] + t["count_prior"])
    se = np.sqrt(pool * (1 - pool) * (1 / t["count_recent"] + 1 / t["count_prior"]))
    z = (otd_r - otd_p) / se.replace(0, np.nan)
    p = pd.Series(stats.norm.cdf(z), index=t.index).fillna(1.0)
    out = pd.DataFrame({"recent_otd": otd_r.round(4), "prior_otd": otd_p.round(4), "recent_pos": t["count_recent"],
                        "prior_pos": t["count_prior"], "z": z.round(3), "p_value": p.round(5)})
    out["deteriorating"] = (out["p_value"] < d["alpha"]) & ((out["prior_otd"] - out["recent_otd"]) >= d["min_drop"])
    return out.reset_index()


# ------------------------------------------------------------------ all dates

def as_of_dates(cfg: dict) -> list[pd.Timestamp]:
    return list(pd.date_range(cfg["as_of"]["first"], cfg["as_of"]["last"], freq="MS"))


def compute_history(inp: dict, cfg: dict) -> pd.DataFrame:
    frames = []
    for d in as_of_dates(cfg):
        k = kpis_as_of(inp, d, cfg)
        k = k[k["known_pos"] + k["pos_ordered"] >= cfg["min_received_for_score"]]
        s = score(k, cfg)
        det = deterioration(inp, d, cfg)
        s = s.merge(det, on="supplier_id", how="left")
        s["deteriorating"] = s["deteriorating"].fillna(False).astype(bool)
        frames.append(s)
    return pd.concat(frames, ignore_index=True)


COMPONENT_COLS = ["known_pos", "received_pos", "pos_ordered", "otd", "otd_raw", "delay_frequency", "mean_delay_days",
                  "fill_rate", "defect_rate", "cancellation_rate", "price_cv", "spend", "spend_share",
                  "sole_source_share", "lead_time_days", "country_share", "disruptions", "disruption_rate",
                  "dependency_score", "exposure_score", "recent_otd", "prior_otd", "p_value", "deteriorating"]


def store(engine: Engine, hist: pd.DataFrame, cfg: dict, labels: dict) -> int:
    """Write scores to analytics.supplier_risk_scores (replaces rows of this method version)."""
    rows = []
    for r in hist.itertuples(index=False):
        comp = {c: _plain(getattr(r, c)) for c in COMPONENT_COLS}
        comp["goodness"] = {k: _plain(getattr(r, f"goodness_{k}")) for k in cfg["reliability"]}
        comp["score_label"] = labels          # FR-C-8: 'backtested' or 'heuristic' per score
        comp["confidence"] = "low" if r.known_pos < cfg["deterioration"]["min_recent_pos"] else "normal"
        comp["data_origin"] = "synthetic"
        rows.append({"s": int(r.supplier_id), "d": r.as_of_date.date(), "rel": float(r.reliability_score),
                     "risk": float(r.risk_score), "cat": r.risk_category, "c": json.dumps(comp),
                     "v": cfg["method_version"]})
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM analytics.supplier_risk_scores WHERE method_version = :v"),
                     {"v": cfg["method_version"]})
        conn.execute(text("""INSERT INTO analytics.supplier_risk_scores
                             (supplier_id, as_of_date, reliability_score, risk_score, risk_category, components, method_version)
                             VALUES (:s, :d, :rel, :risk, :cat, CAST(:c AS jsonb), :v)"""), rows)
    return len(rows)


def _plain(v):
    if isinstance(v, (np.bool_, bool)):
        return bool(v)
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (np.floating, float)):
        return None if np.isnan(v) else round(float(v), 5)
    return v


# ------------------------------------------------------------------ queries for the API (FR-C-6, FR-C-7)

def latest_scores(engine: Engine, method_version: str = "srs-1.0") -> pd.DataFrame:
    with engine.connect() as conn:
        return pd.read_sql(text("""
            SELECT DISTINCT ON (r.supplier_id) r.supplier_id, s.code, s.name, s.country, d.name AS department,
                   r.as_of_date, r.reliability_score, r.risk_score, r.risk_category, r.components
            FROM analytics.supplier_risk_scores r JOIN core.suppliers s USING (supplier_id)
            JOIN core.departments d ON d.department_id = s.department_id
            WHERE r.method_version = :v ORDER BY r.supplier_id, r.as_of_date DESC"""), conn, params={"v": method_version})


def compare_suppliers(engine: Engine, supplier_ids: list[int], method_version: str = "srs-1.0") -> pd.DataFrame:
    """FR-C-6: up to 4 suppliers side by side (latest scores and KPIs)."""
    if not 1 <= len(supplier_ids) <= 4:
        raise ValueError("compare between 1 and 4 suppliers")
    s = latest_scores(engine, method_version)
    s = s[s["supplier_id"].isin(supplier_ids)]
    kp = pd.json_normalize(s["components"].tolist())[["otd", "mean_delay_days", "fill_rate", "defect_rate", "price_cv",
                                                     "spend_share", "sole_source_share", "lead_time_days",
                                                     "disruptions", "deteriorating", "confidence",
                                                     "score_label.reliability", "score_label.risk"]]
    out = pd.concat([s.drop(columns=["components"]).reset_index(drop=True), kp.reset_index(drop=True)], axis=1)
    return out.set_index("code").T


def alternatives(engine: Engine, product_id: int, method_version: str = "srs-1.0") -> pd.DataFrame:
    """FR-C-7: suppliers of a product ranked by risk, then cost, then lead time, with capacity."""
    with engine.connect() as conn:
        sp = pd.read_sql(text("""
            SELECT sp.supplier_id, s.code, s.country, sp.is_primary, sp.unit_cost::float AS unit_cost,
                   sp.lead_time_days, sp.moq, sp.capacity_per_month
            FROM core.supplier_products sp JOIN core.suppliers s USING (supplier_id)
            WHERE sp.product_id = :p"""), conn, params={"p": product_id})
    s = latest_scores(engine, method_version)[["supplier_id", "risk_score", "risk_category", "reliability_score"]]
    out = sp.merge(s, on="supplier_id", how="left")
    return out.sort_values(["risk_score", "unit_cost", "lead_time_days"]).reset_index(drop=True)
