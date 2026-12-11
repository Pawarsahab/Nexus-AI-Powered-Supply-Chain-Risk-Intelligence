"""Phase 9 end to end: historical replan (baseline vs optimised, FR-F-5), live proposals (FR-F-1, FR-F-2,
FR-F-7), capacity-aware routing (FR-F-3) and scenarios. Every plan goes through the independent check
(FR-F-6) and only verified, solved plans become recommendations (FR-F-4)."""

from __future__ import annotations

import copy

import pandas as pd
from sqlalchemy import Engine

from backend.app.optimization import data as D
from backend.app.optimization import procurement as P
from backend.app.optimization import routing as R
from backend.app.optimization import store as S
from backend.app.optimization import transfers as T
from backend.app.optimization import verify as V
from backend.app.optimization.solver import solve


def _lead_table(opts: pd.DataFrame) -> pd.DataFrame:
    return opts[["supplier_id", "product_id", "warehouse_id", "lead_ok", "lead_days", "ref_lead"]]


def procurement_case(net, req, late, risk, cfg, pcfg, budget_rule, max_hr=None, drop=(), baseline_plan=None,
                     shortfall_price: dict | None = None) -> dict:
    opts = P.options(net, req, late, risk, pcfg)
    base = baseline_plan if baseline_plan is not None else P.baseline_live(opts, req)
    base_eval = P.evaluate(base, req, opts, pcfg["weeks_per_month"])
    budget = base_eval["cash_cost"] if isinstance(budget_rule, str) and budget_rule == "baseline" else budget_rule
    params = {"weeks_per_month": pcfg["weeks_per_month"], "budget": budget, "max_high_risk_share": max_hr,
              "dropped_suppliers": list(drop)}
    base_check = V.procurement(base, req, net, {**params, "budget": None, "max_high_risk_share": None,
                                                 "dropped_suppliers": []},
                               cfg["solver"]["tolerance"], _lead_table(opts), risk)
    if shortfall_price is None:
        model = P.build(opts, req, pcfg, budget, max_hr, drop)
        res = solve(model, cfg["solver"])
    else:
        # lexicographic: first the smallest possible shortfall in units, then the cheapest plan with it
        stage1 = P.build(opts, req, pcfg, budget, max_hr, drop, {p: 1.0 for p in req["product_id"]})
        for v in stage1.vars.values():
            v.cost = 1.0 if v.name.startswith("s|") else 0.0
        r1 = solve(stage1, cfg["solver"])
        model = P.build(opts, req, pcfg, budget, max_hr, drop, {})
        if r1.ok and r1.objective is not None:
            model.add("shortfall_cap", "minimum shortfall from stage 1",
                      {k: 1.0 for k in model.vars if k.startswith("s|")}, ub=round(r1.objective) + 0.5)
        res = solve(model, cfg["solver"])
    plan = P.plan_from(res.values, opts) if res.ok else P.plan_from({}, opts)
    short = P.shortfall_from(res.values)
    check = (V.procurement(plan, req, net, params, cfg["solver"]["tolerance"], _lead_table(opts), risk,
                           short if shortfall_price is not None else None) if res.ok else None)
    opt = P.evaluate(plan, req, opts, pcfg["weeks_per_month"]) if res.ok else None
    if opt is not None and shortfall_price is not None:
        opt["shortfall_units"] = int(short["units"].sum()) if len(short) else 0
        opt["shortfall_value"] = round(float(sum(r.units * shortfall_price.get(r.product_id, 0.0)
                                                 for r in short.itertuples(index=False))), 2)
    return {"shortfall": short, "shortfall_allowed": shortfall_price is not None,"options": opts, "baseline_plan": base, "baseline": base_eval, "baseline_check": base_check,
            "result": res, "plan": plan, "check": check, "optimized": opt,
            "params": params, "model_size": {"variables": len(model.vars), "constraints": len(model.cons),
                                             "integer": sum(v.integer for v in model.vars.values())}}


def routing_case(net, dem, usage, cfg, objective="cost", demand_factor=1.0, drop_carriers=(), with_baseline=True) -> dict:
    rcfg = cfg["routing"]
    codes = set(drop_carriers)
    a = R.arcs(dem, net, codes)
    model = R.build(dem, a, net, rcfg, objective, demand_factor)
    res = solve(model, cfg["solver"])
    flows, unmet = R.solution(res.values, a) if res.ok else (pd.DataFrame(), pd.DataFrame())
    params = {"weeks": rcfg["weeks"], "months": rcfg["weeks"] / 4.345, "demand_factor": demand_factor,
              "dropped_carriers": sorted(codes)}
    check = V.routing(flows, unmet, dem, net, params, cfg["solver"]["tolerance"]) if res.ok else None
    out = {"result": res, "flows": flows, "unmet": unmet, "check": check, "params": params,
           "optimized": R.evaluate(flows, unmet, dem, net, rcfg, demand_factor) if res.ok else None,
           "model_size": {"variables": len(model.vars), "constraints": len(model.cons)}}
    if codes:      # split the loss into unreachable (no path at all) and capacity-limited
        free = solve(R.build(dem, a, net, rcfg, objective, demand_factor, capacities=False), cfg["solver"])
        _, um_free = R.solution(free.values, a) if free.ok else (None, pd.DataFrame())
        out["unmet_without_capacity_limits"] = round(float(um_free["units"].sum()), 1) if len(um_free) else 0.0
    if with_baseline:
        bf, bu = R.baseline(dem, net, usage)
        out.update(baseline_flows=bf, baseline_unmet=bu,
                   baseline=R.evaluate(bf, bu, dem, net, rcfg, demand_factor),
                   baseline_check=V.routing(bf, bu, dem, net, params, cfg["solver"]["tolerance"]))
    return out


def transfers_case(net, state, cfg, engine, as_of) -> dict:
    tcfg = cfg["transfers"]
    need = T.needs(state, tcfg["min_units"])
    cand = T.candidate_lanes(need, net, tcfg)
    model = T.build(need, cand, net, state["stock"], tcfg)
    res = solve(model, cfg["solver"])
    plan = T.plan_from(res.values, cand) if res.ok else T.plan_from({}, cand)
    check = V.transfers(plan, need, net, state["stock"], tcfg, cfg["solver"]["tolerance"]) if res.ok else None
    base = D.greedy_transfers(engine, as_of)
    return {"need": need, "candidates": cand, "result": res, "plan": plan, "check": check,
            "optimized": T.evaluate(plan, need, net, tcfg) if res.ok else None,
            "baseline_plan": base, "baseline": T.evaluate(base, need, net, tcfg),
            "baseline_check": V.transfers(base, need, net, state["stock"], tcfg, cfg["solver"]["tolerance"]),
            "model_size": {"variables": len(model.vars), "constraints": len(model.cons)}}


def _resolve_suppliers(names, net, plan) -> list[int]:
    code = net["suppliers"].set_index("code")["supplier_id"]
    out = []
    for n in names:
        if n == "top_volume":
            out.append(int(plan.groupby("supplier_id")["units"].sum().idxmax()))
        else:
            out.append(int(code[n]))
    return out


def run(engine: Engine, cfg: dict) -> dict:
    net = D.network(engine)
    pcfg, rp = cfg["procurement"], cfg["replan"]
    start, end = rp["start"], rp["end"]
    out: dict = {"config": cfg, "network": net}

    # 1. historical replan of the quarter's purchase orders (baseline = orders as placed)
    orders = D.replan_orders(engine, start, end)
    req = D.requirements_from_orders(orders)
    late = D.supplier_lateness(engine, rp["history_start"], start)
    risk = D.supplier_risk(engine, start)
    base_plan = orders.groupby(["supplier_id", "product_id", "warehouse_id", "route_id", "month"], as_index=False)["units"].sum()
    rep = procurement_case(net, req, late, risk, cfg, pcfg, pcfg["budget"], pcfg["max_high_risk_share"],
                           baseline_plan=base_plan)
    rep["purchase_orders_placed"] = int(len(orders))
    rep["paid_vs_list"] = round(float((orders["units"] * orders["unit_price_paid"]).sum()), 2)
    rep["requirements"] = req
    out.update(replan=rep, late=late, risk=risk)

    # 2. capacity-aware routing of the same quarter's real demand
    dem = D.demand(engine, start, end)
    usage = D.outbound_usage(engine, start, end)
    out["routing"] = routing_case(net, dem, usage, cfg, cfg["routing"]["objective"])
    out["demand"] = dem

    # 3. live proposals at the Phase 7 as-of date
    lv = cfg["live"]
    state = D.live_state(engine, lv["as_of"], lv["order_cycle_weeks"])
    lreq = D.live_requirements(state, lv["as_of"])
    llate = D.supplier_lateness(engine, rp["history_start"], lv["as_of"])
    lrisk = D.supplier_risk(engine, lv["as_of"])
    live = procurement_case(net, lreq, llate, lrisk, cfg, pcfg, lv["budget"], pcfg["max_high_risk_share"])
    live["requirements"] = lreq
    if live["result"].status == "INFEASIBLE":
        # FR-F-4: the hard plan is refused with its diagnosis; the proposal comes from the shortfall model
        price = (net["products"].set_index("product_id")["list_price"] * cfg["transfers"]["stockout_penalty_factor"]).to_dict()
        soft = procurement_case(net, lreq, llate, lrisk, cfg, pcfg, lv["budget"], pcfg["max_high_risk_share"],
                                shortfall_price=price)
        soft["requirements"] = lreq
        out["live_procurement_hard"] = live
        live = soft
    out["live_procurement"] = live
    out["live_transfers"] = transfers_case(net, state, cfg, engine, lv["as_of"])

    # 4. scenarios
    scen = []
    for sc in cfg["scenarios"]:
        if sc["model"] == "risk_frontier":
            pts = []
            for cap in sc["caps"]:
                r = procurement_case(net, req, late, risk, cfg, pcfg, None, cap, baseline_plan=base_plan)
                pts.append({"max_high_risk_share": cap, "status": r["result"].status,
                            "verified": bool(r["check"] and r["check"]["ok"]), "optimized": r["optimized"],
                            "conflicting_groups": (r["result"].diagnosis or {}).get("conflicting_groups")})
            out["risk_frontier"] = {"scenario": sc, "points": pts}
            continue
        if sc["model"] == "procurement":
            p2 = copy.deepcopy(pcfg)
            for k in ("delay_cost_rate_per_day", "lead_time_slack_days"):
                if k in sc:
                    p2[k] = sc[k]
            budget = pcfg["budget"]
            if "budget_factor_of_optimised" in sc:
                budget = round(rep["optimized"]["cash_cost"] * sc["budget_factor_of_optimised"], 2)
            drop = _resolve_suppliers(sc.get("drop_suppliers", []), net, rep["plan"])
            r = procurement_case(net, req, late, risk, cfg, p2, budget, sc.get("max_high_risk_share",
                                 pcfg["max_high_risk_share"]), drop, baseline_plan=base_plan)
            r["dropped_suppliers"] = drop
            if drop:
                sp = net["supplier_products"]
                left = set(sp.loc[~sp["supplier_id"].isin(drop), "product_id"])
                r["products_without_supplier"] = sorted(int(p) for p in set(req["product_id"]) - left)
        else:
            r = routing_case(net, dem, usage, cfg, sc.get("objective", cfg["routing"]["objective"]),
                             sc.get("demand_factor", 1.0), sc.get("drop_carriers", []), with_baseline=False)
        r["scenario"] = sc
        scen.append(r)
    out["scenarios"] = scen
    return out


def persist(engine: Engine, out: dict) -> dict:
    """Store runs, scenarios and live recommendations. Returns counts."""
    cfg = out["config"]
    ver, rp, lv = cfg["method_version"], cfg["replan"], cfg["live"]
    win = (rp["start"], rp["end"])
    n = {"runs": 0, "recommendations": 0, "scenarios": 0}
    rep = out["replan"]
    S.store_run(engine, model="procurement", scenario="replan quarter", purpose="replan", as_of=rp["start"], window=win,
                result=rep["result"], check=rep["check"], baseline=rep["baseline"], optimized=rep["optimized"],
                parameters=rep["params"], version=ver); n["runs"] += 1
    ro = out["routing"]
    S.store_run(engine, model="routing", scenario="replan quarter", purpose="replan", as_of=rp["start"], window=win,
                result=ro["result"], check=ro["check"], baseline=ro["baseline"], optimized=ro["optimized"],
                parameters=ro["params"], version=ver); n["runs"] += 1
    lp = out["live_procurement"]
    rid = S.store_run(engine, model="procurement",
                      scenario="live (shortfall allowed)" if lp["shortfall_allowed"] else "live", purpose="live", as_of=lv["as_of"], window=None,
                      result=lp["result"], check=lp["check"], baseline=lp["baseline"], optimized=lp["optimized"],
                      parameters=lp["params"], version=ver); n["runs"] += 1
    o = lp["options"].set_index(["supplier_id", "product_id", "warehouse_id"])
    plan = lp["plan"].copy()
    if len(plan):
        plan["est_cost"] = [r.units * o.at[(r.supplier_id, r.product_id, r.warehouse_id), "cash_cost"]
                            for r in plan.itertuples(index=False)]
        plan["lead_days"] = [int(o.at[(r.supplier_id, r.product_id, r.warehouse_id), "lead_days"])
                             for r in plan.itertuples(index=False)]
    n["recommendations"] += S.store_recommendations(engine, rid, "purchase_order", plan, lp["result"], lp["check"])
    lt = out["live_transfers"]
    rid = S.store_run(engine, model="transfers", scenario="live", purpose="live", as_of=lv["as_of"], window=None,
                      result=lt["result"], check=lt["check"], baseline=lt["baseline"], optimized=lt["optimized"],
                      parameters=cfg["transfers"], version=ver); n["runs"] += 1
    tp = lt["plan"].copy()
    if len(tp):
        lanes = lt["candidates"].drop_duplicates("route_id").set_index("route_id")
        tp["est_cost"] = [r.units * lanes.at[r.route_id, "cost"] for r in tp.itertuples(index=False)]
        tp["transit_days"] = [int(lanes.at[r.route_id, "days"]) for r in tp.itertuples(index=False)]
    n["recommendations"] += S.store_recommendations(engine, rid, "transfer", tp, lt["result"], lt["check"])
    S.clear_scenarios(engine)
    if "live_procurement_hard" in out:
        h = out["live_procurement_hard"]
        S.store_run(engine, model="procurement", scenario="live (hard requirements)", purpose="live", as_of=lv["as_of"],
                    window=None, result=h["result"], check=h["check"], baseline=h["baseline"], optimized=None,
                    parameters=h["params"], version=ver); n["runs"] += 1
    if "risk_frontier" in out:
        S.store_scenario(engine, out["risk_frontier"]["scenario"]["name"], out["risk_frontier"]["scenario"],
                         {"points": out["risk_frontier"]["points"]}); n["scenarios"] += 1
    for r in out["scenarios"]:
        sc = r["scenario"]
        summary = scenario_summary(r)
        S.store_run(engine, model=sc["model"], scenario=sc["name"], purpose="scenario", as_of=rp["start"], window=win,
                    result=r["result"], check=r["check"], baseline=r.get("baseline"), optimized=r["optimized"],
                    parameters={**r["params"], "scenario": sc}, version=ver); n["runs"] += 1
        S.store_scenario(engine, sc["name"], sc, summary); n["scenarios"] += 1
    return n


def scenario_summary(r: dict) -> dict:
    res = r["result"]
    s = {"status": res.status, "verified": bool(r["check"] and r["check"]["ok"]), "optimized": r["optimized"]}
    if res.diagnosis:
        s["diagnosis"] = {k: v for k, v in res.diagnosis.items() if k != "constraints_needing_slack"}
        s["diagnosis"]["constraints_needing_slack"] = res.diagnosis.get("constraints_needing_slack", [])[:10]
    if "unmet_without_capacity_limits" in r:
        s["unmet_without_capacity_limits"] = r["unmet_without_capacity_limits"]
    if "dropped_suppliers" in r:
        s["dropped_suppliers"] = r["dropped_suppliers"]
        s["products_without_supplier"] = r.get("products_without_supplier", [])
    return s
