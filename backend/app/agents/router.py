"""Orchestrator logic: classify a question into a task type (FR-G-1) and plan registered tool calls (FR-G-2).

The LLM proposes {task_type, steps, needs_action} as JSON. Its plan is checked against the registry and the
tools' argument models; anything unusable is repaired or dropped, and if nothing usable is left the rule-based
classifier and plan are used instead. The rules also run when Groq is unavailable, so the agents work offline.
"""

from __future__ import annotations

import json
import re

from pydantic import ValidationError

from backend.app.agents.tools import REGISTRY

TASK_TYPES = ["lookup", "diagnosis", "prediction", "forecast", "graph", "optimization", "simulation", "policy",
              "report"]

_RULES: list[tuple[str, re.Pattern]] = [
    ("report", re.compile(r"\b(report|briefing|overview|executive summary|state of the supply chain)\b", re.I)),
    ("simulation", re.compile(r"\b(what[- ]if|scenario|if we (lose|lost|cut)|lose (supplier|carrier|cr-)|"
                              r"budget (cut|is cut)|demand (rises|increases|grows|\+|spike|shock)|"
                              r"(becomes?|goes|went|is) (unavailable|down|offline)|lead times? (increases?|rises?|grows?|goes up)|"
                              r"(transport|freight|shipping) costs? (increases?|rises?|goes up|falls?|drops?))", re.I)),
    ("policy", re.compile(r"\b(contract|agreement|policy|policies|clause|penalt|notice period|payment terms|"
                          r"escalat\w*|who (must )?approves?|sla|claims?|terms? (of|for|with)|minimum order quantity)",
                          re.I)),
    ("optimization", re.compile(r"\b(optimi[sz]\w*|purchase plan|proposals?|cheapest|cost saving|allocate|"
                                r"transfer plan|replan|sourcing plan)", re.I)),
    ("forecast", re.compile(r"\b(forecast\w*|next (week|month|quarter|\d+ (days|weeks))|expected demand|"
                            r"demand for)\b", re.I)),
    ("graph", re.compile(r"\b(network|single point|critical nodes?|bottleneck|depend\w*|articulation|"
                         r"if .{1,30} fails?|most critical)\b", re.I)),
    ("prediction", re.compile(r"\b(predict\w*|likely to (be late|arrive late|stock ?out)|delay risk|at risk|"
                              r"probability|stockout risk|will .{1,30} be late)\b", re.I)),
    ("diagnosis", re.compile(r"\b(why|cause\w*|driv\w*|declin\w*|drop\w*|worse\w*|trend\w*|explain\w*)\b", re.I)),
]
_ACTION = re.compile(r"\b(should (we|i)|what (should|do) we do|recommend\w*|action\w*|next steps?|approv\w*|"
                     r"escalat\w*|reorder|fix|mitigat\w*)\b", re.I)
_SUPPLIER = re.compile(r"\bS-?(1\d\d)\b", re.I)
_SITE = re.compile(r"\b((?:WH|DC)-[A-Z]{3})\b", re.I)
_CARRIER = re.compile(r"\b(CR-[A-Z]{3,6})\b", re.I)
_PRODUCT = re.compile(r"\bproduct\s+(\d{2,5})\b", re.I)
_SHIPMENT = re.compile(r"\b(?:shipment|order)\s*(?:no\.?|number|id)?\s*#?\s*(\d{1,9})\b", re.I)
_PCT = re.compile(r"(-|\+)?\s*(\d+(?:\.\d+)?)\s*(?:%|percent\b)", re.I)
_DAYS = re.compile(r"(\d{1,3})\s*(?:more\s+)?days?\b", re.I)
_ROUTE = re.compile(r"\broute\s+(\d{1,5})\b", re.I)
_DOWN = re.compile(r"\b(drops?|falls?|decreases?|declines?|cuts?|lower|reduc\w*|shrinks?)\b", re.I)


_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
          "ten": 10, "fourteen": 14, "fifteen": 15, "twenty": 20, "thirty": 30}


def shock_rules(q: str, e: dict) -> dict | None:
    """One what-if shock read from the question, as simulate_scenario arguments; None if none is clear."""
    q = re.sub(r"\b(one|two|three|four|five|six|seven|eight|nine|ten|fourteen|fifteen|twenty|thirty)\b",
               lambda m: str(_WORDS[m.group(1).lower()]), q, flags=re.I)
    ql = q.lower()
    pm = _PCT.search(q)
    pct = None
    if pm:
        pct = float(pm.group(2)) * (-1 if pm.group(1) == "-" or _DOWN.search(q) else 1)
    if re.search(r"lead[- ]times?", ql) and (dm := _DAYS.search(q)):
        days = int(dm.group(1)) * (-1 if _DOWN.search(q) else 1)
        return {"shock": "lead_time_change", "days": days, **({"supplier_code": e["supplier_code"]} if "supplier_code" in e else {})}
    if re.search(r"transport|freight|shipping cost", ql) and pct is not None:
        return {"shock": "transport_cost_change", "pct": pct}
    if "demand" in ql and pct is not None:
        return {"shock": "demand_change", "pct": pct}
    if "carrier" in e:
        return {"shock": "route_unavailable", "carrier": e["carrier"]}
    if m := _ROUTE.search(q):
        return {"shock": "route_unavailable", "route_id": int(m.group(1))}
    if re.search(r"unavailable|lose|lost|fails?|goes down|shut|out of business|bankrupt", ql):
        if "supplier_code" in e:
            return {"shock": "supplier_unavailable", "supplier_code": e["supplier_code"]}
        if re.search(r"(primary|main|largest|biggest|top) supplier", ql):
            return {"shock": "supplier_unavailable", "supplier_code": "top_volume"}
    return None


_MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december")
_METRIC_WORDS = ((r"\bsales\b|revenue|turnover", "sales_net"), (r"on[- ]time", "otd_pct"), (r"average delay", "avg_delay_days_late"),
                 (r"how many .*\b(late|delayed)\b(?! (more|over))", "delayed_shipments"), (r"how many (shipments|orders)(?!.*delay)", "total_shipments"))


def _named_period(ql: str) -> dict:
    """month_from and month_to for the months and years a question names ('August 2017', 'in 2016')."""
    found = [f"{y}-{_MONTHS.index(m) + 1:02d}" for m, y in re.findall(rf"\b({'|'.join(_MONTHS)})\s+(20\d\d)\b", ql)]
    if not found and (y := re.search(r"\b(20\d\d)\b", ql)):
        found = [f"{y.group(1)}-01", f"{y.group(1)}-12"]
    return {"month_from": min(found), "month_to": max(found)} if found else {}


def classify_rules(q: str) -> str:
    for t, rx in _RULES:
        if rx.search(q):
            return t
    return "lookup"


def needs_action_rules(q: str) -> bool:
    return bool(_ACTION.search(q))


def _entities(q: str, product_names: list[str]) -> dict:
    e: dict = {}
    if m := _SUPPLIER.search(q):
        e["supplier_code"] = f"S-{m.group(1)}"
    if m := _SITE.search(q):
        e["warehouse_code"] = m.group(1).upper()
    if m := _CARRIER.search(q):
        e["carrier"] = m.group(1).upper()
    if m := _PRODUCT.search(q):
        e["product_id"] = int(m.group(1))
    else:
        for n in sorted(product_names, key=len, reverse=True):
            if re.search(r"\b" + re.escape(n) + r"s?\b", q, re.I):
                e["product_name"] = n
                break
    return e


def plan_rules(q: str, task: str, product_names: list[str], cfg: dict) -> list[dict]:
    e, ql = _entities(q, product_names), q.lower()
    steps: list[dict] = []
    ship = _SHIPMENT.search(q)
    if ship and not re.search(r"purchase order", ql):
        return [{"tool": "shipment_status", "args": {"number": int(ship.group(1))}}]
    period = _named_period(ql)
    late = re.search(r"\b(?:late|delayed)\b.*?\b(?:more than|over) (\d+) (days?|hours?)", ql)
    by = next((g for k, g in (("market", "market"), ("europe|latam|usca|pacific asia|africa|region", "market"), ("shipping mode", "shipping_mode"),
                              ("warehouse", "warehouse"), ("carrier", "carrier")) if re.search(k, ql)), None)
    if late or (by and "supplier_code" not in e and re.search(r"\b(late|delay\w*|on[- ]time)\b", ql) and not re.search(r"predict|risk|alert", ql)):
        n = None if not late else int(late.group(1)) // (24 if late.group(2).startswith("hour") else 1)
        return [{"tool": "delivery_performance", "args": {**period, **({"group_by": by} if by else {}), **({"late_by_more_than_days": n} if n is not None else {})}}]
    if period and "supplier_code" not in e and (metric := next((m for k, m in _METRIC_WORDS if re.search(k, ql)), None)):
        return [{"tool": "kpi_trend", "args": {"metric": metric, **period}}]
    if re.search(r"\balerts?\b", ql) and task in ("lookup", "diagnosis", "prediction"):
        sev = next((s for s in ("critical", "high", "medium", "low") if s in ql), None)
        typ = next((t for k, t in (("stockout", "stockout_risk"), ("stock out", "stockout_risk"), ("capacity", "warehouse_capacity"),
                                   ("deteriorat", "supplier_deterioration"), ("spike", "demand_spike"),
                                   ("concentration", "supplier_concentration"), ("sole", "supplier_concentration"),
                                   ("route", "route_disruption"), ("lane", "route_disruption"),
                                   ("shipment", "shipment_delay"), ("late", "shipment_delay")) if k in ql), None)
        steps = [{"tool": "active_alerts", "args": {k: v for k, v in (("severity", sev), ("alert_type", typ)) if v}}]
    elif task == "policy":
        steps = [{"tool": "search_documents", "args": {"question": q[:400]}}]
    elif task == "simulation" and (sk := shock_rules(q, e)) is not None:
        steps = [{"tool": "simulate_scenario", "args": sk}]
    elif task == "simulation":
        key = e.get("carrier") or next((k for k in ("budget", "demand", "risk", "fastest", "delay cost", "lead-time",
                                                    "largest supplier") if k in ql), None)
        steps = [{"tool": "scenario_results", "args": {"name_contains": key} if key else {}}]
    elif task == "optimization":
        rt = "transfer" if "transfer" in ql else ("purchase_order" if re.search(r"purchase|order", ql) else None)
        steps = [{"tool": "optimization_summary", "args": {}},
                 {"tool": "pending_proposals", "args": {"rec_type": rt} if rt else {}}]
    elif task == "forecast":
        a = {k: e[k] for k in ("product_id", "product_name", "warehouse_code") if k in e}
        if m := re.search(r"next (\d{1,2}) weeks?", ql):
            a["horizon_days"] = min(91, max(7, 7 * int(m.group(1))))
        steps = ([{"tool": "demand_forecast", "args": a}] if ("product_id" in a or "product_name" in a)
                 else [{"tool": "inventory_risk", "args": {k: v for k, v in a.items() if k == "warehouse_code"}}])
    elif task == "graph":
        nt = next((t for t in ("supplier", "carrier", "warehouse", "region") if t in ql), None)
        nt = "dc" if re.search(r"\bdcs?\b|distribution cent", ql) else nt
        steps = [{"tool": "network_critical_nodes", "args": {"node_type": nt} if nt else {}}]
    elif task == "prediction":
        if re.search(r"stock", ql):
            steps = [{"tool": "inventory_risk", "args": {k: e[k] for k in ("warehouse_code",) if k in e}}]
        else:
            gb = next((g for k, g in (("mode", "shipping_mode"), ("market", "market"), ("warehouse", "warehouse"))
                       if k in ql), "risk_band")
            steps = [{"tool": "shipment_delay_risk", "args": {"group_by": gb}}]
    elif task == "diagnosis":
        if "supplier_code" in e:
            steps = [{"tool": "supplier_performance", "args": {"supplier_code": e["supplier_code"]}},
                     {"tool": "supplier_risk", "args": {"supplier_code": e["supplier_code"]}}]
        else:
            steps = [{"tool": "kpi_trend", "args": {"metric": "otd_pct", "months": 12}},
                     {"tool": "shipment_delay_risk", "args": {"group_by": "shipping_mode"}}]
    elif task == "report":
        steps = [{"tool": t, "args": {}} for t in cfg["task_types"]["report"]]
    else:                                                    # lookup
        if "supplier_code" in e:
            steps = [{"tool": "supplier_risk", "args": {"supplier_code": e["supplier_code"]}}]
        elif re.search(r"supplier", ql):
            steps = [{"tool": "supplier_risk", "args": {"top_n": 5}}]
        elif re.search(r"inventory|stock|reorder", ql):
            steps = [{"tool": "inventory_risk", "args": {k: e[k] for k in ("warehouse_code",) if k in e}}]
        elif re.search(r"late|on[- ]time|deliver|shipment", ql):
            steps = [{"tool": "kpi_summary", "args": {"group": "delivery"}}]
        else:
            steps = [{"tool": "kpi_summary", "args": {}}]
    return steps[: cfg["limits"]["max_plan_steps"]]


def _fit_args(tool: str, args: dict) -> dict | None:
    """Arguments that pass the tool's model: drop fields that fail; None if still invalid."""
    model = REGISTRY[tool].args
    args = {k: v for k, v in (args or {}).items() if v is not None and k in model.model_fields}
    for _ in range(len(args) + 1):
        try:
            model(**args)
            return args
        except ValidationError as e:
            bad = {str(x["loc"][0]) for x in e.errors() if x["loc"]}
            if not bad & set(args):
                return None
            args = {k: v for k, v in args.items() if k not in bad}
    return None


def check_plan(raw: list, cfg: dict) -> tuple[list[dict], list[str]]:
    steps: list[dict] = []
    notes: list[str] = []
    for s in raw if isinstance(raw, list) else []:
        if not isinstance(s, dict):
            continue
        tool = s.get("tool")
        if tool not in REGISTRY or REGISTRY[tool].writes:
            notes.append(f"planner asked for unknown or write tool {tool!r}; dropped")
            continue
        given = s.get("args")
        a = _fit_args(tool, given if isinstance(given, dict) else {})
        if a is None:
            notes.append(f"planner arguments for {tool} unusable; dropped")
            continue
        if a != (given or {}):
            lost = {k: v for k, v in given.items() if k not in a and v is not None} if isinstance(given, dict) else given
            notes.append(f"planner arguments for {tool} repaired" + (f"; the result does NOT take into account {json.dumps(lost, default=str)[:200]}" if lost else ""))
        if {"tool": tool, "args": a} not in steps:
            steps.append({"tool": tool, "args": a})
    return steps[: cfg["limits"]["max_plan_steps"]], notes


def fit_question(plan: list[dict], q: str) -> tuple[list[dict], list[str]]:
    """Correct what the planner often gets wrong: a month or year the question names but the plan lost, and a market
    asked for with a tool that only knows all markets together."""
    ql = q.lower()
    period, market = _named_period(ql), re.search(r"\b(europe|latam|usca|africa|pacific asia)\b", ql)
    out, notes = [], []
    for s in plan:
        tool, args = s["tool"], dict(s["args"])
        if market and tool == "kpi_trend" and args.get("metric") in ("otd_pct", "delayed_shipments", "avg_delay_days", "total_shipments"):
            tool, args = "delivery_performance", {**{k: v for k, v in args.items() if k.startswith("month_")}, "group_by": "market"}
        if market and tool == "delivery_performance" and args.get("group_by", "none") in ("none", "region"):
            args["group_by"] = "market"
        if period and "month_from" in REGISTRY[tool].args.model_fields and not args.get("month_from"):
            args = {**args, **period}
        if args != s["args"] or tool != s["tool"]:
            notes.append(f"plan fitted to the question: {tool} {json.dumps(args, default=str)}")
        if {"tool": tool, "args": args} not in out:
            out.append({"tool": tool, "args": args})
    return out, notes


ROUTER_SYSTEM = """You are the orchestrator of NEXUS, a supply chain risk assistant. Classify the user's question
and plan which registered tools to call. You cannot write SQL or call anything that is not in the tool list.

Task types: lookup, diagnosis, prediction, forecast, graph, optimization, simulation, policy, report.
- policy: contracts, carrier agreements, internal policies (use search_documents)
- graph: network criticality, dependencies, what fails if a node fails
- simulation: what-if questions; run simulate_scenario with one shock (scenario_results lists stored ones)
- open risk alerts: active_alerts
- sales, late or on-time deliveries month by month: kpi_trend, with month_from and month_to when a month or year is named
- late deliveries by market, region, mode, warehouse or carrier, or more than N days late: delivery_performance
- one shipment or order by number: shipment_status
- stock, reorder point or safety stock: inventory_risk, with product_name or product_id when a product is named
- optimization: purchase/transfer plans, proposals, cost of plans

Reply with JSON only, no prose:
{"task_type": "<one type>", "needs_action": <true if the user asks what to do, for a recommendation,
 approval or escalation>, "steps": [{"tool": "<name>", "args": {...}}]}
Use at most 4 steps, only the tools listed, only the arguments each tool defines. Supplier codes look like S-115,
sites like WH-MEX or DC-SIN, carriers like CR-OCEAN."""


def _signature(tool) -> str:
    """Compact one-line signature, e.g. supplier_risk(supplier_code?: str, top_n?: int 1-37) - description."""
    parts = []
    for name, f in tool.args.model_fields.items():
        ann = str(f.annotation)
        if "Literal" in ann:
            typ = "|".join(re.findall(r"'([^']+)'", ann))
        elif "float" in ann:
            typ = "number"
        elif "int" in ann:
            lo = next((m.ge for m in f.metadata if getattr(m, "ge", None) is not None), None)
            hi = next((m.le for m in f.metadata if getattr(m, "le", None) is not None), None)
            typ = f"int {lo}-{hi}" if lo is not None and hi is not None else "int"
        else:
            typ = "str"
        parts.append(f"{name}{'' if f.is_required() else '?'}: {typ}")
    return f"{tool.name}({', '.join(parts)}) - {tool.description}"


def router_messages(question: str, role: str) -> list[dict]:
    tools = "\n".join(_signature(t) for t in REGISTRY.values() if not t.writes)
    return [{"role": "system", "content": ROUTER_SYSTEM + "\n\nTools (? = optional argument):\n" + tools},
            {"role": "user", "content": f"User role: {role}\nQuestion: {question}"}]


def parse_json(s: str) -> dict | None:
    s = s.strip()
    m = re.search(r"\{.*\}", s, re.S)
    if not m:
        return None
    try:
        d = json.loads(m.group(0))
        return d if isinstance(d, dict) else None
    except json.JSONDecodeError:
        return None
