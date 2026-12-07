"""Unit tests for dataset-agnostic profiling functions (small hand-built frames)."""

import numpy as np
import pandas as pd
import pytest

from pipelines.profiling import generic


@pytest.fixture
def frame() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "order_id": [1, 1, 2, 3, 3],
            "customer_id": [10, 10, 20, 30, 30],
            "city": ["A", "A", "B", None, "C"],
            "amount": [1.0, 2.0, 3.0, 4.0, 100.0],
        }
    )


def test_missing_report_lists_only_columns_with_nulls(frame):
    rep = generic.missing_report(frame)
    assert rep["column"].tolist() == ["city"]
    assert rep.loc[0, "null_count"] == 1
    assert rep.loc[0, "null_pct"] == pytest.approx(20.0)


def test_column_profile_counts(frame):
    prof = generic.column_profile(frame).set_index("column")
    assert prof.loc["order_id", "distinct"] == 3
    assert prof.loc["amount", "max"] == 100.0
    assert pd.isna(prof.loc["city", "min"])  # text column has no numeric range


def test_duplicate_report_detects_non_unique_key(frame):
    rep = generic.duplicate_report(pd.concat([frame, frame.iloc[[0]]]), {"order": ["order_id"]})
    assert rep["exact_duplicate_rows"] == 1
    assert rep["keys"]["order"]["is_unique"] is False
    assert rep["keys"]["order"]["distinct_keys"] == 3


def test_iqr_outliers_flags_extreme_value(frame):
    out = generic.iqr_outliers(frame, ["amount"]).iloc[0]
    assert out["above"] == 1 and out["below"] == 0
    assert out["upper_fence"] == pytest.approx(4.0 + 1.5 * 2.0)


def test_functional_dependency_holds_and_breaks(frame):
    assert generic.functional_dependency(frame, "order_id", "customer_id")["holds"] is True
    broken = generic.functional_dependency(frame, "order_id", "amount")
    assert broken["holds"] is False
    assert broken["violating_values"] == 2  # orders 1 and 3 have two amounts


def test_functional_dependency_treats_null_as_value(frame):
    # order 3 has city None and "C": that is a violation, not ignored
    assert generic.functional_dependency(frame, "order_id", "city")["violating_values"] == 1


def test_columns_equal_with_tolerance():
    df = pd.DataFrame({"a": [1.0, 2.0, 3.0], "b": [1.0, 2.004, 3.5]})
    assert generic.columns_equal(df, "a", "b", atol=0.01)["mismatches"] == 1
    assert generic.columns_equal(df, "a", "b")["mismatches"] == 2


def test_scalar_conversion_is_json_safe():
    assert generic._scalar(np.int64(3)) == 3 and isinstance(generic._scalar(np.int64(3)), int)
    assert generic._scalar(float("nan")) is None
    assert generic._scalar(pd.Timestamp("2020-01-01")) == "2020-01-01T00:00:00"
