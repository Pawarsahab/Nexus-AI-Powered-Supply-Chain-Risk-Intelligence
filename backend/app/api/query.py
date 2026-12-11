"""Shared list behaviour (FR-P-3, FR-P-4, FR-P-6): global filters, whitelisted sorting, pagination,
search, CSV export and the response envelope with data-origin labels.

Filter and sort names are matched against per-endpoint whitelists and turned into column names from
those whitelists only; values are always bound parameters (NFR-SEC-3).
"""

from __future__ import annotations

import csv
import io
import json
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from fastapi import Query
from fastapi.responses import StreamingResponse
from sqlalchemy import Engine, text

from backend.app.core.api_settings import get_api_settings
from backend.app.core.errors import ApiError


@dataclass
class GlobalFilters:
    """The Phase 1 global filters. Every list endpoint says which ones it applied and which it ignored."""
    date_from: date | None = None
    date_to: date | None = None
    market: str | None = None
    order_region: str | None = None
    shipping_mode: str | None = None
    customer_segment: str | None = None
    warehouse_id: int | None = None
    product_id: int | None = None
    supplier_id: int | None = None
    risk_category: str | None = None
    shipment_status: str | None = None

    def given(self) -> dict:
        return {k: v for k, v in self.__dict__.items() if v is not None}


def global_filters(
    date_from: date | None = Query(None, description="From this date, inclusive (order, PO or score date)"),
    date_to: date | None = Query(None, description="To this date, inclusive"),
    market: str | None = Query(None, max_length=60), order_region: str | None = Query(None, max_length=60),
    shipping_mode: str | None = Query(None, max_length=40), customer_segment: str | None = Query(None, max_length=40),
    warehouse_id: int | None = Query(None, ge=1), product_id: int | None = Query(None, ge=1),
    supplier_id: int | None = Query(None, ge=1),
    risk_category: Literal["low", "medium", "high", "critical"] | None = Query(None),
    shipment_status: str | None = Query(None, max_length=40, description="Delivery status, e.g. 'Late delivery'"),
) -> GlobalFilters:
    if date_from and date_to and date_from > date_to:
        raise ApiError(422, "date_from is after date_to")
    return GlobalFilters(date_from, date_to, market, order_region, shipping_mode, customer_segment, warehouse_id,
                         product_id, supplier_id, risk_category, shipment_status)


@dataclass
class Page:
    page: int
    page_size: int
    sort: str | None
    q: str | None
    format: str

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.page_size


def page_params(page: int = Query(1, ge=1, le=100000), page_size: int | None = Query(None, ge=1),
                sort: str | None = Query(None, max_length=60, description="Column name; prefix with - for descending"),
                q: str | None = Query(None, max_length=100, description="Search text"),
                format: Literal["json", "csv"] = Query("json")) -> Page:
    p = get_api_settings()["pagination"]
    size = page_size or p["default_page_size"]
    if size > p["max_page_size"]:
        raise ApiError(422, f"page_size may be at most {p['max_page_size']}")
    return Page(page, size, sort, (q or "").strip() or None, format)


@dataclass
class Where:
    clauses: list[str] = field(default_factory=lambda: ["TRUE"])
    params: dict = field(default_factory=dict)
    applied: dict = field(default_factory=dict)
    ignored: list[str] = field(default_factory=list)

    def add(self, clause: str, **params) -> None:
        self.clauses.append(clause)
        self.params.update(params)

    @property
    def sql(self) -> str:
        return " AND ".join(self.clauses)


# how each global filter is applied: (column template, operator)
_OPS = {"date_from": ">=", "date_to": "<="}


def apply_filters(f: GlobalFilters, columns: dict[str, str]) -> Where:
    """columns maps a filter name to the SQL column it filters on for this endpoint."""
    w = Where()
    for name, value in f.given().items():
        col = columns.get(name)
        if col is None:
            w.ignored.append(name)
            continue
        w.add(f"{col} {_OPS.get(name, '=')} :f_{name}", **{f"f_{name}": value})
        w.applied[name] = value
    return w


def order_by(sort: str | None, allowed: dict[str, str], default: str) -> tuple[str, str]:
    """Returns (ORDER BY sql, sort label). `allowed` maps public names to SQL expressions."""
    if not sort:
        return default, default
    desc = sort.startswith("-")
    key = sort[1:] if desc else sort
    if key not in allowed:
        raise ApiError(422, f"cannot sort by {key!r}; allowed: {', '.join(sorted(allowed))}")
    return f"{allowed[key]} {'DESC' if desc else 'ASC'} NULLS LAST", sort


def jsonable(v):
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    if isinstance(v, dict):
        return {k: jsonable(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [jsonable(x) for x in v]
    return v


def fetch(engine: Engine, sql: str, params: dict) -> list[dict]:
    with engine.connect() as c:
        return [jsonable(dict(r)) for r in c.execute(text(sql), params).mappings().all()]


def paged(engine: Engine, select_sql: str, w: Where, page: Page, order: str, *, origin: str | dict,
          sort_label: str | None = None, notes: list[str] | None = None, as_of=None, filename: str = "export"):
    """Run a list query and return the envelope, or a CSV download when format=csv."""
    if page.format == "csv":
        lim = get_api_settings()["pagination"]["max_csv_rows"]
        rows = fetch(engine, f"SELECT * FROM ({select_sql}) x WHERE {w.sql} ORDER BY {order} LIMIT :lim",
                     {**w.params, "lim": lim})
        return csv_response(rows, filename)
    total = fetch(engine, f"SELECT count(*) AS n FROM ({select_sql}) x WHERE {w.sql}", w.params)[0]["n"]
    rows = fetch(engine, f"SELECT * FROM ({select_sql}) x WHERE {w.sql} ORDER BY {order} LIMIT :lim OFFSET :off",
                 {**w.params, "lim": page.page_size, "off": page.offset})
    return envelope(rows, origin=origin, total=total, page=page, sort=sort_label, w=w, notes=notes, as_of=as_of)


def envelope(data, *, origin: str | dict, total: int | None = None, page: Page | None = None, sort: str | None = None,
             w: Where | None = None, notes: list[str] | None = None, as_of=None) -> dict:
    meta: dict = {"data_origin": origin}
    if page is not None:
        meta.update({"total": total, "page": page.page, "page_size": page.page_size, "sort": sort,
                     "pages": -(-(total or 0) // page.page_size)})
    if w is not None:
        meta.update({"applied_filters": jsonable(w.applied), "ignored_filters": w.ignored})
    if as_of is not None:
        meta["as_of"] = jsonable(as_of)
    if notes:
        meta["notes"] = notes
    return {"data": jsonable(data), "meta": meta}


def _cell(v):
    if isinstance(v, (dict, list)):
        return json.dumps(v, default=str)
    s = "" if v is None else str(v)
    # CSV injection: a cell that starts with a formula character is prefixed so spreadsheets show it as text
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") and not _is_number(s) else s


def _is_number(s: str) -> bool:
    try:
        float(s)
        return True
    except ValueError:
        return False


def csv_response(rows: list[dict], filename: str) -> StreamingResponse:
    buf = io.StringIO()
    if rows:
        wr = csv.DictWriter(buf, fieldnames=list(rows[0]))
        wr.writeheader()
        for r in rows:
            wr.writerow({k: _cell(v) for k, v in r.items()})
    safe = "".join(ch for ch in filename if ch.isalnum() or ch in "-_") or "export"
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="{safe}.csv"'})
