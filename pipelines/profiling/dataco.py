"""DataCo-specific loading and profiling checks.

All numbers in the Phase 2 reports come from these functions run on the raw
file; nothing is typed by hand.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from pipelines.profiling import generic

ROOT = Path(__file__).resolve().parents[2]
RAW_FILE = ROOT / "data" / "raw" / "dataco" / "DataCoSupplyChainDataset.csv"
DICTIONARY = ROOT / "configs" / "dataco_dictionary.yaml"
DATE_FORMAT = "%m/%d/%Y %H:%M"


def load_dictionary(path: Path = DICTIONARY) -> list[dict]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))["columns"]


def load_raw(path: Path = RAW_FILE, dictionary: list[dict] | None = None) -> pd.DataFrame:
    """Read the CSV as published, strip header spaces, rename to snake_case, parse dates.

    Values are not otherwise changed: this is the profiling view of raw data.
    """
    dictionary = dictionary or load_dictionary()
    df = pd.read_csv(path, encoding="latin-1", low_memory=False)
    df.columns = [c.strip() for c in df.columns]
    mapping = {d["source"]: d["column"] for d in dictionary}
    unknown = set(df.columns) - set(mapping)
    missing = set(mapping) - set(df.columns)
    if unknown or missing:
        raise ValueError(f"schema drift: unexpected={sorted(unknown)} missing={sorted(missing)}")
    df = df.rename(columns=mapping)
    for col in ("order_date", "shipping_date"):
        df[col] = pd.to_datetime(df[col], format=DATE_FORMAT, errors="raise")
    return df


# --------------------------------------------------------------------------- checks

KEY_SETS = {
    "order_item_id": ["order_item_id"],
    "order_id+product_card_id": ["order_id", "product_card_id"],
    "order_id": ["order_id"],
}

FUNCTIONAL_DEPENDENCIES = [
    # (determinant, dependent, why it matters)
    ("order_id", "customer_id", "orders table: one customer per order"),
    ("order_id", "order_date", "orders table: one order timestamp"),
    ("order_id", "shipping_mode", "one shipment per order"),
    ("order_id", "days_for_shipping_real", "one shipment per order"),
    ("order_id", "late_delivery_risk", "lateness is an order/shipment property"),
    ("order_id", "delivery_status", "one shipment per order"),
    ("order_id", "order_country", "one destination per order"),
    ("order_id", "payment_type", "orders table attribute"),
    ("order_id", "order_status", "orders table attribute"),
    ("product_card_id", "product_name", "products table"),
    ("product_card_id", "product_price", "single list price, no price history"),
    ("product_card_id", "category_id", "product belongs to one category"),
    ("category_id", "department_id", "category nests in department"),
    ("category_id", "category_name", "category lookup"),
    ("category_name", "category_id", "category names unique?"),
    ("customer_id", "customer_segment", "customers table"),
    ("customer_id", "customer_city", "customers table"),
    ("order_region", "market", "region nests in market"),
    ("order_city", "order_country", "city names unique across countries?"),
    (["order_city", "order_country"], "order_region", "destination geography"),
    ("shipping_mode", "days_for_shipment_scheduled", "promise is set by mode"),
]

EQUALITIES = [
    ("customer_id", "order_customer_id", 0.0),
    ("product_card_id", "order_item_cardprod_id", 0.0),
    ("category_id", "product_category_id", 0.0),
    ("benefit_per_order", "order_profit_per_order", 0.0),
    ("sales_per_customer", "order_item_total", 0.01),
    ("order_item_product_price", "product_price", 0.0),
]

OUTLIER_COLUMNS = [
    "sales", "order_item_total", "order_item_discount", "order_item_discount_rate",
    "order_profit_per_order", "order_item_profit_ratio", "product_price",
    "order_item_quantity", "days_for_shipping_real",
]


def business_rules(df: pd.DataFrame) -> list[dict]:
    """Arithmetic and logical rules the data should satisfy. Each returns pass share."""
    real, sched = df["days_for_shipping_real"], df["days_for_shipment_scheduled"]
    elapsed_days = (df["shipping_date"] - df["order_date"]).dt.total_seconds() / 86400
    cancelled = df["delivery_status"].eq("Shipping canceled")
    same_day = df["shipping_mode"].eq("Same Day")
    late_rule = (real > sched).astype(int)
    rules = [
        ("sales = unit price x quantity",
         np.isclose(df["sales"], df["order_item_product_price"] * df["order_item_quantity"], atol=0.02)),
        ("order_item_total = sales - discount",
         np.isclose(df["order_item_total"], df["sales"] - df["order_item_discount"], atol=0.02)),
        # The published rate is rounded to 2 decimals (e.g. a true 0.055 is shown as 0.06).
        ("discount / sales = discount_rate (to 2 decimals)",
         (df["order_item_discount"] / df["sales"] - df["order_item_discount_rate"]).abs() <= 0.005 + 1e-4),
        ("profit ratio = profit / order_item_total",
         np.isclose(df["order_item_profit_ratio"],
                    (df["order_profit_per_order"] / df["order_item_total"].replace(0, np.nan)).round(2),
                    atol=0.011)),
        # Same Day orders always show exactly 12 hours elapsed, whatever days_real says,
        # so the timestamp rule is checked separately for Same Day and the other modes.
        ("shipping_date - order_date = days real (excluding Same Day)",
         (elapsed_days == real)[~same_day]),
        ("Same Day: shipping_date - order_date = 12 hours", np.isclose(elapsed_days[same_day], 0.5)),
        ("shipping_date >= order_date", df["shipping_date"] >= df["order_date"]),
        ("late flag = real > scheduled (all rows)", late_rule == df["late_delivery_risk"]),
        ("late flag = real > scheduled (non-cancelled rows)",
         (late_rule == df["late_delivery_risk"])[~cancelled]),
        ("late flag = 1 exactly when status is 'Late delivery'",
         df["delivery_status"].eq("Late delivery").astype(int) == df["late_delivery_risk"]),
        ("cancelled shipments have late flag 0", df.loc[cancelled, "late_delivery_risk"] == 0),
        ("quantity between 1 and 5", df["order_item_quantity"].between(1, 5)),
        ("discount rate between 0 and 1", df["order_item_discount_rate"].between(0, 1)),
        ("prices positive", df["product_price"] > 0),
    ]
    out = []
    for name, mask in rules:
        mask = pd.Series(np.asarray(mask), dtype=bool)
        out.append({"rule": name, "rows_checked": int(mask.size),
                    "pass_share": round(float(mask.mean()), 6), "failures": int((~mask).sum())})
    return out


def relationship_analysis(df: pd.DataFrame) -> dict:
    fds = [dict(generic.functional_dependency(df, d, t), why=w) for d, t, w in FUNCTIONAL_DEPENDENCIES]
    eqs = [generic.columns_equal(df, a, b, atol) for a, b, atol in EQUALITIES]
    items_per_order = df.groupby("order_id").size()
    orders_per_customer = df.groupby("customer_id")["order_id"].nunique()
    cat_names = df.groupby("category_name")["category_id"].unique()
    shared_names = {k: sorted(int(x) for x in v) for k, v in cat_names.items() if len(v) > 1}
    return {
        "functional_dependencies": fds,
        "column_equalities": eqs,
        "cardinality": {
            "orders": int(df["order_id"].nunique()),
            "order_items": int(len(df)),
            "customers": int(df["customer_id"].nunique()),
            "products": int(df["product_card_id"].nunique()),
            "categories": int(df["category_id"].nunique()),
            "departments": int(df["department_id"].nunique()),
            "markets": int(df["market"].nunique()),
            "order_regions": int(df["order_region"].nunique()),
            "order_countries": int(df["order_country"].nunique()),
            "order_cities": int(df[["order_city", "order_country"]].drop_duplicates().shape[0]),
            "customer_countries": sorted(df["customer_country"].dropna().unique().tolist()),
        },
        "items_per_order": _describe(items_per_order),
        "orders_per_customer": _describe(orders_per_customer),
        "category_names_shared_by_ids": shared_names,
        "products_per_department": df.groupby("department_name")["product_card_id"].nunique()
                                     .sort_values(ascending=False).to_dict(),
    }


def target_analysis(df: pd.DataFrame) -> dict:
    """How the late flag behaves; drives Phase 5 feasibility."""
    orders = df.drop_duplicates("order_id")
    by_mode = orders.groupby("shipping_mode").agg(
        orders=("order_id", "size"),
        late_rate=("late_delivery_risk", "mean"),
        scheduled_days=("days_for_shipment_scheduled", "first"),
        real_min=("days_for_shipping_real", "min"),
        real_max=("days_for_shipping_real", "max"),
    ).round(4)
    real_dist = pd.crosstab(orders["shipping_mode"], orders["days_for_shipping_real"])
    # How uniform is real-days within each mode? chi-square vs uniform over its support.
    from scipy.stats import chisquare
    uniformity = {}
    for mode, row in real_dist.iterrows():
        obs = row[row > 0].to_numpy()
        if len(obs) > 1:
            stat, p = chisquare(obs)
            uniformity[mode] = {"support": [int(c) for c in row[row > 0].index], "chi2": round(float(stat), 3),
                                "p_value": round(float(p), 4)}
        else:
            uniformity[mode] = {"support": [int(c) for c in row[row > 0].index], "chi2": None, "p_value": None}
    by_market = orders.groupby("market")["late_delivery_risk"].mean().round(4).to_dict()
    by_status = pd.crosstab(orders["delivery_status"], orders["late_delivery_risk"]).to_dict()
    # Late rate explained by shipping_mode alone: accuracy of predicting the per-mode majority class.
    majority = orders.groupby("shipping_mode")["late_delivery_risk"].transform(lambda s: int(s.mean() >= 0.5))
    return {
        "order_level_rows": int(len(orders)),
        "late_rate": round(float(orders["late_delivery_risk"].mean()), 4),
        "delivery_status_counts": orders["delivery_status"].value_counts().to_dict(),
        "by_shipping_mode": by_mode.reset_index().to_dict(orient="records"),
        "real_days_by_mode": {m: {int(k): int(v) for k, v in sorted(r.items()) if v} for m, r in real_dist.iterrows()},
        "real_days_uniformity_test": uniformity,
        "late_rate_by_market": by_market,
        "status_vs_flag": {str(k): {str(i): int(j) for i, j in v.items()} for k, v in by_status.items()},
        "accuracy_of_mode_only_rule": round(float((majority == orders["late_delivery_risk"]).mean()), 4),
    }


def temporal_analysis(df: pd.DataFrame) -> dict:
    orders = df.drop_duplicates("order_id")
    monthly = orders.set_index("order_date").resample("MS").agg(
        {"order_id": "size", "late_delivery_risk": "mean"}).rename(
        columns={"order_id": "orders", "late_delivery_risk": "late_rate"})
    items_monthly = df.set_index("order_date").resample("MS").agg(
        {"order_item_quantity": "sum", "product_card_id": "nunique", "market": "nunique"})
    monthly = monthly.join(items_monthly).rename(
        columns={"order_item_quantity": "units", "product_card_id": "active_products", "market": "active_markets"})
    # Structural break: first month where units sold fall below half the trailing 12-month median.
    rolling_med = monthly["units"].rolling(12, min_periods=6).median().shift(1)
    break_months = monthly.index[monthly["units"] < 0.5 * rolling_med]
    break_month = break_months[0] if len(break_months) else None
    regime = None
    if break_month is not None:
        before, after = df[df["order_date"] < break_month], df[df["order_date"] >= break_month]
        p_before, p_after = set(before["product_card_id"]), set(after["product_card_id"])
        regime = {
            "break_month": break_month.strftime("%Y-%m"),
            "orders_per_month_before_median": float(monthly.loc[monthly.index < break_month, "orders"].median()),
            "orders_per_month_after_median": float(monthly.loc[monthly.index >= break_month, "orders"].median()),
            "units_per_month_before_median": float(monthly.loc[monthly.index < break_month, "units"].median()),
            "units_per_month_after_median": float(monthly.loc[monthly.index >= break_month, "units"].median()),
            "items_per_order_after_mean": round(float(after.groupby("order_id").size().mean()), 4),
            "markets_before": sorted(before["market"].unique().tolist()),
            "markets_after": sorted(after["market"].unique().tolist()),
            "products_before": len(p_before),
            "products_after": len(p_after),
            "products_only_after": len(p_after - p_before),
            "products_only_before": len(p_before - p_after),
            "departments_only_after": sorted(set(after["department_name"].str.strip())
                                             - set(before["department_name"].str.strip())),
            "late_rate_before": round(float(before.drop_duplicates("order_id")["late_delivery_risk"].mean()), 4),
            "late_rate_after": round(float(after.drop_duplicates("order_id")["late_delivery_risk"].mean()), 4),
        }
    monthly.index = monthly.index.strftime("%Y-%m")
    return {
        "order_date_min": df["order_date"].min().isoformat(),
        "order_date_max": df["order_date"].max().isoformat(),
        "shipping_date_min": df["shipping_date"].min().isoformat(),
        "shipping_date_max": df["shipping_date"].max().isoformat(),
        "months": int(len(monthly)),
        "orders_sharing_a_timestamp": int(orders["order_date"].duplicated(keep=False).sum()),
        "months_with_one_market_only": int((monthly["active_markets"] == 1).sum()),
        "market_by_month": orders.groupby(orders["order_date"].dt.strftime("%Y-%m"))["market"]
                                 .agg(lambda s: s.value_counts().index[0]).to_dict(),
        "monthly": monthly.round(4).reset_index(names="month").to_dict(orient="records"),
        "regime_change": regime,
    }


def demand_analysis(df: pd.DataFrame) -> dict:
    """Is there enough history per series for forecasting (Module E)?"""
    weekly = (df.set_index("order_date").groupby("product_card_id")["order_item_quantity"]
                .resample("W-MON").sum())
    weeks_total = df["order_date"].dt.to_period("W-MON").nunique()
    per_product = df.groupby("product_card_id").agg(
        first=("order_date", "min"), last=("order_date", "max"), units=("order_item_quantity", "sum"))
    per_product["active_weeks"] = weekly.gt(0).groupby(level=0).sum()
    per_product["span_weeks"] = ((per_product["last"] - per_product["first"]).dt.days // 7) + 1
    per_product["zero_week_share"] = 1 - per_product["active_weeks"] / per_product["span_weeks"].clip(lower=1)
    units = per_product["units"].sort_values(ascending=False)
    top_share = units.cumsum() / units.sum()
    buckets = pd.cut(per_product["span_weeks"], [0, 13, 52, 104, 1000],
                     labels=["<=13 weeks", "14-52 weeks", "53-104 weeks", ">104 weeks"])
    return {
        "weeks_in_data": int(weeks_total),
        "products": int(len(per_product)),
        "products_by_history_length": buckets.value_counts().sort_index().astype(int).to_dict(),
        "products_for_80pct_units": int((top_share <= 0.80).sum() + 1),
        "median_zero_week_share": round(float(per_product["zero_week_share"].median()), 4),
        "weekly_units_per_product": _describe(weekly),
        "top10_products_by_units": [
            {"product_card_id": int(i), "units": int(u),
             "name": df.loc[df["product_card_id"] == i, "product_name"].iloc[0]}
            for i, u in units.head(10).items()
        ],
    }


def geography_analysis(df: pd.DataFrame) -> dict:
    orders = df.drop_duplicates("order_id")
    same_country = orders["customer_country"].replace({"EE. UU.": "Estados Unidos"}) == orders["order_country"]
    return {
        "customer_countries": orders["customer_country"].value_counts().to_dict(),
        "orders_destination_equals_customer_country_share": round(float(same_country.mean()), 4),
        "orders_by_market": orders["market"].value_counts().to_dict(),
        "latlon_ranges": {
            "lat_min": float(df["latitude"].min()), "lat_max": float(df["latitude"].max()),
            "lon_min": float(df["longitude"].min()), "lon_max": float(df["longitude"].max()),
        },
        "order_zipcode_present_by_market": orders.groupby("market")["order_zipcode"]
                                            .apply(lambda s: round(float(s.notna().mean()), 4)).to_dict(),
    }


def text_quality(df: pd.DataFrame) -> dict:
    """Whitespace and encoding problems in text columns."""
    out = {}
    for col in df.select_dtypes(include=["object", "string"]).columns:
        s = df[col].dropna().astype(str)
        trailing = int((s != s.str.strip()).sum())
        replacement = int(s.str.contains("�", regex=False).sum())
        if trailing or replacement:
            out[col] = {"values_with_outer_whitespace": trailing, "values_with_replacement_char": replacement}
    return out


def leakage_summary(dictionary: list[dict]) -> dict:
    by = {"yes": [], "no": [], "n/a": []}
    for d in dictionary:
        by[str(d["at_prediction"])].append(d["column"])
    return {"available_at_prediction": by["yes"], "post_outcome_or_unknown_at_prediction": by["no"],
            "not_applicable": by["n/a"]}


def _describe(s: pd.Series) -> dict:
    d = s.describe()
    return {k: round(float(v), 4) for k, v in d.items()}


def profile(df: pd.DataFrame, dictionary: list[dict]) -> dict:
    """Run every check and return one JSON-serialisable dict."""
    numeric = [c for c in OUTLIER_COLUMNS if c in df.columns]
    return {
        "dataset": "dataco",
        "rows": int(len(df)),
        "columns": int(df.shape[1]),
        "column_profile": generic.column_profile(df).to_dict(orient="records"),
        "missing": generic.missing_report(df).to_dict(orient="records"),
        "duplicates": generic.duplicate_report(df, KEY_SETS),
        "outliers_iqr": generic.iqr_outliers(df, numeric).round(4).to_dict(orient="records"),
        "business_rules": business_rules(df),
        "relationships": relationship_analysis(df),
        "target": target_analysis(df),
        "temporal": temporal_analysis(df),
        "demand": demand_analysis(df),
        "geography": geography_analysis(df),
        "text_quality": text_quality(df),
        "leakage": leakage_summary(dictionary),
    }
