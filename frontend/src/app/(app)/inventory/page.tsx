"use client";

import Link from "next/link";
import { useState } from "react";
import { FilterBar } from "@/components/filters";
import { ForecastWarning } from "@/components/monitoring";
import { KpiGroup } from "@/components/kpi";
import { ServerTable, Table, type Column } from "@/components/table";
import { Drawer, Facts, Load, Meter, Note, PageHeader, Panel, Status, Tabs, Tag } from "@/components/ui";
import { day, dec, int, share, usd, words } from "@/lib/format";
import { useApi, useFilters } from "@/lib/hooks";
import type { Kpi, Policy, Position, Transfer } from "@/lib/types";

/** The alert rule's own cut-offs (configs/alerts.yaml: 20%, 35%, 50%), so colours agree with the alerts page. */
export const stockTone = (p: number | null) => (p === null || p < 0.2 ? "var(--good)" : p < 0.35 ? "var(--warn)" : p < 0.5 ? "var(--serious)" : "var(--crit)");

export default function Inventory() {
  const { filters } = useFilters();
  const [view, setView] = useState<"policy" | "stock" | "transfers">("policy");
  const [action, setAction] = useState<"" | "reorder" | "ok" | "not_served">("reorder");
  const [open, setOpen] = useState<Policy | null>(null);
  const kpis = useApi<Kpi[]>("/kpis", filters);
  const columns: Column<Policy>[] = [
    { key: "p", label: "Product", sort: "product_id", cell: (r) => <span className="font-medium">{r.product_name}</span> },
    { key: "w", label: "Warehouse", sort: "warehouse_code", cell: (r) => r.warehouse_code },
    { key: "a", label: "Action", cell: (r) => <Status value={r.action} /> },
    { key: "s", label: "Chance of running out", sort: "stockout_probability", cell: (r) => (r.stockout_probability === null ? "–" : <Meter value={100 * r.stockout_probability} label={share(r.stockout_probability, 0)} tone={stockTone(r.stockout_probability)} />) },
    { key: "o", label: "On hand", sort: "on_hand", num: true, cell: (r) => int(r.on_hand) },
    { key: "oo", label: "On order", num: true, cell: (r) => int(r.on_order) },
    { key: "r", label: "Reorder point", num: true, cell: (r) => int(r.reorder_point) },
    { key: "ss", label: "Safety stock", sort: "safety_stock", num: true, cell: (r) => int(r.safety_stock) },
    { key: "d", label: "Days of supply", sort: "days_of_supply", num: true, cell: (r) => int(r.days_of_supply) },
  ];
  return (
    <>
      <PageHeader title="Inventory">What to reorder, what is likely to run out, and what could be moved between warehouses.</PageHeader>
      <FilterBar use={["warehouse_id", "product_id"]} />
      <ForecastWarning />
      <div className="mb-4">
        <Load q={kpis} h={90}>{(d) => <KpiGroup title="Stock health" kpis={d} keys={["stockout_risk", "inventory_availability_pct", "median_days_of_supply", "historical_stockout_units_pct"]} />}</Load>
      </div>
      <div className="mb-3"><Tabs label="Inventory views" value={view} onChange={setView} items={[{ id: "policy", label: "Reorder plan" }, { id: "transfers", label: "Transfers" }, { id: "stock", label: "All stock" }]} /></div>
      {view === "policy" && (
        <ServerTable<Policy>
          title="Reorder plan"
          sub="Stock is checked against expected demand until a new order could arrive, plus a safety margin."
          path="/inventory/policy"
          params={{ ...filters, action: action || undefined }}
          defaultSort="-stockout_probability"
          columns={columns}
          rowKey={(r) => `${r.product_id}-${r.warehouse_id}`}
          onRow={setOpen}
          search="Product or warehouse"
          empty={action === "reorder" ? "Nothing needs reordering for these filters." : undefined}
          actions={
            <select className="field" aria-label="Action" value={action} onChange={(e) => setAction(e.target.value as typeof action)}>
              <option value="reorder">Needs reorder</option><option value="ok">OK</option><option value="not_served">Not served</option><option value="">All</option>
            </select>
          }
        />
      )}
      {view === "stock" && (
        <ServerTable<Position>
          title="Latest stock"
          path="/inventory/positions"
          params={filters}
          rowKey={(r) => `${r.product_id}-${r.warehouse_id}`}
          search="Product or warehouse"
          columns={[
            { key: "p", label: "Product", sort: "product_id", cell: (r) => r.product_name },
            { key: "w", label: "Warehouse", sort: "warehouse_code", cell: (r) => r.warehouse_code },
            { key: "h", label: "On hand", sort: "on_hand", num: true, cell: (r) => int(r.on_hand) },
            { key: "o", label: "On order", num: true, cell: (r) => int(r.on_order) },
            { key: "d", label: "Daily demand, 8 weeks", num: true, cell: (r) => dec(r.avg_daily_demand_8w, 2) },
            { key: "s", label: "Days of supply", sort: "days_of_supply", num: true, cell: (r) => int(r.days_of_supply) },
            { key: "t", label: "As of", cell: (r) => day(r.snapshot_date) },
          ]}
        />
      )}
      {view === "transfers" && <Transfers />}
      <Drawer open={!!open} onClose={() => setOpen(null)} title={open ? `${open.product_name} at ${open.warehouse_code}` : ""}>
        {open && <PolicyDetail p={open} />}
      </Drawer>
    </>
  );
}

function PolicyDetail({ p }: { p: Policy }) {
  const have = p.on_hand + p.on_order;
  const scale = Math.max(have, p.reorder_point ?? 0, 1);
  return (
    <>
      <div className="flex items-center gap-3"><Status value={p.action} /><Tag>{words(p.segment)}</Tag></div>
      {p.action === "not_served" ? <Note>This warehouse had no recent demand for this product, so there is no reorder point.</Note> : (
        <>
          <div><div className="text-[40px] leading-none font-semibold">{share(p.stockout_probability, 0)}</div><div className="mt-1 text-[13px] text-ink-2">chance of running out before a new order could arrive ({dec(p.protection_weeks, 0)} weeks)</div></div>
          <div className="space-y-2 text-[13px]">
            <div className="flex items-center gap-3"><span className="w-36">Stock and open orders</span><Meter value={have} max={scale} label={int(have)} /></div>
            <div className="flex items-center gap-3"><span className="w-36">Reorder point</span><Meter value={p.reorder_point} max={scale} label={int(p.reorder_point)} tone="var(--s2)" /></div>
          </div>
          {p.action === "reorder" && (
            <div className="rounded-md bg-accent-wash px-4 py-3">
              <h3 className="text-[13px] font-semibold">What to do</h3>
              <p>Order at least {int(Math.ceil((p.reorder_point ?? 0) - have))} units to get back to the reorder point, or check whether another warehouse can send some.</p>
              <p className="mt-2 flex flex-wrap gap-3 text-[13px]"><Link className="link" href={`/suppliers?product_id=${p.product_id}`}>Suppliers of this product</Link><Link className="link" href="/optimization">Proposed orders</Link></p>
            </div>
          )}
        </>
      )}
      <Facts items={[
        ["On hand", int(p.on_hand)], ["On order", int(p.on_order)], ["Expected demand in that time", int(p.expected_lt_demand)], ["Safety stock", int(p.safety_stock)],
        ["Service level target", share(p.service_level, 0)], ["Days of supply", int(p.days_of_supply)], ["As of", day(p.as_of_date)],
      ]} />
      <p className="text-[13px]"><Link className="link" href={`/forecasting?product_id=${p.product_id}`}>See the demand forecast</Link></p>
    </>
  );
}

function Transfers() {
  const { filters } = useFilters();
  const q = useApi<Transfer[]>("/inventory/transfers", { product_id: filters.product_id });
  return (
    <Panel title="Stock that could move between warehouses" sub="Spare stock at one warehouse matched to a shortage at another. The optimiser turns these into proposals to approve." origin={q.meta?.data_origin} flush
      actions={<Link className="link text-[13px]" href="/optimization">Go to proposals</Link>}>
      <div className="pb-2">
        <Load q={q} h={220} empty="No transfers are proposed for these filters.">
          {(d) => <Table rows={d} rowKey={(r) => r.candidate_id} caption="Transfer candidates" columns={[
            { key: "p", label: "Product", cell: (r) => r.product_name }, { key: "f", label: "From", cell: (r) => r.from_warehouse }, { key: "t", label: "To", cell: (r) => r.to_warehouse },
            { key: "u", label: "Units", num: true, cell: (r) => int(r.units) }, { key: "d", label: "Days", num: true, cell: (r) => int(r.transit_days) },
            { key: "c", label: "Cost", num: true, cell: (r) => usd(r.est_cost) }, { key: "x", label: "Faster than the supplier", cell: (r) => (r.faster_than_supplier ? <Tag tone="good">Yes</Tag> : "No") },
          ]} />}
        </Load>
      </div>
    </Panel>
  );
}
