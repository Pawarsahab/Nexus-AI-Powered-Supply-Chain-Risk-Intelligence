"""Seeded generators for the synthetic supply-side data (spec: docs/synthetic_data_requirements.md).

Pure functions: inputs are pandas DataFrames read from core (real data) plus configs/synthetic.yaml,
outputs are DataFrames. No database access here, so the generators are unit-testable.

Every value produced here is synthetic. Real data is only read, never modified.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "configs" / "synthetic.yaml"
OUTBOUND_MODES = ["Same Day", "First Class", "Second Class", "Standard Class"]


def load_config(path: Path = CONFIG) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def haversine_km(lat1, lon1, lat2, lon2) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


class Rngs:
    """Independent, named random streams derived from one seed, so changing one generator
    does not shift the random numbers of the others."""

    NAMES = ["suppliers", "supplier_products", "profiles", "routes", "assignment", "events", "inventory",
             "purchase_orders", "warehouses"]

    def __init__(self, seed: int):
        children = np.random.SeedSequence(seed).spawn(len(self.NAMES))
        self._g = {n: np.random.default_rng(c) for n, c in zip(self.NAMES, children)}

    def __getitem__(self, name: str) -> np.random.Generator:
        return self._g[name]


# --------------------------------------------------------------------------- reference entities

def build_warehouses(cfg: dict) -> pd.DataFrame:
    rows = []
    for i, (code, name, wtype, market, city, country, lat, lon) in enumerate(cfg["warehouses"], start=1):
        rows.append(dict(warehouse_id=i, code=code, name=name, warehouse_type=wtype, market=market, city=city,
                         country=country, lat=float(lat), lon=float(lon)))
    return pd.DataFrame(rows)


def build_region_map(cfg: dict, warehouses: pd.DataFrame, regions: pd.DataFrame) -> pd.DataFrame:
    """regions: core.order_regions (order_region, market). Every real region must be configured."""
    by_code = warehouses.set_index("code")
    missing = set(regions["order_region"]) - set(cfg["regions"])
    if missing:
        raise ValueError(f"regions missing from configs/synthetic.yaml: {sorted(missing)}")
    rows = []
    for region, market in regions.sort_values("order_region")[["order_region", "market"]].itertuples(index=False):
        code, lat, lon = cfg["regions"][region]
        wh = by_code.loc[code]
        if wh["market"] != market:
            raise ValueError(f"region {region} ({market}) mapped to warehouse {code} in {wh['market']}")
        rows.append(dict(order_region=region, warehouse_id=int(wh["warehouse_id"]), centroid_lat=float(lat),
                         centroid_lon=float(lon)))
    return pd.DataFrame(rows)


def build_carriers(cfg: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    carriers, modes = [], []
    for i, (code, name, mlist) in enumerate(cfg["carriers"], start=1):
        carriers.append(dict(carrier_id=i, code=code, name=name))
        modes += [dict(carrier_id=i, mode=m) for m in mlist]
    return pd.DataFrame(carriers), pd.DataFrame(modes)


def build_suppliers(cfg: dict, departments: pd.DataFrame, rng: np.random.Generator) -> pd.DataFrame:
    scfg = cfg["suppliers"]
    countries = scfg["countries"]
    rows, sid = [], 1
    for dept in departments.sort_values("department_id").itertuples(index=False):
        n = int(scfg["per_department"].get(dept.name.strip(), 1))
        for k in range(n):
            country, region, lat, lon = countries[rng.integers(len(countries))]
            rows.append(dict(
                supplier_id=sid, code=f"S-{100 + sid}",
                name=f"Supplier S-{100 + sid} ({dept.name.strip()}, fictional)",
                department_id=int(dept.department_id), country=country, region=region,
                lat=float(lat) + rng.normal(0, 0.3), lon=float(lon) + rng.normal(0, 0.3),
                tier=2 if rng.random() < scfg["tier2_share"] else 1, status="active"))
            sid += 1
    return pd.DataFrame(rows)


def build_supplier_profiles(cfg: dict, suppliers: pd.DataFrame, rng: np.random.Generator,
                            calendar_start: pd.Timestamp, calendar_end: pd.Timestamp) -> pd.DataFrame:
    p = cfg["suppliers"]["profiles"]
    u = lambda lo_hi: float(rng.uniform(*lo_hi))  # noqa: E731
    rows = [dict(supplier_id=int(s), late_prob=round(u(p["late_prob"]), 4),
                 mean_delay_days=round(u(p["mean_delay_days"]), 2),
                 short_ship_prob=round(u(p["short_ship_prob"]), 4), defect_rate=round(u(p["defect_rate"]), 4),
                 price_volatility=round(u(p["price_volatility"]), 4),
                 deterioration_start=None, deterioration_end=None, deterioration_factor=None)
            for s in suppliers["supplier_id"]]
    prof = pd.DataFrame(rows)
    # Deteriorating suppliers: start between month 12 and 9 months before the end, so that both
    # a "before" history and an observable deterioration exist for Phase 6 backtests.
    k = min(int(p["deteriorating_suppliers"]), len(prof))
    chosen = rng.choice(prof.index.to_numpy(), size=k, replace=False)
    first = calendar_start + pd.DateOffset(months=12)
    last = calendar_end - pd.DateOffset(months=9)
    months = pd.date_range(first, last, freq="MS")
    for idx in chosen:
        start = months[rng.integers(len(months))]
        dur = int(rng.integers(p["deterioration_months"][0], p["deterioration_months"][1] + 1))
        prof.loc[idx, "deterioration_start"] = start.date()
        prof.loc[idx, "deterioration_end"] = (start + pd.DateOffset(months=dur) - pd.Timedelta(days=1)).date()
        prof.loc[idx, "deterioration_factor"] = round(float(rng.uniform(*p["deterioration_factor"])), 2)
    return prof


def build_supplier_products(cfg: dict, suppliers: pd.DataFrame, products: pd.DataFrame,
                            monthly_peak: pd.Series, weekly_mean: pd.Series,
                            rng: np.random.Generator) -> pd.DataFrame:
    """products: product_id, department_id, list_price. monthly_peak / weekly_mean: real demand per product."""
    s = cfg["suppliers"]
    rows = []
    by_dept = suppliers.groupby("department_id")["supplier_id"].apply(list).to_dict()
    for prod in products.sort_values("product_id").itertuples(index=False):
        pool = list(by_dept[int(prod.department_id)])
        primary = int(pool[rng.integers(len(pool))])
        others = [x for x in pool if x != primary]
        if not others or rng.random() < s["single_source_share"]:
            n_alt = 0
        else:
            n_alt = int(rng.integers(max(1, s["alternatives_per_product"][0]),
                                     min(s["alternatives_per_product"][1], len(others)) + 1))
        alts = [int(x) for x in rng.choice(others, size=n_alt, replace=False)] if n_alt else []
        peak = max(float(monthly_peak.get(prod.product_id, 0.0)), 1.0)
        wmean = max(float(weekly_mean.get(prod.product_id, 0.0)), 1.0)
        base_cost = float(prod.list_price) * rng.uniform(*s["unit_cost_factor"])
        for sup in [primary, *alts]:
            is_primary = sup == primary
            cost = base_cost if is_primary else base_cost * (1 + rng.uniform(*s["alt_cost_premium"]))
            cap_factor = s["primary_capacity_factor"] if is_primary else s["alt_capacity_factor"]
            capacity = max(int(math.ceil(peak * rng.uniform(*cap_factor))), 10)
            moq = min(max(int(math.ceil(wmean * rng.uniform(*s["moq_weeks_of_demand"]))), 1), capacity)
            rows.append(dict(supplier_id=sup, product_id=int(prod.product_id), unit_cost=round(cost, 2),
                             lead_time_days=int(rng.integers(5, 21)), moq=moq, capacity_per_month=capacity,
                             is_primary=is_primary,
                             contract_ref=f"CT-S{100 + sup}-P{int(prod.product_id)}"))
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------- routes

def _pick(rng: np.random.Generator, options: list[int]) -> int:
    return int(options[rng.integers(len(options))])


def build_routes(cfg: dict, suppliers: pd.DataFrame, supplier_products: pd.DataFrame, warehouses: pd.DataFrame,
                 region_map: pd.DataFrame, stocking: pd.DataFrame, lane_peak_units: pd.DataFrame,
                 carrier_modes: pd.DataFrame, rng: np.random.Generator) -> pd.DataFrame:
    """stocking: (warehouse_id, product_id) pairs that see demand.
    lane_peak_units: (order_region, shipping_mode, peak_weekly_units) from real shipments."""
    c, lt = cfg["costs"], cfg["lead_time"]
    by_mode = carrier_modes.groupby("mode")["carrier_id"].apply(lambda x: sorted(x.tolist())).to_dict()
    wh = warehouses.set_index("warehouse_id")
    rows, rid = [], 1

    def add(**kw):
        nonlocal rid
        base = dict(route_id=rid, origin_supplier_id=None, origin_warehouse_id=None, dest_warehouse_id=None,
                    dest_region=None, is_active=True)
        rows.append(base | kw)
        rid += 1

    # inbound: supplier -> every warehouse stocking one of its products
    sp_wh = supplier_products.merge(stocking, on="product_id")
    sup = suppliers.set_index("supplier_id")
    cap_by_sup = supplier_products.groupby("supplier_id")["capacity_per_month"].sum()
    for (sid, wid) in sorted(set(zip(sp_wh["supplier_id"], sp_wh["warehouse_id"]))):
        s, w = sup.loc[sid], wh.loc[wid]
        km = haversine_km(s.lat, s.lon, w.lat, w.lon)
        if km <= lt["road_max_km"]:
            mode, days = "road", int(max(lt["road_days"][0], min(lt["road_days"][1], math.ceil(km / 400) + 2)))
        else:
            mode = "ocean"
            days = int(rng.integers(lt["ocean_base_days"][0], lt["ocean_base_days"][1] + 1)
                       + math.ceil(km / 1000 * lt["ocean_days_per_1000km"]))
        add(leg="inbound", origin_supplier_id=int(sid), dest_warehouse_id=int(wid),
            carrier_id=_pick(rng, by_mode[mode]), mode=mode, distance_km=round(km, 1),
            cost_per_unit=round(km * c["inbound_cost_per_unit_km"][mode], 4), transit_days=days,
            weekly_capacity_units=int(math.ceil(cap_by_sup[sid] / 4 * 1.5)))

    # transfer: between warehouses of the same market (both directions)
    for a in warehouses.itertuples(index=False):
        for b in warehouses.itertuples(index=False):
            if a.warehouse_id == b.warehouse_id or a.market != b.market:
                continue
            km = haversine_km(a.lat, a.lon, b.lat, b.lon)
            mode = "road" if km <= lt["road_max_km"] else "ocean"
            days = (math.ceil(km / 500) + 1) if mode == "road" else (10 + math.ceil(km / 1000 * lt["ocean_days_per_1000km"]))
            add(leg="transfer", origin_warehouse_id=int(a.warehouse_id), dest_warehouse_id=int(b.warehouse_id),
                carrier_id=_pick(rng, by_mode[mode]), mode=mode, distance_km=round(km, 1),
                cost_per_unit=round(km * c["transfer_cost_per_unit_km"], 4), transit_days=int(days),
                weekly_capacity_units=5000)

    # outbound: serving warehouse -> region, for each shipping mode, by 1-2 carriers offering the mode
    promised = {"Same Day": 0, "First Class": 1, "Second Class": 2, "Standard Class": 4}
    peaks = lane_peak_units.set_index(["order_region", "shipping_mode"])["peak_weekly_units"]
    for r in region_map.sort_values("order_region").itertuples(index=False):
        w = wh.loc[r.warehouse_id]
        km = haversine_km(w.lat, w.lon, r.centroid_lat, r.centroid_lon)
        for mode in OUTBOUND_MODES:
            options = by_mode[mode]
            n = 2 if len(options) > 1 else 1
            chosen = sorted(int(x) for x in rng.choice(options, size=n, replace=False))
            peak = float(peaks.get((r.order_region, mode), 0.0))
            for cid in chosen:
                cost = max(c["outbound_min_cost_per_unit"], km * c["outbound_cost_per_unit_km"][mode])
                add(leg="outbound", origin_warehouse_id=int(r.warehouse_id), dest_region=r.order_region,
                    carrier_id=cid, mode=mode, distance_km=round(km, 1), cost_per_unit=round(cost, 4),
                    transit_days=promised[mode], weekly_capacity_units=max(int(math.ceil(peak / n * 1.5)), 50))
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------- shipment links and events

def assign_shipments(shipments: pd.DataFrame, region_map: pd.DataFrame, routes: pd.DataFrame,
                     rng: np.random.Generator) -> pd.DataFrame:
    """shipments: shipment_id, order_region, shipping_mode, units. Returns warehouse/carrier/route/freight."""
    out = shipments.merge(region_map[["order_region", "warehouse_id"]], on="order_region", how="left")
    outbound = routes[routes["leg"] == "outbound"]
    lanes = {k: g[["route_id", "carrier_id", "cost_per_unit"]].to_numpy()
             for k, g in outbound.groupby(["dest_region", "mode"])}
    route_ids, carrier_ids, costs = [], [], []
    for region, mode, units in out[["order_region", "shipping_mode", "units"]].itertuples(index=False):
        lane = lanes[(region, mode)]
        rid, cid, cpu = lane[rng.integers(len(lane))]
        route_ids.append(int(rid)); carrier_ids.append(int(cid)); costs.append(round(float(cpu) * int(units), 2))
    out["route_id"], out["carrier_id"], out["freight_cost"] = route_ids, carrier_ids, costs
    return out[["shipment_id", "warehouse_id", "carrier_id", "route_id", "freight_cost"]]


def build_events(shipments: pd.DataFrame, warehouses: pd.DataFrame, rng: np.random.Generator) -> pd.DataFrame:
    """shipments: shipment_id, order_ts, source_shipping_ts, is_cancelled, warehouse_id, order_region.
    Delivered time is the real source timestamp; intermediate events are synthetic fractions of it."""
    city = warehouses.set_index("warehouse_id")["city"]
    n = len(shipments)
    order_ts = pd.to_datetime(shipments["order_ts"]).to_numpy()
    end_ts = pd.to_datetime(shipments["source_shipping_ts"]).to_numpy()
    span = end_ts - order_ts
    f_dispatch = rng.uniform(0.10, 0.30, n)
    f_transit = rng.uniform(0.45, 0.75, n)
    cancel_after = (rng.uniform(1, 24, n) * 3600e9).astype("timedelta64[ns]")
    loc_wh = shipments["warehouse_id"].map(city).to_numpy()
    frames = [pd.DataFrame({"shipment_id": shipments["shipment_id"], "event_type": "created",
                            "event_ts": order_ts, "location": loc_wh})]
    canc = shipments["is_cancelled"].to_numpy()
    frames.append(pd.DataFrame({"shipment_id": shipments["shipment_id"][canc], "event_type": "cancelled",
                                "event_ts": (order_ts + cancel_after)[canc], "location": loc_wh[canc]}))
    ok = ~canc
    for etype, frac, loc in [("dispatched", f_dispatch, loc_wh), ("in_transit", f_transit, None),
                             ("delivered", None, shipments["order_region"].to_numpy())]:
        ts = end_ts if frac is None else order_ts + (span * frac).astype("timedelta64[ns]")
        frames.append(pd.DataFrame({"shipment_id": shipments["shipment_id"][ok], "event_type": etype,
                                    "event_ts": ts[ok], "location": None if loc is None else loc[ok]}))
    ev = pd.concat(frames, ignore_index=True)
    ev["event_ts"] = pd.to_datetime(ev["event_ts"]).dt.floor("s")
    return ev.sort_values(["shipment_id", "event_ts"], kind="stable").reset_index(drop=True)


# --------------------------------------------------------------------------- inventory + purchase orders

@dataclass
class SimResult:
    inventory: pd.DataFrame
    purchase_orders: pd.DataFrame
    warehouse_capacity: pd.Series


def simulate_inventory(cfg: dict, weekly_demand: pd.DataFrame, supplier_products: pd.DataFrame,
                       profiles: pd.DataFrame, inbound_routes: pd.DataFrame, weeks: pd.DatetimeIndex,
                       rng_inv: np.random.Generator, rng_po: np.random.Generator) -> SimResult:
    """Weekly periodic-review (s, S) simulation per (warehouse, product), driven by real weekly demand.

    weekly_demand: warehouse_id, product_id, week_start, units (real, cancelled orders excluded).
    Stockouts are recorded; real orders are never removed or changed.
    """
    icfg = cfg["inventory"]
    z, extra, review = icfg["service_z"], icfg["order_up_to_extra_weeks"], icfg["review_period_weeks"]
    sim_end = weeks[-1] + pd.Timedelta(days=6)
    week_pos = {w: i for i, w in enumerate(weeks)}
    sp = supplier_products.copy()
    sp_by_prod = {p: g.sort_values(["is_primary", "unit_cost"], ascending=[False, True]).to_dict("records")
                  for p, g in sp.groupby("product_id")}
    prof = profiles.set_index("supplier_id")
    transit = inbound_routes.set_index(["origin_supplier_id", "dest_warehouse_id"])["transit_days"].to_dict()
    cap_used: dict[tuple[int, int, str], int] = {}

    demand = weekly_demand.pivot_table(index=["warehouse_id", "product_id"], columns="week_start",
                                       values="units", aggfunc="sum", fill_value=0)
    demand = demand.reindex(columns=weeks, fill_value=0)

    inv_rows, po_rows = [], []
    for (wid, pid), series in demand.iterrows():
        d = series.to_numpy(dtype=float)
        active = np.flatnonzero(d > 0)
        if active.size == 0:
            continue
        start = int(active[0])
        options = sp_by_prod[pid]
        primary = options[0]
        lead_days = primary["lead_time_days"] + transit[(primary["supplier_id"], wid)]
        L = math.ceil(lead_days / 7)
        warm = d[start:start + 4]
        mu0 = float(warm[warm > 0].mean()) if (warm > 0).any() else 1.0
        on_hand = int(math.ceil(mu0 * icfg["initial_cover_weeks"]))
        pipeline: list[dict] = []  # open POs for this (wid, pid)
        for t in range(start, len(weeks)):
            wk = weeks[t]
            week_end = wk + pd.Timedelta(days=6)
            # receipts this week
            receipts = 0
            still_open = []
            for po in pipeline:
                if po["received_date"] is not None and po["received_date"] <= week_end.date():
                    receipts += po["received_qty"] - po["defect_qty"]
                else:
                    still_open.append(po)
            pipeline = still_open
            on_hand += receipts
            dem = int(d[t])
            shipped = min(on_hand, dem)
            stockout = dem - shipped
            on_hand -= shipped
            # policy
            hist = d[max(start, t - 7):t + 1]
            mu = float(hist.mean()) if hist.size else mu0
            sigma = float(hist.std()) if hist.size > 1 else 0.5 * mu
            s_level = mu * (L + review) + z * sigma * math.sqrt(L + review)
            S_level = s_level + mu * extra
            on_order = sum(po["qty"] for po in pipeline)
            if on_hand + on_order <= s_level and mu > 0 and t < len(weeks) - 1:
                need = int(math.ceil(S_level - on_hand - on_order))
                po = _place_po(need, options, wid, pid, wk, prof, transit, cap_used, rng_po, sim_end)
                if po:
                    pipeline.append(po)
                    po_rows.append(po)
                    on_order += po["qty"]
            inv_rows.append((wid, pid, week_end.date(), on_hand, on_order, dem, receipts, shipped, stockout))

    inv = pd.DataFrame(inv_rows, columns=["warehouse_id", "product_id", "snapshot_date", "on_hand", "on_order",
                                          "demand_units", "receipts_units", "shipped_units", "stockout_units"])
    pos = pd.DataFrame(po_rows)
    pos = pos.sort_values(["order_date", "warehouse_id", "product_id", "supplier_id"], kind="stable")
    pos.insert(0, "po_id", np.arange(1, len(pos) + 1))
    pos = pos.drop(columns=["_week"])
    headroom = icfg["warehouse_capacity_headroom"]
    peak = inv.groupby(["warehouse_id", "snapshot_date"])["on_hand"].sum().groupby(level=0).max()
    capacity = (peak * rng_inv.uniform(*headroom, size=len(peak))).apply(math.ceil).astype(int)
    return SimResult(inventory=inv, purchase_orders=pos.reset_index(drop=True), warehouse_capacity=capacity)


def _place_po(need: int, options: list[dict], wid: int, pid: int, wk: pd.Timestamp, prof: pd.DataFrame,
              transit: dict, cap_used: dict, rng: np.random.Generator, sim_end: pd.Timestamp) -> dict | None:
    order_date = (wk + pd.Timedelta(days=int(rng.integers(0, 3)))).date()
    month = f"{order_date:%Y-%m}"
    for opt in options:  # primary first, then cheapest alternative
        key = (opt["supplier_id"], pid, month)
        remaining = opt["capacity_per_month"] - cap_used.get(key, 0)
        qty = min(max(need, opt["moq"]), remaining)
        if qty < opt["moq"]:
            continue
        cap_used[key] = cap_used.get(key, 0) + qty
        sid = opt["supplier_id"]
        p = prof.loc[sid]
        factor = 1.0
        if p["deterioration_start"] is not None and not pd.isna(p["deterioration_start"]) \
                and p["deterioration_start"] <= order_date <= p["deterioration_end"]:
            factor = float(p["deterioration_factor"])
        lead = int(opt["lead_time_days"] + transit[(sid, wid)])
        expected = order_date + pd.Timedelta(days=lead)
        if rng.random() < min(float(p["late_prob"]) * factor, 0.95):
            delay = max(1, int(round(rng.exponential(float(p["mean_delay_days"]) * min(factor, 2.0)))))
        else:
            delay = -int(rng.integers(0, 3))
        received = expected + pd.Timedelta(days=delay)
        received = max(received, order_date + pd.Timedelta(days=1))
        short = rng.random() < min(float(p["short_ship_prob"]) * factor, 0.9)
        rec_qty = int(math.floor(qty * rng.uniform(0.6, 0.95))) if short else qty
        defects = int(rng.binomial(rec_qty, min(float(p["defect_rate"]) * factor, 0.5)))
        price = round(max(float(opt["unit_cost"]) * (1 + rng.normal(0, float(p["price_volatility"]))), 0.01), 2)
        if received > sim_end.date():
            rec_date, status = None, "open"
        else:
            rec_date = received
            status = "received" if rec_qty == qty else "partially_received"
        return _po(sid, pid, wid, qty, price, order_date, expected, rec_date, rec_qty, defects, status, wk)
    return None


def _po(sid, pid, wid, qty, price, order_date, expected, rec_date, rec_qty, defects, status, wk) -> dict:
    """A PO record. For open POs (not received by the end of the calendar) received fields are None."""
    received = rec_date is not None
    return dict(supplier_id=int(sid), product_id=int(pid), warehouse_id=int(wid), qty=int(qty), unit_price=price,
                order_date=order_date, expected_date=expected, received_date=rec_date,
                received_qty=int(rec_qty) if received else None, defect_qty=int(defects) if received else None,
                status=status, _week=wk)
