"""Supplier selection and order quantities (FR-F-1).

Decision per sourcing option o = (supplier, product, warehouse, inbound lane) and month m:
    x[o,m] units ordered (integer), y[o,m] = 1 if an order is placed (binary)

minimise   sum x[o,m] x (unit cost + lane cost per unit + expected delay cost per unit)
           + sum c[p,w,m] x holding cost per unit-month
subject to
    demand            cumulative: sum_{m'<=m} sum_o x[o,m'] - c[p,w,m] = sum_{m'<=m} requirement[p,w,m']
                      (c >= 0 is stock carried to the next month, so an early order covers later months)
    moq               x >= MOQ x y,  x <= monthly capacity x y
    supplier_capacity sum_w x[(s,p,w),m] <= capacity_per_month[s,p]
    lane_capacity     sum_p x[(s,p,w),m] <= weekly lane capacity x weeks per month
    lead_time         x = 0 for options slower than the reference lead time + slack
    budget            sum x x (unit cost + lane cost) <= budget
    risk_cap          (optional) units from high/critical-risk suppliers <= share x all units

When the hard model is infeasible, the live plan is re-solved with an explicit shortfall variable on each
demand row, priced at the product's list price (a lost sale). That model is feasible by construction;
its shortfall is reported next to the plan, never hidden.

Expected delay cost per unit = supplier late rate x mean days late when late x daily rate x unit cost,
with late rate and days measured on purchase orders before the plan starts (no look-ahead).
"""

from __future__ import annotations

import pandas as pd

from backend.app.optimization.solver import Model

HIGH_RISK = ("high", "critical")


def options(net: dict, req: pd.DataFrame, late: pd.DataFrame, risk: pd.DataFrame, pcfg: dict) -> pd.DataFrame:
    """Every supplier that makes the product and has an inbound lane to the warehouse, with its costs and
    lead time, and whether it passes the lead-time rule."""
    sp, lanes = net["supplier_products"], net["lanes"]
    inbound = lanes[lanes["leg"] == "inbound"][["route_id", "supplier_id", "to_wh", "carrier", "mode", "cost", "days",
                                                 "weekly_capacity"]].rename(columns={"to_wh": "warehouse_id"})
    pairs = req[["product_id", "warehouse_id"]].drop_duplicates()
    o = pairs.merge(sp, on="product_id").merge(inbound, on=["supplier_id", "warehouse_id"])
    o["lead_days"] = o["lead_time_days"] + o["days"]
    o = o.merge(late[["supplier_id", "late_rate", "expected_days_late"]], on="supplier_id", how="left")
    o["delay_cost"] = o["expected_days_late"].fillna(0) * pcfg["delay_cost_rate_per_day"] * o["unit_cost"]
    o["cash_cost"] = o["unit_cost"] + o["cost"]
    o["total_cost"] = o["cash_cost"] + o["delay_cost"]
    o = o.merge(risk[["supplier_id", "risk_score", "risk_category"]], on="supplier_id", how="left")
    o["high_risk"] = o["risk_category"].isin(HIGH_RISK)
    o = o.merge(net["warehouses"][["warehouse_id", "holding_week"]], on="warehouse_id", how="left")
    prim = o[o["is_primary"]].groupby(["product_id", "warehouse_id"])["lead_days"].min().rename("ref_lead")
    anyl = o.groupby(["product_id", "warehouse_id"])["lead_days"].min().rename("min_lead")
    o = o.join(prim, on=["product_id", "warehouse_id"]).join(anyl, on=["product_id", "warehouse_id"])
    o["ref_lead"] = o["ref_lead"].fillna(o["min_lead"])      # no primary lane to this warehouse: fastest option
    o["lead_ok"] = o["lead_days"] <= o["ref_lead"] + pcfg["lead_time_slack_days"]
    o = o.drop(columns=["min_lead"]).sort_values(["product_id", "warehouse_id", "supplier_id"]).reset_index(drop=True)
    o["opt"] = [f"{r.supplier_id}_{r.product_id}_{r.warehouse_id}" for r in o.itertuples(index=False)]
    return o


def build(opts: pd.DataFrame, req: pd.DataFrame, pcfg: dict, budget: float | None,
          max_high_risk_share: float | None = None, drop_suppliers=(), shortfall_price: dict | None = None) -> Model:
    m = Model("procurement")
    months = sorted(req["month"].unique())
    weeks = pcfg["weeks_per_month"]
    o = opts[~opts["supplier_id"].isin(drop_suppliers)]
    x: dict[tuple, str] = {}
    for r in o.itertuples(index=False):
        for mo in months:
            xv = m.var(f"x|{r.opt}|{mo}", ub=r.capacity_per_month, integer=True, cost=r.total_cost)
            yv = m.var(f"y|{r.opt}|{mo}", ub=1, integer=True)
            x[(r.opt, mo)] = xv
            m.add("moq", f"min {r.opt} {mo}", {xv: 1, yv: -r.moq}, lb=0)
            m.add("moq", f"link {r.opt} {mo}", {xv: 1, yv: -r.capacity_per_month}, ub=0)
            if not r.lead_ok:
                m.add("lead_time", f"{r.opt} {mo}", {xv: 1}, ub=0)
    by_pw = {k: g for k, g in o.groupby(["product_id", "warehouse_id"])}
    rq = req.groupby(["product_id", "warehouse_id", "month"])["required"].sum()
    hold = opts.drop_duplicates("warehouse_id").set_index("warehouse_id")["holding_week"].to_dict()
    for (p, w) in sorted(set(zip(req["product_id"], req["warehouse_id"]))):
        g = by_pw.get((p, w))
        cum: dict[str, float] = {}
        cumreq = 0
        for mo in months:
            need = int(rq.get((p, w, mo), 0))
            cumreq += need
            if g is not None:
                for op in g["opt"]:
                    cum[x[(op, mo)]] = 1
            if shortfall_price is not None and need > 0:
                sv = m.var(f"s|{p}|{w}|{mo}", ub=need, cost=float(shortfall_price.get(p, 0.0)))
                cum[sv] = 1
            cv = m.var(f"c|{p}|{w}|{mo}", cost=float(hold.get(w, 0.0)) * weeks)
            m.add("demand", f"p{p} w{w} {mo}", {**cum, cv: -1}, lb=cumreq, ub=cumreq)
    for mo in months:
        for (s, p), g in o.groupby(["supplier_id", "product_id"]):
            m.add("supplier_capacity", f"s{s} p{p} {mo}", {x[(op, mo)]: 1 for op in g["opt"]},
                  ub=int(g["capacity_per_month"].iloc[0]))
        for rid, g in o.groupby("route_id"):
            m.add("lane_capacity", f"route {rid} {mo}", {x[(op, mo)]: 1 for op in g["opt"]},
                  ub=float(g["weekly_capacity"].iloc[0]) * weeks)
    if budget is not None:
        m.add("budget", "total spend", {x[(r.opt, mo)]: r.cash_cost for r in o.itertuples(index=False) for mo in months},
              ub=budget)
    if max_high_risk_share is not None:
        m.add("risk_cap", "high-risk share",
              {x[(r.opt, mo)]: (1 - max_high_risk_share) if r.high_risk else -max_high_risk_share
               for r in o.itertuples(index=False) for mo in months}, ub=0)
    return m


def plan_from(values: dict[str, float], opts: pd.DataFrame) -> pd.DataFrame:
    meta = opts.set_index("opt")
    rows = []
    for k, v in values.items():
        if k.startswith("x|") and v > 0.5:
            _, op, mo = k.split("|")
            r = meta.loc[op]
            rows.append({"supplier_id": int(r["supplier_id"]), "product_id": int(r["product_id"]),
                         "warehouse_id": int(r["warehouse_id"]), "route_id": int(r["route_id"]), "month": mo,
                         "units": int(round(v))})
    return pd.DataFrame(rows, columns=["supplier_id", "product_id", "warehouse_id", "route_id", "month", "units"])


def shortfall_from(values: dict[str, float]) -> pd.DataFrame:
    rows = []
    for k, v in values.items():
        if k.startswith("s|") and v > 0.5:
            _, p, w, mo = k.split("|")
            rows.append({"product_id": int(p), "warehouse_id": int(w), "month": mo, "units": int(round(v))})
    return pd.DataFrame(rows, columns=["product_id", "warehouse_id", "month", "units"])


def baseline_live(opts: pd.DataFrame, req: pd.DataFrame) -> pd.DataFrame:
    """Current rule for a live order: the primary supplier (cheapest lane if it has none to this warehouse,
    the cheapest option overall if the product has no primary lane), order quantity rounded up to its MOQ."""
    rows = []
    for r in req.itertuples(index=False):
        g = opts[(opts["product_id"] == r.product_id) & (opts["warehouse_id"] == r.warehouse_id)]
        if g.empty:
            continue
        pick = g[g["is_primary"]]
        pick = (pick if len(pick) else g).sort_values("cash_cost").iloc[0]
        rows.append({"supplier_id": int(pick["supplier_id"]), "product_id": r.product_id, "warehouse_id": r.warehouse_id,
                     "route_id": int(pick["route_id"]), "month": r.month, "units": int(max(r.required, pick["moq"]))})
    return pd.DataFrame(rows, columns=["supplier_id", "product_id", "warehouse_id", "route_id", "month", "units"])


def coverage(plan: pd.DataFrame, req: pd.DataFrame) -> pd.DataFrame:
    """Per product, warehouse and month: requirement, units received, units met on time (earlier
    surplus counts) and stock carried to the next month."""
    months = sorted(set(req["month"]) | set(plan["month"]))
    rq = req.groupby(["product_id", "warehouse_id", "month"])["required"].sum()
    got = plan.groupby(["product_id", "warehouse_id", "month"])["units"].sum()
    rows = []
    for (p, w) in sorted(set(zip(req["product_id"], req["warehouse_id"]))):
        stock = 0.0
        for mo in months:
            need = float(rq.get((p, w, mo), 0)); stock += float(got.get((p, w, mo), 0))
            met = min(need, stock); stock -= met
            rows.append({"product_id": p, "warehouse_id": w, "month": mo, "required": need, "met": met, "carry": stock})
    return pd.DataFrame(rows)


def evaluate(plan: pd.DataFrame, req: pd.DataFrame, opts: pd.DataFrame, weeks_per_month: float = 4.345) -> dict:
    """Cost, service and risk of a plan priced on the same price list (FR-F-5)."""
    key = ["supplier_id", "product_id", "warehouse_id"]
    p = plan.merge(opts[key + ["unit_cost", "cost", "delay_cost", "lead_days", "risk_score", "high_risk"]],
                   on=key, how="left")
    units = int(p["units"].sum())
    cov = coverage(plan, req)
    hold = opts.drop_duplicates("warehouse_id").set_index("warehouse_id")["holding_week"]
    holding = float((cov["carry"] * cov["warehouse_id"].map(hold).fillna(0) * weeks_per_month).sum())
    procurement = float((p["units"] * p["unit_cost"]).sum())
    transport = float((p["units"] * p["cost"]).sum())
    delay = float((p["units"] * p["delay_cost"]).sum())
    last = cov.sort_values("month").groupby(["product_id", "warehouse_id"]).tail(1)
    return {"units": units, "orders": int(len(p)), "suppliers_used": int(p["supplier_id"].nunique()),
            "procurement_cost": round(procurement, 2), "transport_cost": round(transport, 2),
            "expected_delay_cost": round(delay, 2), "holding_cost": round(holding, 2),
            "total_cost": round(procurement + transport + delay + holding, 2),
            "cash_cost": round(procurement + transport, 2),
            "fill_rate": round(float(cov["met"].sum() / cov["required"].sum()), 4) if cov["required"].sum() else 1.0,
            "units_over_requirement": int(round(last["carry"].sum())),
            "avg_lead_days": round(float((p["units"] * p["lead_days"]).sum() / units), 2) if units else None,
            "risk_score_weighted": round(float((p["units"] * p["risk_score"].fillna(0)).sum() / units), 2) if units else None,
            "high_risk_share": round(float(p.loc[p["high_risk"].fillna(False).astype(bool), "units"].sum() / units), 4)
            if units else 0.0}
