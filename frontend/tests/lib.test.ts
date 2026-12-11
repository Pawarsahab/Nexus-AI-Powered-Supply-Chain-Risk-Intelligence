import { describe, expect, it } from "vitest";
import { safeNext } from "@/app/login/form";
import { entityHref } from "@/components/data";
import { breaks } from "@/components/region-map";
import { buildUrl } from "@/lib/api";
import { day, kpiValue, origins, prob, share, signed, supplierNote, usd, words } from "@/lib/format";
import { lanes, layout, nodeRisk } from "@/lib/network";
import { can, CAN, PRIMARY, ROLES } from "@/lib/roles";
import { changeFormat, impactFormat, newShock, shockText, verdict } from "@/lib/scenario";
import { joinSeries } from "@/lib/series";
import type { FilterOptions, GraphEdge, GraphNode } from "@/lib/types";

describe("formatting", () => {
  it("shows a dash for missing numbers, never zero", () => {
    for (const f of [share, usd, prob]) expect(f(null)).toBe("–");
    expect(share(0)).toBe("0%");
    expect(kpiValue(null, "%")).toEqual({ value: "–", unit: "" });
  });
  it("never rounds a probability to certainty", () => {
    expect(prob(0.99987)).toBe(">99.9%");
    expect(prob(0.0001)).toBe("<0.1%");
    expect(prob(0.4251)).toBe("42.5%");
    expect(prob(1)).toBe("100%");
  });
  it("formats money, signs and dates", () => {
    expect(usd(18082555)).toBe("$18.1M");
    expect(usd(-25000)).toBe("-$25K");
    expect(usd(34.98)).toBe("$34.98");
    expect(signed(5, String)).toBe("+5");
    expect(signed(-5, String)).toBe("-5");
    expect(day("2018-01-29")).toBe("29 Jan 2018");
    expect(words("supplier_concentration")).toBe("Supplier concentration");
    expect(supplierNote("Supplier S-115 (Golf, fictional)")).toBe("Golf, fictional");
  });
  it("finds the origin labels in every form the API uses", () => {
    expect(origins("real")).toEqual(["real"]);
    expect(origins({ orders: "real (DataCo)", lanes: "synthetic", score: "derived (Phase 5)" })).toEqual(["real", "synthetic", "derived"]);
    expect(origins("config")).toEqual(["config"]);
    expect(origins(undefined)).toEqual([]);
    expect(origins("unrealistic")).toEqual([]);
  });
});

describe("addresses", () => {
  it("builds query strings without empty values and repeats lists", () => {
    expect(buildUrl("/suppliers/compare", { ids: [1, 2], q: "", x: undefined })).toBe("/api/nexus/suppliers/compare?ids=1&ids=2");
    expect(buildUrl("/shipments", { order_region: "Southeast Asia", scored_only: true })).toBe("/api/nexus/shipments?order_region=Southeast+Asia&scored_only=true");
  });
  it("only returns to pages of this site after login", () => {
    expect(safeNext("/alerts?alert=3")).toBe("/alerts?alert=3");
    for (const bad of ["//evil.example", "/\\evil.example", "https://evil.example", "javascript:alert(1)", "/login", null]) expect(safeNext(bad)).toBe("/");
  });
  it("links an alert to the page about its subject", () => {
    const opt = { suppliers: [{ supplier_id: 28, code: "S-128" }], warehouses: [{ warehouse_id: 9, code: "WH-BOM" }] } as unknown as FilterOptions;
    expect(entityHref("supplier", "S-128", opt)).toBe("/suppliers/28");
    expect(entityHref("product_warehouse", "1362@WH-BOM", opt)).toBe("/inventory?product_id=1362&warehouse_id=9");
    expect(entityHref("warehouse_mode", "WH-BOM/Second Class", opt)).toBe("/shipments?warehouse_id=9&shipping_mode=Second%20Class");
    expect(entityHref("supplier", "S-999", opt)).toBeNull();
    expect(entityHref(null, null)).toBeNull();
  });
});

describe("network", () => {
  const node = (id: string, type: GraphNode["type"], market: string | null = null, share_units_lost?: number) =>
    ({ id, type, label: id, market, metrics: share_units_lost === undefined ? null : { share_units_lost, criticality: "high" } }) as unknown as GraphNode;
  const edge = (source: string, target: string, units: number, kind: GraphEdge["kind"] = "inbound", carrier = "C:1") =>
    ({ source, target, units, kind, carrier, route_id: units, days: 1 }) as unknown as GraphEdge;
  const nodes = [node("S:1", "supplier", null, 0.1), node("S:2", "supplier", null, 0.5), node("W:1", "warehouse", "Europe"), node("R:x", "region", "Europe"), node("C:1", "carrier")];
  const edges = [edge("S:1", "W:1", 10), edge("S:1", "W:1", 5, "inbound", "C:2"), edge("S:2", "W:1", 0), edge("W:1", "R:x", 15, "outbound"), edge("W:1", "W:1", 0, "transfer")];

  it("merges parallel routes and applies the filters", () => {
    const all = lanes(nodes, edges, { activeOnly: true, transfers: false });
    expect(all.map((l) => [l.id, l.units])).toEqual([["S:1>W:1", 15], ["W:1>R:x", 15]]);
    expect(lanes(nodes, edges, { activeOnly: false, transfers: true })).toHaveLength(4);
    expect(lanes(nodes, edges, { activeOnly: true, transfers: false, carrier: "C:2" })[0].units).toBe(5);
    expect(lanes(nodes, edges, { activeOnly: true, transfers: false, market: "LATAM" })).toEqual([]);
  });
  it("puts the most damaging loss at the top of its column and leaves carriers out", () => {
    const pos = layout(nodes, new Set(nodes.map((n) => n.id)));
    expect(pos.get("S:2")!.y).toBeLessThan(pos.get("S:1")!.y);
    expect(pos.get("S:1")!.x).toBeLessThan(pos.get("W:1")!.x);
    expect(pos.has("C:1")).toBe(false);
  });
  it("does not call an unmeasured place low risk", () => expect(nodeRisk(nodes[2])).toBe("none"));
});

describe("scenarios", () => {
  it("describes every kind of event", () => {
    expect(shockText(newShock("supplier_unavailable"))).toBe("Largest supplier unavailable");
    expect(shockText({ type: "demand_change", pct: -10 })).toBe("Demand -10%");
    expect(shockText({ type: "route_unavailable", carrier: "CR-OCEAN" })).toBe("Carrier CR-OCEAN unavailable");
    expect(shockText({ type: "lead_time_change", days: 5, supplier: "S-102" })).toBe("Lead time +5 days at S-102");
  });
  it("says better or worse by the direction of each measure", () => {
    expect(verdict({ better: "lower" }, 10)).toBe("worse");
    expect(verdict({ better: "higher" }, 10)).toBe("better");
    expect(verdict({ better: "higher" }, 0)).toBe("same");
    expect(verdict({ better: "lower" }, null)).toBeNull();
    expect(verdict({ better: null }, 3)).toBeNull();
  });
  it("shows a change in a share as points", () => {
    expect(changeFormat({ key: "fill_rate" })(-0.1667)).toBe("-16.7 pts");
    expect(changeFormat({ key: "total_cost" })(1200)).toBe("$1,200");
  });
  it("picks a unit from the measure", () => {
    expect(impactFormat({ key: "cost_incl_lost_sales" })(2540974.92)).toBe("$2.5M");
    expect(impactFormat({ key: "fill_rate" })(0.8333)).toBe("83.3%");
    expect(impactFormat({ key: "single_source_products" })(44)).toBe("44");
  });
});

it("keeps history and forecast apart on one time axis", () => {
  const rows = joinSeries({ product_id: 1, product_name: "x", forecast_origin: "2018-01-29", history: [{ week: "2018-01-22", units: 3 }], forecast: [{ week: "2018-01-29", yhat: 4, yhat_lower: 2, yhat_upper: 7 }] });
  expect(rows).toEqual([{ week: "2018-01-22", units: 3, yhat: null, range: null }, { week: "2018-01-29", units: null, yhat: 4, range: [2, 7] }]);
});

it("splits the map scale into four equal steps of the visible range", () => expect(breaks([50, 58])).toEqual([52, 54, 56]));

it("gives every role a starting point and never offers the analyst a decision", () => {
  for (const r of ROLES) expect(PRIMARY[r].length).toBeGreaterThan(0);
  for (const k of Object.keys(CAN) as (keyof typeof CAN)[]) if (k.startsWith("decide") || k === "admin") expect(can("analyst", k)).toBe(false);
  expect(can(undefined, "admin")).toBe(false);
});
