"""Unit tests for the synthetic generators on a small hand-built world (no database needed)."""

import numpy as np
import pandas as pd
import pytest

from pipelines.etl import synthetic as gen
from pipelines.etl import synthetic_load
from pipelines.etl.runs import split_sql


@pytest.fixture(scope="module")
def cfg():
    return gen.load_config()


@pytest.fixture(scope="module")
def inputs():
    rng = np.random.default_rng(0)
    departments = pd.DataFrame({"department_id": [1, 2], "name": ["Golf", "Footwear"]})
    products = pd.DataFrame({"product_id": [10, 11, 12, 20, 21], "department_id": [1, 1, 1, 2, 2],
                             "list_price": [50.0, 120.0, 30.0, 80.0, 200.0]})
    regions = pd.DataFrame({"order_region": ["West of USA", "US Center", "Western Europe"],
                            "market": ["USCA", "USCA", "Europe"]})
    n = 3000
    order_ts = pd.Timestamp("2015-01-05") + pd.to_timedelta(rng.integers(0, 1000 * 24, n), unit="h")
    mode = rng.choice(gen.OUTBOUND_MODES, n)
    promised = pd.Series(mode).map({"Same Day": 0, "First Class": 1, "Second Class": 2, "Standard Class": 4})
    shipments = pd.DataFrame({
        "shipment_id": np.arange(1, n + 1), "order_id": np.arange(1, n + 1), "order_ts": order_ts,
        "source_shipping_ts": order_ts + pd.to_timedelta(promised.to_numpy() + 1, unit="D"),
        "is_cancelled": rng.random(n) < 0.05, "shipping_mode": mode,
        "order_region": rng.choice(regions["order_region"], n), "units": rng.integers(1, 6, n)})
    item_demand = pd.DataFrame({
        "product_id": rng.choice(products["product_id"], n), "order_region": shipments["order_region"],
        "demand_date": shipments["order_ts"].dt.date, "quantity": shipments["units"]})[~shipments["is_cancelled"]]
    return {"departments": departments, "products": products, "regions": regions, "shipments": shipments,
            "item_demand": item_demand.reset_index(drop=True)}


@pytest.fixture(scope="module")
def frames(cfg, inputs):
    return synthetic_load.generate(cfg, 7, inputs)


def test_generation_is_deterministic(cfg, inputs, frames, tmp_path):
    again = synthetic_load.generate(cfg, 7, inputs)
    h1 = synthetic_load.write_csvs(frames, tmp_path / "a")
    h2 = synthetic_load.write_csvs(again, tmp_path / "b")
    assert h1 == h2


def test_different_seed_changes_output(cfg, inputs, frames, tmp_path):
    other = synthetic_load.generate(cfg, 8, inputs)
    assert synthetic_load.write_csvs(frames, tmp_path / "a") != synthetic_load.write_csvs(other, tmp_path / "b")


def test_one_primary_supplier_per_product_from_own_department(frames, inputs):
    sp = frames["supplier_products"].merge(frames["suppliers"][["supplier_id", "department_id"]], on="supplier_id")
    sp = sp.merge(inputs["products"][["product_id", "department_id"]], on="product_id", suffixes=("_s", "_p"))
    assert (sp["department_id_s"] == sp["department_id_p"]).all()
    assert (sp.groupby("product_id")["is_primary"].sum() == 1).all()
    assert (sp["moq"] <= sp["capacity_per_month"]).all()


def test_capacity_covers_peak_monthly_demand(frames):
    dh = frames["demand_history"].copy()
    dh["m"] = pd.to_datetime(dh["demand_date"]).dt.to_period("M")
    peak = dh.groupby(["product_id", "m"])["units"].sum().groupby(level=0).max()
    cap = frames["supplier_products"].groupby("product_id")["capacity_per_month"].sum()
    assert (cap.reindex(peak.index) >= peak).all()


def test_route_shapes(frames):
    r = frames["transportation_routes"]
    inbound, transfer, outbound = (r[r.leg == x] for x in ("inbound", "transfer", "outbound"))
    assert inbound["origin_supplier_id"].notna().all() and inbound["dest_warehouse_id"].notna().all()
    assert transfer["origin_warehouse_id"].notna().all() and transfer["dest_warehouse_id"].notna().all()
    assert outbound["origin_warehouse_id"].notna().all() and outbound["dest_region"].notna().all()
    assert (r["transit_days"] >= 0).all() and (r["cost_per_unit"] >= 0).all()


def test_shipment_links_use_matching_lane(frames, inputs):
    links = frames["shipment_links"].merge(inputs["shipments"], on="shipment_id")
    routes = frames["transportation_routes"].set_index("route_id")
    lane = routes.loc[links["route_id"]]
    assert (lane["dest_region"].to_numpy() == links["order_region"].to_numpy()).all()
    assert (lane["mode"].to_numpy() == links["shipping_mode"].to_numpy()).all()
    assert (lane["carrier_id"].to_numpy() == links["carrier_id"].to_numpy()).all()


def test_events_ordered_and_delivered_at_source_time(frames, inputs):
    ev = frames["shipment_events"].pivot(index="shipment_id", columns="event_type", values="event_ts")
    ok = ev["delivered"].notna()
    assert (ev.loc[ok, "dispatched"] >= ev.loc[ok, "created"]).all()
    assert (ev.loc[ok, "in_transit"] >= ev.loc[ok, "dispatched"]).all()
    assert (ev.loc[ok, "delivered"] >= ev.loc[ok, "in_transit"]).all()
    cancelled = inputs["shipments"].set_index("shipment_id")["is_cancelled"]
    assert ev["cancelled"].notna().sum() == cancelled.sum()


def test_inventory_identity_and_bounds(frames):
    inv = frames["inventory"].sort_values(["warehouse_id", "product_id", "snapshot_date"])
    prev = inv.groupby(["warehouse_id", "product_id"])["on_hand"].shift()
    m = prev.notna()
    assert (inv.loc[m, "on_hand"] == prev[m] + inv.loc[m, "receipts_units"] - inv.loc[m, "shipped_units"]).all()
    assert (inv["on_hand"] >= 0).all()
    assert (inv["shipped_units"] + inv["stockout_units"] == inv["demand_units"]).all()
    wh_peak = inv.groupby(["warehouse_id", "snapshot_date"])["on_hand"].sum().groupby(level=0).max()
    cap = frames["warehouses"].set_index("warehouse_id")["capacity_units"]
    assert (wh_peak <= cap.reindex(wh_peak.index)).all()


def test_purchase_orders_respect_moq_capacity_and_dates(frames):
    po = frames["purchase_orders"].merge(frames["supplier_products"], on=["supplier_id", "product_id"])
    assert (po["qty"] >= po["moq"]).all()
    month = pd.to_datetime(po["order_date"]).dt.to_period("M")
    used = po.groupby(["supplier_id", "product_id", month])["qty"].sum()
    cap = po.groupby(["supplier_id", "product_id", month])["capacity_per_month"].first()
    assert (used <= cap).all()
    rec = po["received_date"].notna()
    assert (po.loc[rec, "received_date"] > po.loc[rec, "order_date"]).all()
    assert (po.loc[rec, "received_qty"] <= po.loc[rec, "qty"]).all()
    assert (po.loc[rec, "defect_qty"] <= po.loc[rec, "received_qty"]).all()
    assert set(po["status"]) <= {"open", "received", "partially_received"}


def test_region_mapping_rejects_unknown_region(cfg):
    wh = gen.build_warehouses(cfg)
    with pytest.raises(ValueError, match="missing"):
        gen.build_region_map(cfg, wh, pd.DataFrame({"order_region": ["Atlantis"], "market": ["USCA"]}))


def test_split_sql_ignores_comments_and_splits():
    sql = "-- header; not a statement\nSELECT 1;\nINSERT INTO t\nVALUES (1);\n"
    assert split_sql(sql) == ["SELECT 1", "INSERT INTO t\nVALUES (1)"]
