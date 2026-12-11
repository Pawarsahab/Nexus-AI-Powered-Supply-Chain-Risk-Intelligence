"use client";

import { Info } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { dec, kpiValue, words } from "@/lib/format";
import type { Kpi } from "@/lib/types";
import { HBars } from "./charts";
import { Drawer, Facts, Note, OriginTag } from "./ui";

/** Where each KPI is worked on. */
const PAGE: Record<string, [string, string]> = {
  total_shipments: ["/shipments", "Shipments"], otd_pct: ["/shipments", "Shipments"], delayed_shipments: ["/shipments", "Shipments"],
  cancelled_shipments: ["/shipments", "Shipments"], avg_delay_days: ["/shipments", "Shipments"], late_order_value: ["/shipments", "Shipments"],
  late_order_value_share: ["/shipments", "Shipments"], high_risk_shipments: ["/shipments", "Shipments"],
  estimated_disruption_exposure: ["/shipments", "Shipments"], transportation_cost: ["/network", "Network"],
  procurement_cost: ["/suppliers", "Suppliers"], order_fulfilment_rate: ["/suppliers", "Suppliers"], supplier_otd_pct: ["/suppliers", "Suppliers"],
  supplier_defect_rate: ["/suppliers", "Suppliers"], supplier_concentration_hhi: ["/network", "Network"], supplier_risk_index: ["/suppliers", "Suppliers"],
  inventory_availability_pct: ["/inventory", "Inventory"], median_days_of_supply: ["/inventory", "Inventory"],
  historical_stockout_units_pct: ["/inventory", "Inventory"], stockout_risk: ["/inventory", "Inventory"],
  forecast_accuracy: ["/forecasting", "Forecasting"], critical_network_nodes: ["/network", "Network"], worst_single_node_loss: ["/network", "Network"],
  optimization_saving: ["/optimization", "Optimization"], proposals_awaiting_approval: ["/optimization", "Optimization"],
};

export function KpiCard({ kpi, big }: { kpi: Kpi; big?: boolean }) {
  const [open, setOpen] = useState(false);
  const { value, unit } = kpiValue(kpi.available ? kpi.value : null, kpi.unit);
  const parts = Object.entries(kpi.breakdown ?? {}).map(([name, v]) => ({ name: words(name), v })).sort((a, b) => b.v - a.v);
  const page = PAGE[kpi.key];
  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        data-testid={`kpi-${kpi.key}`}
        className="group flex min-w-0 flex-col items-start bg-surface px-4 py-3 text-left hover:bg-sunken"
      >
        <span className="flex w-full items-start justify-between gap-2 text-[13px] text-ink-2">
          {kpi.label}
          <Info size={13} aria-hidden className="mt-0.5 shrink-0 text-ink-3 opacity-50 group-hover:opacity-100" />
        </span>
        <span className={big ? "mt-1 text-[40px] leading-none font-semibold" : "mt-0.5 text-[22px] leading-tight font-semibold"}>
          {value}
          {unit && <span className="ml-1 text-xs font-normal text-ink-3">{unit}</span>}
        </span>
        <span className="mt-1 flex w-full flex-wrap items-center gap-x-2"><OriginTag origin={kpi.data_origin} /></span>
        <span className="sr-only">Show how this is worked out</span>
      </button>
      <Drawer open={open} onClose={() => setOpen(false)} title={kpi.label}>
        <p className="text-[34px] leading-none font-semibold">{value}{unit && <span className="ml-1.5 text-sm font-normal text-ink-3">{unit}</span>}</p>
        {!kpi.available && <Note tone="warn">This figure is not available because its inputs have not been produced.</Note>}
        <div>
          <h3 className="mb-1 font-semibold">How it is worked out</h3>
          <p className="text-ink-2">{kpi.definition}.</p>
          {kpi.note && <p className="mt-2 text-ink-2">{kpi.note}.</p>}
        </div>
        <Facts items={[["Data source", <OriginTag key="o" origin={kpi.data_origin} />], ["Unit", kpi.unit]]} />
        {parts.length > 1 && (
          <div>
            <h3 className="mb-1 font-semibold">Breakdown</h3>
            <div style={{ height: 30 * parts.length + 10 }}>
              <HBars rows={parts} name="name" value="v" fmt={(v) => dec(v, 2)} label={kpi.unit} />
            </div>
          </div>
        )}
        {page && <Link className="btn" href={page[0]} onClick={() => setOpen(false)}>Go to {page[1]}</Link>}
      </Drawer>
    </>
  );
}

/** KPIs in one ruled grid, so a group reads as a set. */
export function KpiGroup({ title, keys, kpis }: { title: string; keys: string[]; kpis: Kpi[] }) {
  const list = keys.map((k) => kpis.find((x) => x.key === k)).filter((x): x is Kpi => !!x);
  if (!list.length) return null;
  return (
    <section aria-label={title}>
      <h2 className="mb-1.5 text-[15px] font-semibold">{title}</h2>
      <div className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-line bg-line md:grid-cols-3 xl:grid-cols-4">
        {list.map((k) => <KpiCard key={k.key} kpi={k} />)}
        {Array.from({ length: (4 - (list.length % 4)) % 4 }, (_, i) => <div key={i} className="hidden bg-surface xl:block" />)}
      </div>
    </section>
  );
}
