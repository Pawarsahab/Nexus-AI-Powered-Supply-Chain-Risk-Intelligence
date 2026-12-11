"""Dataset-agnostic profiling functions.

Every function takes a pandas DataFrame and returns plain Python / pandas
objects, so results can be serialised to JSON and asserted in tests.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd


def column_profile(df: pd.DataFrame) -> pd.DataFrame:
    """One row per column: dtype, nulls, distinct values, min/max, top value."""
    rows = []
    n = len(df)
    for col in df.columns:
        s = df[col]
        non_null = s.dropna()
        top = non_null.mode().iloc[0] if not non_null.empty else None
        top_share = float((non_null == top).mean()) if top is not None else None
        is_num = pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s)
        is_dt = pd.api.types.is_datetime64_any_dtype(s)
        rows.append(
            {
                "column": col,
                "dtype": str(s.dtype),
                "null_count": int(s.isna().sum()),
                "null_pct": round(100 * s.isna().mean(), 3) if n else 0.0,
                "distinct": int(s.nunique(dropna=True)),
                "min": _scalar(non_null.min()) if (is_num or is_dt) and not non_null.empty else None,
                "max": _scalar(non_null.max()) if (is_num or is_dt) and not non_null.empty else None,
                "mean": round(float(non_null.mean()), 4) if is_num and not non_null.empty else None,
                "top_value": _scalar(top),
                "top_share": round(top_share, 4) if top_share is not None else None,
            }
        )
    return pd.DataFrame(rows)


def missing_report(df: pd.DataFrame) -> pd.DataFrame:
    """Columns with at least one missing value, worst first."""
    nulls = df.isna().sum()
    out = pd.DataFrame({"null_count": nulls, "null_pct": (100 * nulls / max(len(df), 1)).round(3)})
    return out[out.null_count > 0].sort_values("null_count", ascending=False).rename_axis("column").reset_index()


def duplicate_report(df: pd.DataFrame, key_sets: dict[str, list[str]]) -> dict:
    """Exact duplicate rows plus duplicate counts for each candidate key."""
    result = {"rows": len(df), "exact_duplicate_rows": int(df.duplicated().sum()), "keys": {}}
    for name, cols in key_sets.items():
        dup = df.duplicated(subset=cols, keep=False)
        result["keys"][name] = {
            "columns": cols,
            "duplicate_rows": int(dup.sum()),
            "distinct_keys": int(df[cols].drop_duplicates().shape[0]),
            "is_unique": bool(not dup.any()),
        }
    return result


@dataclass
class OutlierStat:
    column: str
    q1: float
    q3: float
    iqr: float
    lower_fence: float
    upper_fence: float
    below: int
    above: int
    outlier_pct: float
    min: float
    max: float


def iqr_outliers(df: pd.DataFrame, columns: list[str], k: float = 1.5) -> pd.DataFrame:
    """Tukey fences (Q1 - k*IQR, Q3 + k*IQR) per numeric column.

    Outliers are reported, never removed here: whether an extreme value is an
    error or a real large order is a business decision made in Phase 3.
    """
    stats = []
    for col in columns:
        s = pd.to_numeric(df[col], errors="coerce").dropna()
        if s.empty:
            continue
        q1, q3 = float(s.quantile(0.25)), float(s.quantile(0.75))
        iqr = q3 - q1
        lo, hi = q1 - k * iqr, q3 + k * iqr
        below, above = int((s < lo).sum()), int((s > hi).sum())
        stats.append(
            OutlierStat(col, q1, q3, iqr, lo, hi, below, above,
                        round(100 * (below + above) / len(s), 3), float(s.min()), float(s.max()))
        )
    return pd.DataFrame([asdict(x) for x in stats])


def functional_dependency(df: pd.DataFrame, determinant: str | list[str], dependent: str) -> dict:
    """Check determinant -> dependent: each determinant value maps to one dependent value.

    Returns the number of determinant values that violate the dependency.
    """
    det = [determinant] if isinstance(determinant, str) else list(determinant)
    counts = df.groupby(det, dropna=False)[dependent].nunique(dropna=False)
    violations = int((counts > 1).sum())
    return {
        "determinant": det,
        "dependent": dependent,
        "determinant_values": int(len(counts)),
        "violating_values": violations,
        "holds": violations == 0,
    }


def columns_equal(df: pd.DataFrame, a: str, b: str, atol: float = 0.0) -> dict:
    """Share of rows where column a equals column b (numeric tolerance optional)."""
    if atol and pd.api.types.is_numeric_dtype(df[a]) and pd.api.types.is_numeric_dtype(df[b]):
        eq = np.isclose(df[a], df[b], atol=atol, equal_nan=True)
    else:
        eq = (df[a] == df[b]) | (df[a].isna() & df[b].isna())
    share = float(np.mean(eq))
    return {"a": a, "b": b, "match_share": round(share, 6), "mismatches": int((~np.asarray(eq)).sum())}


def _scalar(v):
    """Make numpy / pandas scalars JSON-serialisable."""
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return None
    if isinstance(v, pd.Timestamp):
        return v.isoformat()
    if isinstance(v, np.generic):
        return v.item()
    return v
