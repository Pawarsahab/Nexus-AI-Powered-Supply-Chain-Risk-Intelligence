"""Registered, typed, read-only tools for the NEXUS agents (FR-G-2, FR-G-3, FR-G-8).

Every tool has a pydantic argument model (the planner can only call a tool by name with arguments that pass the
model), runs fixed parameterised SQL or a function from an earlier phase, and returns a `ToolResult` whose rows
are checked before any agent sees them: not empty (unless empty is a valid answer), and numeric fields inside
their documented ranges. The LLM never writes SQL. The only tool that writes, `request_review`, adds a row to
app.approval_requests (a request for a person to look at something); no tool changes an operational table.
`simulate_scenario` (Phase 12) stores its result in app.scenario_simulations, an analysis record that is reused
when the same scenario is asked again.

`run_tool` gives every other tool an engine that connects as the nexus_readonly role (NFR-SEC-3), so a tool
cannot write, or read user accounts, even if its SQL were wrong. The document search uses the caller's engine
only to log the question.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator
from sqlalchemy import Engine, text

from backend.app.database.session import get_agent_engine

ORIGIN_NOTE = {
    "real": "real DataCo data",
    "synthetic": "SYNTHETIC supply-side data (Phase 3)",
    "derived": "derived by NEXUS models from real and synthetic data",
    "mixed": "mix of real demand and synthetic supply data",
}


class ToolError(RuntimeError):
    pass


@dataclass
class ToolResult:
    tool: str
    rows: list[dict]
    data_origin: str
    notes: list[str] = field(default_factory=list)
    as_of: str | None = None

    def compact(self, max_rows: int = 12) -> dict:
        return {"tool": self.tool, "data_origin": self.data_origin, "as_of": self.as_of, "notes": self.notes,
                "rows": self.rows[:max_rows], "rows_total": len(self.rows)}


@dataclass
class Tool:
    name: str
    description: str
    args: type[BaseModel]
    fn: Callable[..., ToolResult]
    ranges: dict[str, tuple[float, float]] = field(default_factory=dict)
    allow_empty: bool = False
    writes: bool = False
    needs_write_engine: bool = False            # stores a record of its own (a scenario run or a review request)

    def schema(self) -> dict:
        s = self.args.model_json_schema()
        return {"name": self.name, "description": self.description,
                "args": {k: {kk: vv for kk, vv in v.items() if kk in ("type", "enum", "description", "minimum",
                                                                         "maximum", "default", "anyOf")}
                         for k, v in s.get("properties", {}).items()}}


def _clean(v):
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
        return None
    if isinstance(v, dict):
        return {k: _clean(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_clean(x) for x in v]
    return v


def _rows(engine: Engine, sql: str, **p) -> list[dict]:
    with engine.connect() as c:
        return [{k: _clean(v) for k, v in r.items()} for r in c.execute(text(sql), p).mappings().all()]


def validate(tool: Tool, res: ToolResult) -> list[str]:
    """Problems with a tool result (FR-G-3); empty means it passes."""
    probs = []
    if not res.rows and not tool.allow_empty:
        probs.append("no rows returned")
    for i, r in enumerate(res.rows):
        for k, (lo, hi) in tool.ranges.items():
            v = r.get(k)
            if v is None:
                continue
            if not isinstance(v, (int, float)) or not (lo <= v <= hi):
                probs.append(f"row {i}: {k}={v} outside [{lo}, {hi}]")
    if res.data_origin not in ORIGIN_NOTE:
        probs.append(f"unknown data_origin {res.data_origin}")
    return probs


# ----------------------------------------------------------------------------------------------- arguments
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")


def _month(v, last: bool):
    """'2016-03', '2016-03-01', 'March 2016' and '2016' as YYYY-MM; anything else is refused."""
    s = str(v).strip().lower()
    if m := re.fullmatch(r"(20\d\d)-(0?[1-9]|1[0-2])(-\d\d)?", s):
        return f"{m[1]}-{int(m[2]):02d}"
    if m := re.fullmatch(r"([a-z]{3})[a-z]*[\s.,/_-]+(20\d\d)", s):
        if m[1] in _MONTHS:
            return f"{m[2]}-{_MONTHS.index(m[1]) + 1:02d}"
    if re.fullmatch(r"20\d\d", s):
        return f"{s}-{'12' if last else '01'}"
    raise ValueError("use YYYY-MM")


class Period(BaseModel):
    """A named month or year, e.g. month_from 2017-06 for June 2017, or 2017-01 and 2017-12 for the year."""
    model_config = {"extra": "forbid"}
    month_from: str | None = Field(None, description="first month, YYYY-MM, when the question names a month or year")
    month_to: str | None = Field(None, description="last month, YYYY-MM; omit for one month")

    @model_validator(mode="before")
    @classmethod
    def _only_a_year(cls, v):
        year = re.fullmatch(r"20\d\d", str(v.get("month_from") or "").strip()) if isinstance(v, dict) else None
        return {**v, "month_to": v["month_from"]} if year and not v.get("month_to") else v

    @field_validator("month_from", mode="before")
    @classmethod
    def _first(cls, v):
        return None if v in (None, "") else _month(v, False)

    @field_validator("month_to", mode="before")
    @classmethod
    def _last(cls, v):
        return None if v in (None, "") else _month(v, True)


_CODE = re.compile(r"^[A-Z]{1,3}-[A-Z0-9]{2,6}$")


class NoArgs(BaseModel):
    model_config = {"extra": "forbid"}


class KpiArgs(BaseModel):
    model_config = {"extra": "forbid"}
    group: Literal["all", "delivery", "procurement", "inventory", "risk", "network", "optimization"] = "all"


class TrendArgs(Period):
    metric: Literal["otd_pct", "delayed_shipments", "avg_delay_days_late", "sales_net", "total_shipments"] = "otd_pct"
    months: int = Field(12, ge=1, le=48)


class ShipmentArgs(BaseModel):
    model_config = {"extra": "forbid"}
    number: int = Field(..., ge=1, le=10**9, description="shipment or order number; both are the same in this data")


class SupplierRiskArgs(BaseModel):
    model_config = {"extra": "forbid"}
    supplier_code: str | None = Field(None, description="e.g. S-115; omit for the riskiest suppliers")
    top_n: int = Field(10, ge=1, le=37)
    category: Literal["low", "medium", "high", "critical"] | None = None

    @field_validator("supplier_code")
    @classmethod
    def _code(cls, v):
        if v is not None and not _CODE.match(v.strip().upper()):
            raise ValueError("supplier_code looks like S-115")
        return v.strip().upper() if v else v


class SupplierPerfArgs(Period):
    supplier_code: str = Field(..., description="e.g. S-115")
    months: int = Field(6, ge=1, le=36)

    @field_validator("supplier_code")
    @classmethod
    def _code(cls, v):
        if not _CODE.match(v.strip().upper()):
            raise ValueError("supplier_code looks like S-115")
        return v.strip().upper()


class DeliveryArgs(Period):
    group_by: Literal["none", "market", "region", "shipping_mode", "warehouse", "carrier"] = "none"
    late_by_more_than_days: int | None = Field(None, ge=0, le=60, description="also count shipments later than this; 48 hours = 2")

    @field_validator("group_by", mode="before")
    @classmethod
    def _alias(cls, v):
        return {"country": "region", "mode": "shipping_mode", None: "none"}.get(v, v)


class DelayRiskArgs(BaseModel):
    model_config = {"extra": "forbid"}
    group_by: Literal["risk_band", "shipping_mode", "market", "warehouse"] = "risk_band"

    @field_validator("group_by", mode="before")
    @classmethod
    def _alias(cls, v):
        return {"region": "market", "mode": "shipping_mode"}.get(v, v)


class ForecastArgs(BaseModel):
    model_config = {"extra": "forbid"}
    product_id: int | None = Field(None, ge=1)
    product_name: str | None = Field(None, max_length=80, description="e.g. 'Lawn mower', if no product_id")
    warehouse_code: str | None = Field(None, description="e.g. WH-MEX; omit for all warehouses")
    horizon_days: int = Field(91, ge=7, le=91)


class InventoryRiskArgs(BaseModel):
    model_config = {"extra": "forbid"}
    product_id: int | None = Field(None, ge=1)
    product_name: str | None = Field(None, max_length=80, description="when the question names a product")
    warehouse_code: str | None = None
    action: Literal["reorder", "ok", "not_served"] | None = "reorder"
    top_n: int = Field(10, ge=1, le=50)


class NetworkArgs(BaseModel):
    model_config = {"extra": "forbid"}
    node_type: Literal["supplier", "warehouse", "dc", "carrier", "region"] | None = None
    top_n: int = Field(10, ge=1, le=40)


class ProposalArgs(BaseModel):
    model_config = {"extra": "forbid"}
    rec_type: Literal["purchase_order", "transfer", "route"] | None = None
    top_n: int = Field(15, ge=1, le=50)


class ScenarioArgs(BaseModel):
    model_config = {"extra": "forbid"}
    name_contains: str | None = Field(None, description="part of a scenario name, e.g. 'CR-OCEAN' or 'budget'")


class AlertArgs(BaseModel):
    model_config = {"extra": "forbid"}
    alert_type: Literal["shipment_delay", "supplier_deterioration", "demand_spike", "stockout_risk",
                        "warehouse_capacity", "route_disruption", "supplier_concentration"] | None = None
    severity: Literal["low", "medium", "high", "critical"] | None = None
    supplier_code: str | None = Field(None, pattern=r"^S-\d{3}$", description="only alerts about this supplier")
    top_n: int = Field(10, ge=1, le=50)


class SimulateArgs(BaseModel):
    model_config = {"extra": "forbid"}
    shock: Literal["supplier_unavailable", "demand_change", "transport_cost_change", "route_unavailable",
                   "lead_time_change"]
    supplier_code: str | None = Field(None, pattern=r"^(S-\d{3}|top_volume)$",
                                      description="S-115, or top_volume for the largest supplier")
    pct: float | None = Field(None, ge=-90, le=300, description="percent change for demand or transport cost")
    days: int | None = Field(None, ge=-30, le=120, description="lead-time change in days")
    carrier: str | None = Field(None, pattern=r"^CR-[A-Z]+$")
    route_id: int | None = Field(None, ge=1)

    @model_validator(mode="after")
    def needs(self):
        need = {"supplier_unavailable": ("supplier_code",), "demand_change": ("pct",), "transport_cost_change": ("pct",),
                "lead_time_change": ("days",)}.get(self.shock, ())
        for k in need:
            if getattr(self, k) is None:
                raise ValueError(f"{self.shock} needs {k}")
        if self.shock == "route_unavailable" and (self.carrier is None) == (self.route_id is None):
            raise ValueError("route_unavailable needs exactly one of carrier or route_id")
        return self


class DocArgs(BaseModel):
    model_config = {"extra": "forbid"}
    question: str = Field(..., min_length=5, max_length=400)


class ReviewArgs(BaseModel):
    model_config = {"extra": "forbid"}
    action_type: Literal["review_purchase_proposals", "review_transfer_proposals", "review_supplier",
                         "review_inventory", "review_route", "review_alert", "other"]
    entity_id: str | None = Field(None, max_length=40)
    summary: str = Field(..., min_length=10, max_length=400)


# ----------------------------------------------------------------------------------------------- tools
_METRIC = {"otd_pct": "% of delivered orders that arrived on time", "delayed_shipments": "number of late shipments (any number of days late)",
           "avg_delay_days_late": "average days late of the late shipments", "sales_net": "net sales in USD, cancelled orders included",
           "total_shipments": "number of shipments"}


def kpi_summary(engine: Engine, a: KpiArgs, ctx: dict) -> ToolResult:
    from backend.app.analytics import kpis as K
    groups: dict[str, Callable] = {"delivery": K.shipment_kpis, "procurement": K.procurement_kpis, "inventory": K.inventory_kpis,
              "risk": K.supplier_risk_kpis, "network": K.network_kpis, "optimization": K.optimization_kpis}
    ks = K.all_kpis(engine) if a.group == "all" else groups[a.group](engine)
    rows = [{"key": k.key, "label": k.label, "value": _clean(k.value), "unit": k.unit, "data_origin": k.data_origin,
             "available": k.available, "note": k.note} for k in ks if k.available]
    origins = {r["data_origin"] for r in rows}
    return ToolResult("kpi_summary", rows, origins.pop() if len(origins) == 1 else "mixed",
                      ["KPIs over the full history unless the label says otherwise"])


def _period(month_from: str | None, month_to: str | None, months: int) -> dict:
    """Named months win over "the last n months"; one named month means that month only."""
    first, last = month_from or month_to, month_to or month_from
    if first and last and first > last:
        first, last = last, first
    return {"lo": f"{first}-01" if first else None, "hi": f"{last}-01" if last else None, "n": 48 if first else months}


def _total(rows: list[dict], col: str, what: str) -> list[str]:
    """The sum over the months shown, worked out here because the writer may not calculate."""
    vals = [r[col] for r in rows if r[col] is not None]
    return [f"total {what} over the {len(rows)} months shown: {round(sum(vals), 2):g}" if col != "sales_net"
            else f"total {what} over the {len(rows)} months shown: {sum(vals):.2f}"] if len(rows) > 1 else []


def kpi_trend(engine: Engine, a: TrendArgs, ctx: dict) -> ToolResult:
    col = a.metric                                         # whitelisted by the Literal type
    rows = _rows(engine, f"""SELECT order_month AS month, {col} AS value FROM analytics.v_kpi_monthly
                             WHERE (CAST(:lo AS date) IS NULL OR order_month BETWEEN CAST(:lo AS date) AND CAST(:hi AS date))
                             ORDER BY order_month DESC LIMIT :n""", **_period(a.month_from, a.month_to, a.months))
    if not rows:
        raise ToolError("no orders in those months; the data covers January 2015 to January 2018")
    rows.reverse()
    notes = [f"value = {_METRIC[col]}", "the data covers every month from January 2015 to January 2018; only the months asked for are shown",
             "October 2017 onwards is a different regime (limitation L4)"]
    if col in ("delayed_shipments", "sales_net", "total_shipments"):
        notes += _total([{col: r["value"]} for r in rows], col, _METRIC[col])
    return ToolResult("kpi_trend", rows, "real" if col != "transportation_cost_synthetic" else "synthetic", notes,
                      rows[-1]["month"] if rows else None)


def delivery_performance(engine: Engine, a: DeliveryArgs, ctx: dict) -> ToolResult:
    col = {"none": "'all shipments'", "market": "market", "region": "order_region", "shipping_mode": "shipping_mode",
           "warehouse": "warehouse_code", "carrier": "carrier_code"}[a.group_by]          # whitelisted by the Literal type
    days = a.late_by_more_than_days
    extra = ", count(*) FILTER (WHERE NOT is_cancelled AND delay_days > :d) AS late_by_more_than_the_days_asked" if days is not None else ""
    p = _period(a.month_from, a.month_to, 48)
    p.pop("n")
    rows = _rows(engine, f"""
        SELECT {col} AS {a.group_by if a.group_by != 'none' else 'scope'}, count(*) AS shipments, count(*) FILTER (WHERE is_cancelled) AS cancelled,
               count(*) FILTER (WHERE is_late = 1) AS late_shipments,
               round(100.0 * count(*) FILTER (WHERE NOT is_cancelled AND is_late = 0) / nullif(count(*) FILTER (WHERE NOT is_cancelled), 0), 2) AS on_time_pct,
               round(avg(delay_days) FILTER (WHERE is_late = 1), 2) AS avg_days_late{extra}
        FROM analytics.v_shipments
        WHERE (CAST(:lo AS date) IS NULL OR order_month BETWEEN CAST(:lo AS date) AND CAST(:hi AS date))
        GROUP BY 1 ORDER BY on_time_pct NULLS LAST, 1""", **p, **({"d": days} if days is not None else {}))
    if not rows or not rows[0]["shipments"]:
        raise ToolError("no orders in those months; the data covers January 2015 to January 2018")
    when = f"orders placed {p['lo'][:7]} to {p['hi'][:7]}" if p["lo"] else "orders placed January 2015 to January 2018"
    return ToolResult("delivery_performance", rows, "mixed" if a.group_by in ("warehouse", "carrier") else "real",
                      [when, "every shipment has an outcome: none is still pending", "shipping mode explains almost all lateness; no other cause is recorded (limitation L12)",
                       *([f"late_by_more_than_the_days_asked = more than {days} days late"] if days is not None else [])])


def shipment_status(engine: Engine, a: ShipmentArgs, ctx: dict) -> ToolResult:
    rows = _rows(engine, """
        SELECT shipment_id, order_id, order_date, shipping_mode, promised_date, actual_date, delivery_status, delay_days,
               is_cancelled, market, dest_country, warehouse_code, carrier_code
        FROM analytics.v_shipments WHERE shipment_id = :n OR order_id = :n ORDER BY shipment_id LIMIT 5""", n=a.number)
    if not rows:
        raise ToolError(f"there is no shipment or order {a.number}")
    return ToolResult("shipment_status", rows, "mixed",
                      ["real DataCo order and dates; warehouse and carrier are SYNTHETIC", "delay_days 0 or less means it was not late"],
                      rows[0]["order_date"])


def supplier_risk(engine: Engine, a: SupplierRiskArgs, ctx: dict) -> ToolResult:
    rows = _rows(engine, """
        SELECT s.code AS supplier_code, s.name, s.country, r.as_of_date, round(r.risk_score::numeric, 1) AS risk_score,
               r.risk_category, round(r.reliability_score::numeric, 1) AS reliability_score,
               round((r.components->>'otd')::numeric, 3) AS on_time_rate,
               round((r.components->>'spend_share')::numeric, 3) AS department_spend_share,
               (r.components->>'deteriorating')::boolean AS deteriorating,
               r.components->'score_label'->>'risk' AS risk_label, count(*) OVER () AS total_matching
        FROM analytics.supplier_risk_scores r JOIN core.suppliers s USING (supplier_id)
        WHERE r.as_of_date = (SELECT max(as_of_date) FROM analytics.supplier_risk_scores)
          AND (CAST(:code AS text) IS NULL OR s.code = :code)
          AND (CAST(:cat AS text) IS NULL OR r.risk_category = :cat)
        ORDER BY r.risk_score DESC, s.code LIMIT :n""", code=a.supplier_code, cat=a.category, n=a.top_n)
    return ToolResult("supplier_risk", rows, "derived",
                      ["risk score is labelled heuristic: it is not validated as a predictor of lateness (ADR 0004)",
                       "computed from SYNTHETIC purchase orders"], rows[0]["as_of_date"] if rows else None)


def supplier_performance(engine: Engine, a: SupplierPerfArgs, ctx: dict) -> ToolResult:
    rows = _rows(engine, """SELECT po_month AS month, purchase_orders, received_orders, round(otd_pct::numeric, 2) AS otd_pct,
                                   round(avg_delay_days_late::numeric, 2) AS avg_delay_days_late,
                                   round(fill_rate::numeric, 4) AS fill_rate, round(defect_rate::numeric, 4) AS defect_rate,
                                   round(spend::numeric, 2) AS spend
                            FROM analytics.v_supplier_po_performance WHERE supplier_code = :c
                              AND (CAST(:lo AS date) IS NULL OR po_month BETWEEN CAST(:lo AS date) AND CAST(:hi AS date))
                            ORDER BY po_month DESC LIMIT :n""", c=a.supplier_code, **_period(a.month_from, a.month_to, a.months))
    rows.reverse()
    return ToolResult("supplier_performance", rows, "synthetic",
                      ["purchase orders are SYNTHETIC", "months without a purchase order are left out",
                       *_total(rows, "purchase_orders", "purchase orders")],
                      rows[-1]["month"] if rows else None)


def shipment_delay_risk(engine: Engine, a: DelayRiskArgs, ctx: dict) -> ToolResult:
    key = {"risk_band": "p.risk_band", "shipping_mode": "s.shipping_mode", "market": "s.market",
           "warehouse": "s.warehouse_code"}[a.group_by]
    rows = _rows(engine, f"""
        WITH latest AS (
            SELECT p.* FROM ml.risk_predictions p JOIN ml.model_registry m USING (model_id)
            WHERE m.name = 'shipment_delay' AND p.batch_id = (
                SELECT p2.batch_id FROM ml.risk_predictions p2 JOIN ml.model_registry m2 USING (model_id)
                WHERE m2.name = 'shipment_delay' ORDER BY p2.predicted_at DESC LIMIT 1))
        SELECT {key} AS group_value, count(*) AS shipments, round(avg(p.probability)::numeric, 3) AS mean_late_probability,
               sum((p.risk_band IN ('high', 'critical'))::int) AS high_or_critical
        FROM latest p JOIN analytics.v_shipments s USING (shipment_id)
        GROUP BY 1 ORDER BY 3 DESC""")
    return ToolResult("shipment_delay_risk", rows, "derived",
                      ["model trained on the REAL late label; it adds little over the shipping-mode rule "
                       "(limitation L12, ADR 0003)", "latest scoring batch of the production model"])


def _forecast_warning(engine: Engine) -> list[str]:
    """What monitoring last concluded about the demand forecast, if it found a problem (Phase 15)."""
    r = _rows(engine, """SELECT decision, reasons FROM ml.monitoring_decisions WHERE model_name = 'demand_forecast'
                         ORDER BY as_of DESC, decided_at DESC LIMIT 1""")
    if not r or r[0]["decision"] not in ("stop_using", "retrain"):
        return []
    return ["WARNING, do not act on this forecast without checking it: " + "; ".join(r[0]["reasons"])]


def demand_forecast(engine: Engine, a: ForecastArgs, ctx: dict) -> ToolResult:
    pid = a.product_id
    if pid is None:
        if not a.product_name:
            raise ToolError("give product_id or product_name")
        hits = _rows(engine, """SELECT product_id FROM core.products WHERE name ILIKE :n
                                ORDER BY (product_id IN (SELECT product_id FROM ml.inventory_forecasts)) DESC, product_id""",
                     n=a.product_name.strip())
        if not hits:
            raise ToolError(f"no product named {a.product_name!r}")
        pid = hits[0]["product_id"]
    rows = _rows(engine, """
        SELECT f.product_id, w.code AS warehouse_code, f.forecast_origin, max(f.horizon_days) AS horizon_days,
               count(*) AS weeks, round(sum(f.yhat)::numeric, 1) AS forecast_units
        FROM ml.inventory_forecasts f JOIN core.warehouses w USING (warehouse_id)
        WHERE f.product_id = :p AND f.horizon_days <= :h
          AND f.forecast_origin = (SELECT max(forecast_origin) FROM ml.inventory_forecasts)
          AND (CAST(:wh AS text) IS NULL OR w.code = :wh)
        GROUP BY 1, 2, 3 ORDER BY 2""", p=pid, h=a.horizon_days,
        wh=a.warehouse_code.upper() if a.warehouse_code else None)
    if not rows:
        with engine.connect() as c:
            whs = c.execute(text("""SELECT DISTINCT w.code FROM ml.inventory_forecasts f JOIN core.warehouses w
                                    USING (warehouse_id) WHERE f.product_id = :p ORDER BY 1"""), {"p": pid}).scalars().all()
            have = c.execute(text("SELECT DISTINCT product_id FROM ml.inventory_forecasts ORDER BY 1")).scalars().all()
        if whs:
            raise ToolError(f"product {pid} has no forecast at {a.warehouse_code}; it is forecast at {list(whs)}")
        raise ToolError(f"there is no forecast for product {pid}; {len(have)} products have one")
    return ToolResult("demand_forecast", rows, "derived",
                      [*_forecast_warning(engine), "forecast_units = total units over the horizon (sum of weekly forecasts) of REAL demand, post-break regime; warehouse split is SYNTHETIC "
                       "allocation (ADR 0005)"], rows[0]["forecast_origin"] if rows else None)


def inventory_risk(engine: Engine, a: InventoryRiskArgs, ctx: dict) -> ToolResult:
    named = a.product_id is not None or a.product_name
    if named and not _rows(engine, """SELECT 1 FROM core.products WHERE product_id = :p OR rtrim(lower(name), 's') = rtrim(lower(CAST(:n AS text)), 's') LIMIT 1""",
                           p=a.product_id, n=(a.product_name or "").strip() or None):
        raise ToolError(f"there is no product {a.product_name or a.product_id}")
    rows = _rows(engine, """
        SELECT w.code AS warehouse_code, i.product_id, p.name AS product, i.action, round(i.on_hand::numeric) AS on_hand,
               round(i.on_order::numeric) AS on_order, round(i.reorder_point::numeric) AS reorder_point,
               round(i.safety_stock::numeric) AS safety_stock, round(i.stockout_probability::numeric, 3) AS stockout_probability,
               round(i.days_of_supply::numeric, 1) AS days_of_supply, i.as_of_date, count(*) OVER () AS total_matching
        FROM analytics.inventory_policy i JOIN core.warehouses w USING (warehouse_id) JOIN core.products p USING (product_id)
        WHERE i.as_of_date = (SELECT max(as_of_date) FROM analytics.inventory_policy)
          AND (CAST(:wh AS text) IS NULL OR w.code = :wh) AND (CAST(:act AS text) IS NULL OR i.action = :act)
          AND (CAST(:p AS int) IS NULL OR i.product_id = :p) AND (CAST(:pn AS text) IS NULL OR rtrim(lower(p.name), 's') = rtrim(lower(CAST(:pn AS text)), 's'))
        ORDER BY i.stockout_probability DESC NULLS LAST, w.code, i.product_id LIMIT :n""",
        wh=a.warehouse_code.upper() if a.warehouse_code else None, act=None if named else a.action, n=a.top_n,
        p=a.product_id, pn=None if a.product_id else (a.product_name or "").strip() or None)
    return ToolResult("inventory_risk", rows, "mixed",
                      [*_forecast_warning(engine), "real demand, SYNTHETIC stock levels", "stockout probability from the empirical forecast-error "
                       "distribution (ADR 0005)"], rows[0]["as_of_date"] if rows else None)


def network_critical_nodes(engine: Engine, a: NetworkArgs, ctx: dict) -> ToolResult:
    rows = _rows(engine, """
        SELECT node_key, node_type, label, criticality, units_lost, round(share_units_lost::numeric, 4) AS share_units_lost,
               round(value_lost::numeric, 2) AS value_lost, is_articulation_point, round(betweenness::numeric, 4) AS betweenness,
               as_of_date
        FROM analytics.network_node_metrics
        WHERE as_of_date = (SELECT max(as_of_date) FROM analytics.network_node_metrics)
          AND (CAST(:t AS text) IS NULL OR node_type = :t)
        ORDER BY units_lost DESC NULLS LAST, betweenness DESC LIMIT :n""", t=a.node_type, n=a.top_n)
    return ToolResult("network_critical_nodes", rows, "mixed",
                      ["units lost = real demand of the last 12 months that could no longer be reached if the node "
                       "failed; capacity not considered (ADR 0006)"], rows[0]["as_of_date"] if rows else None)


def optimization_summary(engine: Engine, a: NoArgs, ctx: dict) -> ToolResult:
    rows = _rows(engine, """
        SELECT DISTINCT ON (model, purpose) model, purpose, scenario, status, verified,
               round((baseline->>'total_cost')::numeric, 2) AS baseline_total_cost,
               round((optimized->>'total_cost')::numeric, 2) AS optimized_total_cost,
               round((optimized->>'high_risk_share')::numeric, 4) AS optimized_high_risk_share,
               diagnosis->'conflicting_groups' AS conflicting_groups, as_of_date
        FROM analytics.optimization_runs WHERE purpose IN ('replan', 'live')
        ORDER BY model, purpose, created_at DESC, run_id DESC""")
    return ToolResult("optimization_summary", rows, "mixed",
                      ["suppliers, prices and capacities are SYNTHETIC; demand is REAL (ADR 0007)"])


def pending_proposals(engine: Engine, a: ProposalArgs, ctx: dict) -> ToolResult:
    rows = _rows(engine, """
        SELECT r.rec_id, r.rec_type, s.code AS supplier_code, r.product_id, wf.code AS from_warehouse,
               wt.code AS to_warehouse, r.units, round(r.est_cost::numeric, 2) AS est_cost, r.detail->>'month' AS month,
               count(*) OVER () AS total_matching
        FROM analytics.optimization_recommendations r
        LEFT JOIN core.suppliers s USING (supplier_id)
        LEFT JOIN core.warehouses wf ON wf.warehouse_id = r.from_warehouse_id
        LEFT JOIN core.warehouses wt ON wt.warehouse_id = r.to_warehouse_id
        WHERE r.status = 'proposed' AND (CAST(:t AS text) IS NULL OR r.rec_type = :t)
        ORDER BY r.est_cost DESC NULLS LAST, r.rec_id LIMIT :n""", t=a.rec_type, n=a.top_n)
    return ToolResult("pending_proposals", rows, "derived",
                      ["proposals only: approving one needs an authorised role (FR-F-7)"])


def scenario_results(engine: Engine, a: ScenarioArgs, ctx: dict) -> ToolResult:
    rows = _rows(engine, """SELECT name, scenario_type, results->>'status' AS status,
                                   round(coalesce(results->'optimized'->>'total_cost',
                                                  results->'procurement'->'reoptimised'->>'total_cost')::numeric, 2) AS total_cost,
                                   round(coalesce((results->'optimized'->>'service_level')::numeric,
                                                  (results->'optimized'->>'fill_rate')::numeric,
                                                  (results->'routing'->'reoptimised'->>'service_level')::numeric), 4) AS service_or_fill,
                                   results->'conflicting_groups' AS conflicting_groups
                            FROM app.scenario_simulations
                            WHERE CAST(:q AS text) IS NULL OR name ILIKE '%' || :q || '%'
                            ORDER BY scenario_id""", q=a.name_contains)
    return ToolResult("scenario_results", rows, "mixed",
                      ["stored scenarios: Phase 9 optimisation runs and Phase 12 what-if runs (for a new what-if use "
                       "simulate_scenario)"])


def active_alerts(engine: Engine, a: AlertArgs, ctx: dict) -> ToolResult:
    rows = _rows(engine, """
        SELECT alert_id, alert_type, severity, round(priority, 2) AS priority, status, title, entity_id,
               recommended_action, as_of_date, occurrences, entity_type, count(*) OVER () AS total_matching
        FROM app.alerts
        WHERE status <> 'resolved' AND (CAST(:t AS text) IS NULL OR alert_type = :t)
          AND (CAST(:s AS text) IS NULL OR severity = :s) AND (CAST(:e AS text) IS NULL OR entity_id = :e)
        ORDER BY priority DESC, alert_id LIMIT :n""", t=a.alert_type, s=a.severity, e=a.supplier_code, n=a.top_n)
    by = _rows(engine, """SELECT entity_type, count(*) AS alerts, count(DISTINCT entity_id) AS entities FROM app.alerts
                          WHERE status <> 'resolved' AND (CAST(:t AS text) IS NULL OR alert_type = :t)
                            AND (CAST(:s AS text) IS NULL OR severity = :s) AND (CAST(:e AS text) IS NULL OR entity_id = :e)
                          GROUP BY 1 ORDER BY 2 DESC""", t=a.alert_type, s=a.severity, e=a.supplier_code)
    return ToolResult("active_alerts", rows, "mixed",
                      ["open and acknowledged alerts from the Phase 12 engine, highest priority first; supply-side "
                       "entities are SYNTHETIC", "alerts that match, by what they are about: "
                       + ("; ".join(f"{x['alerts']} about {x['entities']} different {x['entity_type']}(s)" for x in by) or "none")],
                      as_of=str(rows[0]["as_of_date"]) if rows else None)


_SHOCK_NAME = {"supplier_unavailable": "{supplier_code} unavailable", "demand_change": "Demand {pct:+g}%",
               "transport_cost_change": "Transport cost {pct:+g}%", "lead_time_change": "Lead time {days:+d} days",
               "route_unavailable": "{target} unavailable"}


def simulate_scenario(engine: Engine, a: SimulateArgs, ctx: dict) -> ToolResult:
    from backend.app.simulation.run import ScenarioError, simulate
    shock: dict = {"type": a.shock}
    if a.shock == "supplier_unavailable":
        shock["supplier"] = a.supplier_code
    elif a.shock in ("demand_change", "transport_cost_change"):
        shock["pct"] = a.pct
    elif a.shock == "lead_time_change":
        shock.update(days=a.days, supplier=a.supplier_code if a.supplier_code and a.supplier_code != "top_volume" else "all")
    else:
        shock.update({"carrier": a.carrier} if a.carrier else {"route": a.route_id})
    name = _SHOCK_NAME[a.shock].format(supplier_code=a.supplier_code, pct=a.pct or 0, days=a.days or 0,
                                       target=a.carrier or f"route {a.route_id}")
    try:
        r = simulate(engine, {"name": name, "shocks": [shock]}, reuse=True)
    except ScenarioError as e:
        raise ToolError(str(e)) from e
    rows = [{"kpi": x["kpi"], "baseline": x["baseline"], "scenario_plan_unchanged": x["scenario"],
             "reoptimised": x["reoptimised"], "better": x["better"]} for x in r["impact"]]
    return ToolResult("simulate_scenario", rows, "mixed",
                      [f"scenario: {r['resolved']}", f"status {r['status']} (re-optimised plans verified independently)",
                       "procurement and routing over Jul-Sep 2017, inventory at 2018-01-29; supply side SYNTHETIC",
                       "scenario_plan_unchanged = the current plan with the shock; reoptimised = solver re-run"])


def search_documents(engine: Engine, a: DocArgs, ctx: dict) -> ToolResult:
    from backend.app.rag.answer import ask
    from backend.app.rag.corpus import load_yaml
    from backend.app.rag.index import load_embedder
    cfg = ctx.setdefault("_rag_cfg", load_yaml("rag.yaml"))
    emb = ctx.setdefault("_rag_emb", load_embedder(cfg))
    ans = ask(engine, a.question, ctx["role"], cfg, emb, client=ctx.get("llm"), log_engine=ctx.get("_write_engine"),
              log=ctx.get("source", "user") == "user", source="agent")
    rows = [{"status": ans.status, "answer": ans.answer,
             "citations": [f"{c['doc_id']} §{c['section']}" for c in ans.citations]}]
    if ans.status in ("no_evidence", "refused_access"):
        rows[0]["answer"] = ""
    return ToolResult("search_documents", rows, "synthetic", ["documents are SYNTHETIC"])


def request_review(engine: Engine, a: ReviewArgs, ctx: dict) -> ToolResult:
    with engine.begin() as c:
        rid = c.execute(text("""INSERT INTO app.approval_requests (trace_id, requested_by_role, action_type, entity_id,
                                                                   summary, evidence)
                                VALUES (NULL, :r, :t, :e, :s, CAST(:ev AS jsonb)) RETURNING request_id"""),
                        {"r": ctx["role"], "t": a.action_type, "e": a.entity_id, "s": a.summary,
                         "ev": json.dumps({"question": ctx.get("question")})}).scalar_one()
    ctx.setdefault("review_requests", []).append(rid)
    return ToolResult("request_review", [{"request_id": rid, "status": "pending"}], "derived",
                      ["a person must review this request; nothing was changed"])


REGISTRY: dict[str, Tool] = {t.name: t for t in [
    Tool("kpi_summary", "Current business KPIs (delivery, procurement, inventory, supplier risk, network, "
         "optimisation) with definitions and data origin.", KpiArgs, kpi_summary),
    Tool("kpi_trend", "Monthly sales, shipments, late shipments, on-time % or average delay from real orders, January 2015 to "
         "January 2018. Use month_from/month_to for a named month or year.", TrendArgs, kpi_trend,
         {"value": (0, 1e12)}),
    Tool("delivery_performance", "Shipments, late shipments, on-time % and average days late in any period, in total or by market, region, "
         "shipping mode, warehouse or carrier; can count shipments more than N days late.", DeliveryArgs, delivery_performance,
         {"on_time_pct": (0, 100), "avg_days_late": (0, 100)}),
    Tool("shipment_status", "One shipment or order by its number: dates, delivery status, days late, carrier, warehouse.", ShipmentArgs,
         shipment_status),
    Tool("supplier_risk", "Latest supplier risk and reliability scores (0-100), riskiest first, or one supplier.",
         SupplierRiskArgs, supplier_risk, {"risk_score": (0, 100), "reliability_score": (0, 100),
                                           "on_time_rate": (0, 1), "department_spend_share": (0, 1)}),
    Tool("supplier_performance", "Monthly purchase-order performance of one supplier (on-time %, delay, fill, "
         "defects, spend).", SupplierPerfArgs, supplier_performance,
         {"otd_pct": (0, 100), "fill_rate": (0, 1.5), "defect_rate": (0, 1), "spend": (0, 1e12)}),
    Tool("shipment_delay_risk", "Predicted late-delivery risk of recent shipments, grouped by risk band, mode, "
         "market or warehouse.", DelayRiskArgs, shipment_delay_risk, {"mean_late_probability": (0, 1)}),
    Tool("demand_forecast", "Latest demand forecast for a product (units over the horizon), per warehouse.",
         ForecastArgs, demand_forecast, {"forecast_units": (0, 1e9), "weeks": (1, 13)}),
    Tool("inventory_risk", "Stock on hand, reorder point, safety stock and stockout probability per product and warehouse, riskiest first. action: reorder = below "
         "reorder point (default), ok = stocked enough, not_served = the site does not stock the product.",
         InventoryRiskArgs, inventory_risk, {"stockout_probability": (0, 1), "on_hand": (0, 1e9)}),
    Tool("network_critical_nodes", "Most critical network nodes (suppliers, warehouses, DCs, carriers, regions) by "
         "demand lost if they fail.", NetworkArgs, network_critical_nodes,
         {"share_units_lost": (0, 1), "units_lost": (0, 1e9)}),
    Tool("optimization_summary", "Latest verified optimisation runs: replan and live plans, cost baseline vs "
         "optimised, status.", NoArgs, optimization_summary),
    Tool("pending_proposals", "Purchase-order and transfer proposals waiting for human approval.", ProposalArgs,
         pending_proposals, {"units": (0, 1e9), "est_cost": (0, 1e12)}, allow_empty=True),
    Tool("scenario_results", "Stored what-if scenarios from the optimiser (budget cut, losing a supplier or "
         "carrier, demand +20%, fastest routes...).", ScenarioArgs, scenario_results),
    Tool("active_alerts", "Open risk alerts (late shipments, supplier deterioration, demand spikes, stockout risk, "
         "warehouse capacity, lane disruption, sole-source suppliers), highest priority first.", AlertArgs, active_alerts,
         {"priority": (0, 50), "occurrences": (1, 1e6)}, allow_empty=True),
    Tool("simulate_scenario", "Run a what-if: a supplier unavailable, demand or transport cost change by pct, a "
         "carrier or route unavailable, or lead time change by days. Returns cost, delivery time, service, inventory, "
         "dependency and risk: baseline vs plan unchanged vs re-optimised.", SimulateArgs, simulate_scenario,
         needs_write_engine=True),
    Tool("search_documents", "Answer a question about supplier contracts, carrier agreements or policies from "
         "the document library, with citations.", DocArgs, search_documents),
    Tool("request_review", "Ask a person to review something (e.g. pending purchase proposals or a risky "
         "supplier). Creates a pending approval request; changes nothing else.", ReviewArgs, request_review,
         writes=True, needs_write_engine=True),
]}


def run_tool(engine: Engine, name: str, args: dict, ctx: dict) -> ToolResult:
    """Validate arguments, run, validate the result. Raises ToolError with a reason the planner can read.
    `engine` is used only by tools that store a record; the others read through the nexus_readonly role."""
    tool = REGISTRY.get(name)
    if tool is None:
        raise ToolError(f"unknown tool {name}")
    try:
        a = tool.args(**(args or {}))
    except ValidationError as e:
        raise ToolError("invalid arguments: " + "; ".join(f"{'.'.join(map(str, x['loc']))}: {x['msg']}"
                                                          for x in e.errors())) from e
    ctx["_write_engine"] = engine
    res = tool.fn(engine if tool.needs_write_engine else get_agent_engine(), a, ctx)
    probs = validate(tool, res)
    if probs:
        raise ToolError("result failed validation: " + "; ".join(probs[:5]))
    return res
