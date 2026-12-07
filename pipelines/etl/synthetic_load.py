"""Step 4: read real data from core, run the seeded generators, write CSVs to data/synthetic/,
and load them into core with data_origin = 'synthetic' (or 'derived' for demand_history).
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
from pathlib import Path

import pandas as pd
from sqlalchemy import Engine, text

from pipelines.etl import synthetic as gen

ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = ROOT / "data" / "synthetic"
log = logging.getLogger("etl.synthetic")


def read_inputs(engine: Engine) -> dict[str, pd.DataFrame]:
    q = {
        "departments": "SELECT department_id, name FROM core.departments ORDER BY department_id",
        "products": """SELECT p.product_id, c.department_id, p.list_price::float AS list_price
                       FROM core.products p JOIN core.product_categories c USING (category_id)
                       ORDER BY p.product_id""",
        "regions": "SELECT order_region, market FROM core.order_regions ORDER BY order_region",
        "shipments": """SELECT s.shipment_id, s.order_id, o.order_ts, s.source_shipping_ts, s.is_cancelled,
                               s.shipping_mode, o.order_region, v.units
                        FROM core.shipments s JOIN core.orders o USING (order_id)
                        JOIN (SELECT order_id, SUM(quantity)::int AS units FROM core.order_items GROUP BY order_id) v
                          USING (order_id)
                        ORDER BY s.shipment_id""",
        "item_demand": """SELECT oi.product_id, o.order_region, o.order_ts::date AS demand_date, oi.quantity
                          FROM core.order_items oi JOIN core.orders o USING (order_id)
                          JOIN core.shipments s USING (order_id)
                          WHERE NOT s.is_cancelled
                          ORDER BY oi.order_item_id""",
    }
    with engine.connect() as conn:
        return {k: pd.read_sql(text(v), conn) for k, v in q.items()}


def generate(cfg: dict, seed: int, inp: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    rngs = gen.Rngs(seed)
    weeks = pd.date_range(cfg["calendar"]["start"], cfg["calendar"]["end"], freq="W-MON")

    warehouses = gen.build_warehouses(cfg)
    region_map = gen.build_region_map(cfg, warehouses, inp["regions"])
    carriers, carrier_modes = gen.build_carriers(cfg)
    suppliers = gen.build_suppliers(cfg, inp["departments"], rngs["suppliers"])
    profiles = gen.build_supplier_profiles(cfg, suppliers, rngs["profiles"], weeks[0], weeks[-1])

    dem = inp["item_demand"].merge(region_map[["order_region", "warehouse_id"]], on="order_region")
    dem["demand_date"] = pd.to_datetime(dem["demand_date"])
    monthly = dem.groupby(["product_id", dem["demand_date"].dt.to_period("M")])["quantity"].sum()
    monthly_peak = monthly.groupby(level=0).max()
    weekly_mean = dem.groupby(["product_id", dem["demand_date"].dt.to_period("W-SUN")])["quantity"].sum() \
                     .groupby(level=0).mean()
    supplier_products = gen.build_supplier_products(cfg, suppliers, inp["products"], monthly_peak, weekly_mean,
                                                    rngs["supplier_products"])

    stocking = dem[["warehouse_id", "product_id"]].drop_duplicates()
    sh = inp["shipments"]
    lane_week = sh.assign(week=pd.to_datetime(sh["order_ts"]).dt.to_period("W-SUN")) \
                  .groupby(["order_region", "shipping_mode", "week"])["units"].sum()
    lane_peak = lane_week.groupby(level=[0, 1]).max().rename("peak_weekly_units").reset_index()
    routes = gen.build_routes(cfg, suppliers, supplier_products, warehouses, region_map, stocking, lane_peak,
                              carrier_modes, rngs["routes"])

    links = gen.assign_shipments(sh[["shipment_id", "order_region", "shipping_mode", "units"]], region_map,
                                 routes, rngs["assignment"])
    ev_input = sh.merge(links[["shipment_id", "warehouse_id"]], on="shipment_id")
    events = gen.build_events(ev_input, warehouses, rngs["events"])

    demand_daily = (dem.groupby(["product_id", "warehouse_id", "demand_date"])
                       .agg(units=("quantity", "sum"), order_lines=("quantity", "size")).reset_index())
    demand_daily["demand_date"] = demand_daily["demand_date"].dt.date

    dem["week_start"] = dem["demand_date"].dt.to_period("W-SUN").dt.start_time
    weekly = dem.groupby(["warehouse_id", "product_id", "week_start"])["quantity"].sum() \
                .rename("units").reset_index()
    inbound = routes[routes["leg"] == "inbound"]
    sim = gen.simulate_inventory(cfg, weekly, supplier_products, profiles, inbound, weeks,
                                 rngs["inventory"], rngs["purchase_orders"])

    wh_rng = rngs["warehouses"]
    warehouses["capacity_units"] = warehouses["warehouse_id"].map(sim.warehouse_capacity).fillna(1000).astype(int)
    median_cost = float(supplier_products["unit_cost"].median())
    warehouses["holding_cost_per_unit_week"] = [
        round(cfg["costs"]["holding_cost_rate_per_week"] * median_cost * wh_rng.uniform(0.8, 1.2), 4)
        for _ in range(len(warehouses))]

    return {
        "warehouses": warehouses, "warehouse_regions": region_map, "carriers": carriers,
        "carrier_modes": carrier_modes, "suppliers": suppliers, "supplier_profiles": profiles,
        "supplier_products": supplier_products, "transportation_routes": routes, "shipment_links": links,
        "shipment_events": events, "demand_history": demand_daily, "inventory": sim.inventory,
        "purchase_orders": sim.purchase_orders,
    }


def write_csvs(frames: dict[str, pd.DataFrame], out_dir: Path = OUT_DIR) -> dict[str, str]:
    """Write each frame to CSV and return name -> sha256 (used by the determinism test)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    hashes = {}
    for name, df in frames.items():
        data = df.to_csv(index=False, lineterminator="\n").encode("utf-8")
        (out_dir / f"{name}.csv").write_bytes(data)
        hashes[name] = hashlib.sha256(data).hexdigest()
    (out_dir / "_manifest.json").write_text(json.dumps(hashes, indent=2), encoding="utf-8")
    return hashes


def _copy(engine: Engine, table: str, df: pd.DataFrame, lineage: dict | None) -> int:
    df = df.copy()
    for k, v in (lineage or {}).items():
        df[k] = v
    buf = io.StringIO()
    df.to_csv(buf, index=False, header=False, na_rep="\\N", sep="\t", lineterminator="\n")
    buf.seek(0)
    cols = ", ".join(df.columns)
    raw = engine.raw_connection()
    try:
        with raw.cursor() as cur:
            with cur.copy(f"COPY {table} ({cols}) FROM STDIN WITH (FORMAT text, NULL '\\N')") as cp:
                while chunk := buf.read(1 << 20):
                    cp.write(chunk)
        raw.commit()
    finally:
        raw.close()
    return len(df)


def load(engine: Engine, frames: dict[str, pd.DataFrame], load_id: int, source: str) -> int:
    syn = {"data_origin": "synthetic", "source_dataset": source, "load_id": load_id}
    total = 0
    with engine.begin() as conn:
        for r in frames["warehouse_regions"].itertuples(index=False):
            conn.execute(text("""UPDATE core.order_regions SET centroid_lat=:a, centroid_lon=:b
                                 WHERE order_region=:r"""), {"a": r.centroid_lat, "b": r.centroid_lon,
                                                             "r": r.order_region})
    order = [
        ("core.warehouses", frames["warehouses"], syn),
        ("core.warehouse_regions", frames["warehouse_regions"][["order_region", "warehouse_id"]], syn),
        ("core.carriers", frames["carriers"], syn),
        ("core.carrier_modes", frames["carrier_modes"], syn),
        ("core.suppliers", frames["suppliers"], syn),
        ("synthetic_truth.supplier_profiles", frames["supplier_profiles"], {"load_id": load_id}),
        ("core.supplier_products", frames["supplier_products"], syn),
        ("core.transportation_routes", _int_cols(frames["transportation_routes"],
                                                 ["origin_supplier_id", "origin_warehouse_id", "dest_warehouse_id"]), syn),
        ("core.demand_history", frames["demand_history"], {**syn, "data_origin": "derived"}),
        ("core.inventory", frames["inventory"], syn),
        ("core.purchase_orders", _int_cols(frames["purchase_orders"], ["received_qty", "defect_qty"]), syn),
    ]
    for table, df, lineage in order:
        n = _copy(engine, table, df, lineage)
        log.info("loaded %s rows into %s", n, table)
        total += n
    # shipment links: stage in a temp table, then one UPDATE
    links = frames["shipment_links"]
    with engine.begin() as conn:
        conn.execute(text("""CREATE TEMP TABLE tmp_links (shipment_id int PRIMARY KEY, warehouse_id int,
                             carrier_id int, route_id int, freight_cost numeric(12,2)) ON COMMIT DROP"""))
        buf = io.StringIO()
        links.to_csv(buf, index=False, header=False, sep="\t", lineterminator="\n")
        buf.seek(0)
        with conn.connection.cursor() as cur:
            with cur.copy("COPY tmp_links FROM STDIN") as cp:
                cp.write(buf.getvalue())
        updated = conn.execute(text("""UPDATE core.shipments s SET warehouse_id=t.warehouse_id,
                                          carrier_id=t.carrier_id, route_id=t.route_id,
                                          freight_cost=t.freight_cost, link_origin='synthetic'
                                       FROM tmp_links t WHERE t.shipment_id=s.shipment_id""")).rowcount
    log.info("linked %s shipments to warehouse/carrier/route", updated)
    n = _copy(engine, "core.shipment_events", frames["shipment_events"], syn)
    log.info("loaded %s rows into core.shipment_events", n)
    return total + updated + n


def _int_cols(df: pd.DataFrame, cols: list[str]) -> pd.DataFrame:
    """Nullable integer columns would otherwise be written as floats (e.g. '12.0')."""
    df = df.copy()
    for c in cols:
        df[c] = df[c].astype("Int64")
    return df
