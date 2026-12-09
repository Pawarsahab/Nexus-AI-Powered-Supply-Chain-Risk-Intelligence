"""Phase 9 unit tests on toy problems with known answers (no database)."""

from __future__ import annotations

import pandas as pd
import pytest

from backend.app.optimization import procurement as P
from backend.app.optimization import routing as R
from backend.app.optimization import transfers as T
from backend.app.optimization import verify as V
from backend.app.optimization.solver import Model, solve

SOLVER = {"milp": "SCIP", "lp": "GLOP", "time_limit_s": 30, "relative_gap": 0.0, "tolerance": 1e-3}
PCFG = {"lead_time_slack_days": 14, "delay_cost_rate_per_day": 0.0, "weeks_per_month": 4.0}


def toy_net() -> dict:
    """Suppliers 1 (cheap, capacity 100/month, MOQ 20) and 2 (dearer, capacity 500, MOQ 50) both make
    product 10. Two warehouses (1, 2); region R served by warehouse 2."""
    lanes = pd.DataFrame([
        # route, leg, supplier, from, to, region, carrier, mode, cost, days, weekly cap
        (1, "inbound", 1, None, 1, None, "CA", "road", 1.0, 5, 1000),
        (2, "inbound", 2, None, 1, None, "CA", "road", 1.0, 5, 1000),
        (3, "inbound", 1, None, 2, None, "CB", "ocean", 0.5, 30, 1000),
        (4, "transfer", None, 1, 2, None, "CA", "road", 2.0, 3, 1000),
        (5, "outbound", None, 2, None, "R", "CA", "Standard Class", 1.0, 4, 10),
        (6, "outbound", None, 2, None, "R", "CB", "Standard Class", 1.0, 4, 1000),
    ], columns=["route_id", "leg", "supplier_id", "from_wh", "to_wh", "region", "carrier", "mode", "cost", "days",
                "weekly_capacity"])
    return {
        "suppliers": pd.DataFrame({"supplier_id": [1, 2], "code": ["S-1", "S-2"]}),
        "supplier_products": pd.DataFrame({"supplier_id": [1, 2], "product_id": [10, 10], "unit_cost": [10.0, 12.0],
                                           "lead_time_days": [5, 5], "moq": [20, 50], "capacity_per_month": [100, 500],
                                           "is_primary": [True, False]}),
        "lanes": lanes,
        "warehouses": pd.DataFrame({"warehouse_id": [1, 2], "code": ["W1", "W2"], "capacity_units": [10_000, 1_000],
                                    "holding_week": [0.1, 0.1]}),
        "serving": pd.DataFrame({"region": ["R"], "warehouse_id": [2]}),
        "products": pd.DataFrame({"product_id": [10], "name": ["toy"], "list_price": [50.0]}),
    }


LATE = pd.DataFrame({"supplier_id": [1, 2], "late_rate": [0.0, 0.0], "expected_days_late": [0.0, 0.0]})
RISK = pd.DataFrame({"supplier_id": [1, 2], "risk_score": [80.0, 20.0], "risk_category": ["critical", "low"]})


def run_proc(req, budget=None, max_hr=None, net=None):
    net = net or toy_net()
    opts = P.options(net, req, LATE, RISK, PCFG)
    res = solve(P.build(opts, req, PCFG, budget, max_hr), SOLVER)
    return net, opts, res


def test_solver_lp_optimum_and_infeasibility_diagnosis():
    m = Model("toy")
    a, b = m.var("a", cost=1.0), m.var("b", cost=3.0)
    m.add("demand", "need 10", {a: 1, b: 1}, lb=10)
    m.add("cap", "a <= 4", {a: 1}, ub=4)
    r = solve(m, SOLVER)
    assert r.status == "OPTIMAL" and r.objective == pytest.approx(4 + 18)
    m.add("cap", "b <= 3", {b: 1}, ub=3)
    r = solve(m, SOLVER)
    assert r.status == "INFEASIBLE" and not r.values                       # no plan returned (FR-F-4)
    assert r.diagnosis["conflicting_groups"] == ["cap", "demand"]
    assert r.diagnosis["total_slack"] == pytest.approx(3.0)


def test_procurement_uses_cheap_supplier_up_to_capacity_and_respects_moq():
    req = pd.DataFrame({"product_id": [10], "warehouse_id": [1], "month": ["2017-07"], "required": [130]})
    net, opts, res = run_proc(req)
    assert res.status == "OPTIMAL"
    plan = P.plan_from(res.values, opts).set_index("supplier_id")["units"]
    # supplier 2's MOQ (50) is unavoidable once supplier 1 (capacity 100) cannot cover 130, so the cheapest
    # exact plan is 80 + 50, not 100 + 50 with 20 units left over
    assert plan[1] == 80 and plan[2] == 50
    chk = V.procurement(P.plan_from(res.values, opts), req, net, {"weeks_per_month": 4.0, "budget": None})
    assert chk["ok"], chk["violations"]


def test_cumulative_requirement_lets_an_early_order_cover_later_months():
    req = pd.DataFrame({"product_id": [10, 10], "warehouse_id": [1, 1], "month": ["2017-07", "2017-08"],
                        "required": [5, 10]})
    net, opts, res = run_proc(req)
    plan = P.plan_from(res.values, opts)
    assert plan["units"].sum() == 20 and plan["month"].tolist() == ["2017-07"]    # one MOQ order covers both
    ev = P.evaluate(plan, req, opts, 4.0)
    assert ev["fill_rate"] == 1.0 and ev["units_over_requirement"] == 5


def test_budget_conflict_is_reported_not_solved():
    req = pd.DataFrame({"product_id": [10], "warehouse_id": [1], "month": ["2017-07"], "required": [130]})
    _, _, res = run_proc(req, budget=1000.0)
    assert res.status == "INFEASIBLE"
    assert set(res.diagnosis["conflicting_groups"]) >= {"budget", "demand"}


def test_risk_cap_moves_volume_to_the_low_risk_supplier():
    req = pd.DataFrame({"product_id": [10], "warehouse_id": [1], "month": ["2017-07"], "required": [100]})
    net, opts, res = run_proc(req, max_hr=0.0)
    plan = P.plan_from(res.values, opts)
    assert set(plan["supplier_id"]) == {2} and P.evaluate(plan, req, opts, 4.0)["high_risk_share"] == 0.0


def test_verifier_catches_violations_it_did_not_build():
    net = toy_net()
    req = pd.DataFrame({"product_id": [10], "warehouse_id": [1], "month": ["2017-07"], "required": [130]})
    bad = pd.DataFrame({"supplier_id": [1, 2], "product_id": [10, 10], "warehouse_id": [1, 1], "route_id": [1, 2],
                        "month": ["2017-07", "2017-07"], "units": [120, 10]})
    kinds = {v["constraint"] for v in V.procurement(bad, req, net, {"weeks_per_month": 4.0, "budget": 100.0})["violations"]}
    assert {"supplier_capacity", "moq", "budget"} <= kinds
    wrong_lane = bad.assign(route_id=[3, 2], units=[100, 50])
    kinds = {v["constraint"] for v in V.procurement(wrong_lane, req, net, {"weeks_per_month": 4.0, "budget": None})["violations"]}
    assert "lane_matches_order" in kinds


def test_transfers_cover_deficit_from_surplus_only_on_faster_lanes():
    net = toy_net()
    need = pd.DataFrame({"product_id": [10, 10], "warehouse_id": [1, 2], "surplus": [40, 0], "deficit": [0, 25],
                         "primary_lead_days": [10, 35], "action": ["ok", "reorder"]})
    stock = pd.DataFrame({"warehouse_id": [1, 2], "on_hand": [500, 100]})
    tcfg = {"min_units": 10, "planning_weeks": 4, "stockout_penalty_factor": 1.0, "require_faster_than_supplier": True}
    cand = T.candidate_lanes(need, net, tcfg)
    res = solve(T.build(need, cand, net, stock, tcfg), SOLVER)
    plan = T.plan_from(res.values, cand)
    assert plan["units"].tolist() == [25]
    assert V.transfers(plan, need, net, stock, tcfg)["ok"]
    slow = need.assign(primary_lead_days=[10, 2])        # supplier faster than the transfer lane: no transfer
    cand = T.candidate_lanes(slow, net, tcfg)
    res = solve(T.build(slow, cand, net, stock, tcfg), SOLVER)
    assert T.plan_from(res.values, cand).empty


def test_routing_respects_lane_capacity_and_reports_unmet_when_a_carrier_is_lost():
    net = toy_net()
    dem = pd.DataFrame({"product_id": [10], "region": ["R"], "mode": ["Standard Class"], "units": [100]})
    rcfg = {"weeks": 4, "unmet_penalty_factor": 1.0, "include_procurement_cost": True}
    a = R.arcs(dem, net)
    res = solve(R.build(dem, a, net, rcfg), SOLVER)
    flows, unmet = R.solution(res.values, a)
    out = flows.groupby("route_id")["units"].sum()
    assert out[5] == pytest.approx(40) and out[6] == pytest.approx(60)          # lane 5 capped at 10/week x 4
    params = {"weeks": 4, "months": 4 / 4.345, "demand_factor": 1.0}
    assert V.routing(flows, unmet, dem, net, params)["ok"]
    a2 = R.arcs(dem, net, {"CB"})                        # lose carrier CB: only 40 units fit on lane 5
    res2 = solve(R.build(dem, a2, net, rcfg), SOLVER)
    f2, u2 = R.solution(res2.values, a2)
    assert u2["units"].sum() == pytest.approx(60)
    assert V.routing(f2, u2, dem, net, params | {"dropped_carriers": ["CB"]})["ok"]


def test_routing_verifier_catches_broken_flow_balance():
    net = toy_net()
    dem = pd.DataFrame({"product_id": [10], "region": ["R"], "mode": ["Standard Class"], "units": [50]})
    flows = pd.DataFrame({"product_id": [10], "route_id": [6], "units": [50.0]})        # ships without inflow
    chk = V.routing(flows, pd.DataFrame(columns=["product_id", "region", "mode", "units"]), dem, net,
                    {"weeks": 4, "months": 1, "demand_factor": 1.0})
    assert not chk["ok"] and "flow_balance" in {v["constraint"] for v in chk["violations"]}
