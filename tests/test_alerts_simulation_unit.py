"""Unit tests for Phase 12: alert rules' helpers, priority and fingerprints, scenario specs, the held-plan
flow propagation and the inventory approximation. No database."""

import numpy as np
import pandas as pd
import pytest

from backend.app.agents.router import shock_rules
from backend.app.agents.tools import SimulateArgs
from backend.app.alerts.engine import fingerprint, load_config, priority
from backend.app.alerts.rules import _bh, _tier
from backend.app.simulation import model as M
from backend.app.simulation.spec import ScenarioSpec

CFG = load_config()


def test_severity_tiers_take_the_first_threshold_reached():
    cuts = [(50, "critical"), (20, "high")]
    assert _tier(60, cuts, "medium") == "critical"
    assert _tier(20, cuts, "medium") == "high"
    assert _tier(19.9, cuts, "medium") == "medium"


def test_priority_puts_severity_before_exposure():
    assert priority("critical", 0, CFG) > priority("high", 1e12, CFG)
    assert priority("high", 1e6, CFG) > priority("high", 1e3, CFG)
    assert priority("medium", -5, CFG) == 20.0


def test_fingerprint_ignores_severity_and_evidence():
    a = {"alert_type": "stockout_risk", "entity_type": "product_warehouse", "entity_id": "1354@WH-SYD",
         "condition": "stockout_probability", "severity": "high", "evidence": {"x": 1}}
    b = {**a, "severity": "critical", "evidence": {"x": 2}}
    assert fingerprint(a) == fingerprint(b) == "stockout_risk|product_warehouse:1354@WH-SYD|stockout_probability"
    assert fingerprint({**a, "entity_id": "1354@WH-BOM"}) != fingerprint(a)


def test_benjamini_hochberg_matches_hand_computation():
    q = _bh(np.array([0.01, 0.04, 0.03, 0.20]))
    # sorted p 0.01, 0.03, 0.04, 0.20 -> p*n/rank 0.04, 0.06, 0.0533, 0.20 -> running min from the top
    assert np.allclose(q, [0.04, 0.16 / 3, 0.16 / 3, 0.20])


def test_threshold_config_is_complete_and_ordered():
    r = CFG["rules"]
    assert set(r) == {"shipment_delay", "supplier_deterioration", "demand_spike", "stockout_risk",
                      "warehouse_capacity", "route_disruption", "supplier_concentration"}
    assert r["stockout_risk"]["medium_probability"] < r["stockout_risk"]["high_probability"] < r["stockout_risk"]["critical_probability"]
    assert set(CFG["roles"]) == set(r)


def test_scenario_spec_validation():
    ok = ScenarioSpec.model_validate({"name": "x", "shocks": [{"type": "demand_change", "pct": 20}]})
    assert ok.shocks[0].pct == 20
    bad = [
        {"name": "x", "shocks": []},
        {"name": "x", "shocks": [{"type": "demand_change", "pct": 500}]},
        {"name": "x", "shocks": [{"type": "route_unavailable", "route": 5, "carrier": "CR-OCEAN"}]},
        {"name": "x", "shocks": [{"type": "route_unavailable"}]},
        {"name": "x", "shocks": [{"type": "supplier_unavailable", "supplier": "S-1; DROP TABLE x"}]},
        {"name": "x", "shocks": [{"type": "teleport"}]},
        {"name": "x", "shocks": [{"type": "demand_change", "pct": 5, "extra": 1}]},
        {"name": "x", "shocks": [{"type": "demand_change", "pct": 5}, {"type": "demand_change", "pct": 6}]},
    ]
    for b in bad:
        with pytest.raises(ValueError):
            ScenarioSpec.model_validate(b)


def test_params_hash_depends_on_shocks_not_name():
    a = ScenarioSpec.model_validate({"name": "a", "shocks": [{"type": "demand_change", "pct": 20}]})
    b = ScenarioSpec.model_validate({"name": "b", "shocks": [{"type": "demand_change", "pct": 20.0}]})
    c = ScenarioSpec.model_validate({"name": "a", "shocks": [{"type": "demand_change", "pct": 21}]})
    assert a.params_hash("v1") == b.params_hash("v1") != c.params_hash("v1")
    assert a.params_hash("v1") != a.params_hash("v2")


def test_shock_rules_read_the_master_prompt_examples():
    assert shock_rules("What if the primary supplier becomes unavailable?", {}) == \
        {"shock": "supplier_unavailable", "supplier_code": "top_volume"}
    assert shock_rules("What if demand increases by 20%?", {}) == {"shock": "demand_change", "pct": 20.0}
    assert shock_rules("What if transportation costs increase by 15%?", {}) == {"shock": "transport_cost_change", "pct": 15.0}
    assert shock_rules("What if a shipment route becomes unavailable? route 506", {}) == {"shock": "route_unavailable", "route_id": 506}
    assert shock_rules("What if supplier lead time increases by five days?", {}) == {"shock": "lead_time_change", "days": 5}
    assert shock_rules("What if demand drops 10%?", {}) == {"shock": "demand_change", "pct": -10.0}
    assert shock_rules("What if it rains?", {}) is None


def test_simulate_args_need_the_shock_fields():
    SimulateArgs(shock="demand_change", pct=10)
    for kw in ({"shock": "demand_change"}, {"shock": "route_unavailable"}, {"shock": "lead_time_change"},
               {"shock": "route_unavailable", "carrier": "CR-OCEAN", "route_id": 3},
               {"shock": "supplier_unavailable", "supplier_code": "ACME"}):
        with pytest.raises(ValueError):
            SimulateArgs(**kw)


def _toy_net():
    lanes = pd.DataFrame([
        {"route_id": 1, "leg": "inbound", "supplier_id": 1, "from_wh": np.nan, "to_wh": 10, "region": None, "mode": None},
        {"route_id": 2, "leg": "inbound", "supplier_id": 2, "from_wh": np.nan, "to_wh": 10, "region": None, "mode": None},
        {"route_id": 3, "leg": "transfer", "supplier_id": np.nan, "from_wh": 10, "to_wh": 20, "region": None, "mode": None},
        {"route_id": 4, "leg": "outbound", "supplier_id": np.nan, "from_wh": 10, "to_wh": np.nan, "region": "A", "mode": "Std"},
        {"route_id": 5, "leg": "outbound", "supplier_id": np.nan, "from_wh": 20, "to_wh": np.nan, "region": "B", "mode": "Std"},
    ])
    return {"lanes": lanes}


def test_held_flows_lose_downstream_volume_in_proportion():
    flows = pd.DataFrame({"product_id": [7] * 5, "route_id": [1, 2, 3, 4, 5], "units": [60.0, 40.0, 30.0, 70.0, 30.0]})
    dem = pd.DataFrame({"product_id": [7, 7], "region": ["A", "B"], "mode": ["Std", "Std"], "units": [70, 30]})
    held, unmet = M._held_flows(flows, _toy_net(), alive={2, 3, 4, 5}, dem=dem, factor=1.0)
    out = held.set_index("route_id")["units"]
    assert out[2] == 40 and out[4] == pytest.approx(28) and out[3] == pytest.approx(12) and out[5] == pytest.approx(12)
    assert unmet["units"].sum() == pytest.approx(60)
    held, unmet = M._held_flows(flows, _toy_net(), alive={1, 2, 3, 4, 5}, dem=dem, factor=1.2)
    assert unmet["units"].sum() == pytest.approx(20)       # the plan was sized for the old demand


def test_stock_metrics_edge_cases():
    m = M._stock_metrics([10, 10, 0], [0, 2, 0], [5, 10, 3], np.array([0.95] * 3), np.array([1.0, 1.0, 1.0]))
    assert m["pairs"] == 3 and m["pairs_stockout_ge_50pct"] == 2      # certain shortfall, coin flip, none
    assert m["mean_stockout_probability"] == pytest.approx((1 + 0.5 + 0) / 3, abs=1e-4)
    assert m["expected_units_short"] == pytest.approx(5 + 2 * 0.398942, abs=0.1)


def test_dependency_metrics():
    plan = pd.DataFrame({"supplier_id": [1, 1, 2], "product_id": [7, 8, 8], "units": [30, 30, 40]})
    d = M._dependency(plan)
    assert d == {"suppliers_used": 2, "top_supplier_share": 0.6, "supplier_hhi": 0.52, "single_source_products": 1}
    assert M._dependency(plan.iloc[:0])["suppliers_used"] == 0
