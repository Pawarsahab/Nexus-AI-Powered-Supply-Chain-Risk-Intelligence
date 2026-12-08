"""FR-B-2 leakage test: no delay-model feature may be built from a column that is only known after
the outcome. Fails the build if a feature declares an outcome column as its source."""

import yaml

from ml.shipment_delay.features import CONFIG_PATH, ROOT, load_config

# Core columns that hold or reveal the outcome, beyond what the data dictionary marks at_prediction = no.
EXTRA_OUTCOME_COLUMNS = {
    "core.shipments.actual_transit_days", "core.shipments.actual_date", "core.shipments.source_shipping_ts",
    "core.shipments.delivery_status", "core.shipments.is_late", "core.shipments.is_cancelled",
    "core.shipment_events.event_ts", "core.order_items.profit_amount", "core.order_items.profit_ratio",
    "core.orders.order_status",
}


def outcome_columns() -> set[str]:
    d = yaml.safe_load((ROOT / "configs" / "dataco_dictionary.yaml").read_text(encoding="utf-8"))
    from_dictionary = {c["maps_to"] for c in d["columns"] if c["at_prediction"] == "no" and c["maps_to"] != "drop"}
    assert from_dictionary, "the dictionary should list outcome columns"
    return from_dictionary | EXTRA_OUTCOME_COLUMNS


def all_features(cfg):
    for group in cfg["features"].values():
        for kind in ("categorical", "numeric"):
            yield from group[kind].items()


def test_no_feature_uses_an_outcome_column():
    cfg = load_config()
    bad = outcome_columns()
    history_ok = set(cfg["outcome_columns_allowed_only_as_history"])
    for name, sources in all_features(cfg):
        used = set(sources) & bad
        if name == "customer_prior_late_rate":
            used -= history_ok          # allowed only for strictly-prior shipments, tested separately
        assert not used, f"feature {name} is built from outcome column(s) {sorted(used)}"


def test_history_exception_is_limited_to_one_feature():
    cfg = load_config()
    users = [n for n, s in all_features(cfg) if set(s) & set(cfg["outcome_columns_allowed_only_as_history"])]
    assert users == ["customer_prior_late_rate"]


def test_label_columns_are_not_features():
    cfg = load_config()
    names = {n for n, _ in all_features(cfg)}
    assert not names & {"is_late", "is_late_demo", "actual_transit_days", "demo_extra_days",
                        "demo_extra_delay_prob", "delivery_status", "is_cancelled", "actual_date"}


def test_config_file_is_where_the_test_looks():
    assert CONFIG_PATH.exists()
