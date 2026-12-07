"""Tests for DataCo-specific profiling.

Two layers:
1. Synthetic mini-frame tests (always run) check the business-rule logic.
2. Raw-file tests (skipped if the file is not downloaded) pin the facts that
   later phases depend on, so a changed source file fails loudly.
"""

import pandas as pd
import pytest

from pipelines.profiling import dataco

RAW_AVAILABLE = dataco.RAW_FILE.exists()


def _mini() -> pd.DataFrame:
    order = pd.Timestamp("2017-01-01 10:00")
    return pd.DataFrame(
        {
            "order_id": [1, 2, 3],
            "order_date": [order] * 3,
            "shipping_date": [order + pd.Timedelta(days=5), order + pd.Timedelta(days=4), order + pd.Timedelta(hours=12)],
            "shipping_mode": ["Standard Class", "Standard Class", "Same Day"],
            "days_for_shipping_real": [5, 4, 1],
            "days_for_shipment_scheduled": [4, 4, 0],
            "late_delivery_risk": [1, 0, 1],
            "delivery_status": ["Late delivery", "Shipping on time", "Late delivery"],
            "sales": [100.0, 50.0, 20.0],
            "order_item_product_price": [50.0, 50.0, 20.0],
            "order_item_quantity": [2, 1, 1],
            "order_item_discount": [10.0, 5.5, 0.0],
            "order_item_discount_rate": [0.10, 0.11, 0.0],
            "order_item_total": [90.0, 44.5, 20.0],
            "order_profit_per_order": [9.0, 4.45, -2.0],
            "order_item_profit_ratio": [0.10, 0.10, -0.10],
            "product_price": [50.0, 50.0, 20.0],
        }
    )


def test_business_rules_pass_on_consistent_rows():
    rules = {r["rule"]: r for r in dataco.business_rules(_mini())}
    assert all(r["failures"] == 0 for r in rules.values()), {k: v for k, v in rules.items() if v["failures"]}


def test_business_rules_catch_wrong_late_flag():
    df = _mini()
    df.loc[1, "late_delivery_risk"] = 1  # on time but flagged late
    rules = {r["rule"]: r for r in dataco.business_rules(df)}
    assert rules["late flag = real > scheduled (all rows)"]["failures"] == 1


def test_leakage_summary_splits_by_availability():
    dic = [{"column": "a", "at_prediction": "yes"}, {"column": "b", "at_prediction": "no"},
           {"column": "c", "at_prediction": "n/a"}]
    s = dataco.leakage_summary(dic)
    assert s["available_at_prediction"] == ["a"]
    assert s["post_outcome_or_unknown_at_prediction"] == ["b"]


def test_dictionary_roles_are_consistent():
    dic = dataco.load_dictionary()
    assert len({d["column"] for d in dic}) == len(dic), "duplicate snake_case names"
    for d in dic:
        assert d["role"] in {"key", "attribute", "measure", "target", "leakage", "pii", "constant", "redundant"}
        assert str(d["at_prediction"]) in {"yes", "no", "n/a"}
        if d["role"] in {"target", "leakage"}:
            assert d["at_prediction"] == "no", f"{d['column']} is {d['role']} but marked available"
        if d["role"] in {"pii", "constant"}:
            assert d["maps_to"] == "drop", f"{d['column']} must not be loaded"


@pytest.fixture(scope="module")
def raw() -> pd.DataFrame:
    if not RAW_AVAILABLE:
        pytest.skip("raw DataCo file not downloaded; run scripts/download_data.py dataco")
    return dataco.load_raw()


@pytest.fixture(scope="module")
def prof(raw):
    return dataco.profile(raw, dataco.load_dictionary())


def test_raw_shape_and_keys(raw, prof):
    assert raw.shape == (180519, 53)
    assert prof["duplicates"]["exact_duplicate_rows"] == 0
    assert prof["duplicates"]["keys"]["order_item_id"]["is_unique"]


def test_raw_one_shipment_per_order(prof):
    fds = {(tuple(f["determinant"]), f["dependent"]): f for f in prof["relationships"]["functional_dependencies"]}
    for dep in ("shipping_mode", "days_for_shipping_real", "late_delivery_risk", "order_date", "customer_id"):
        assert fds[(("order_id",), dep)]["holds"], dep


def test_raw_target_definition(prof):
    rules = {r["rule"]: r for r in prof["business_rules"]}
    assert rules["late flag = real > scheduled (non-cancelled rows)"]["failures"] == 0
    assert rules["cancelled shipments have late flag 0"]["failures"] == 0
    assert rules["late flag = 1 exactly when status is 'Late delivery'"]["failures"] == 0


def test_raw_redundant_columns_are_identical(prof):
    for eq in prof["relationships"]["column_equalities"]:
        assert eq["mismatches"] == 0, eq


def test_raw_regime_change_detected(prof):
    rc = prof["temporal"]["regime_change"]
    assert rc is not None and rc["break_month"] == "2017-10"


def test_raw_profile_is_json_serialisable(prof):
    import json
    json.dumps(prof, default=str)
