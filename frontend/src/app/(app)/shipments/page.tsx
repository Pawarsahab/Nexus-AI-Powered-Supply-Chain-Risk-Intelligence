"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { HBars } from "@/components/charts";
import { FilterBar } from "@/components/filters";
import { ServerTable, type Column } from "@/components/table";
import { Note, PageHeader, Panel, Risk, riskTone, Skeleton, Tabs } from "@/components/ui";
import { day, int, prob, usd, words } from "@/lib/format";
import { useApi, useFilters } from "@/lib/hooks";
import type { Severity, Shipment } from "@/lib/types";

const BANDS: Severity[] = ["critical", "high", "medium", "low"];
const columns: Column<Shipment>[] = [
  { key: "id", label: "Shipment", sort: "shipment_id", cell: (r) => <span className="font-mono text-xs">{r.shipment_id}</span> },
  { key: "p", label: "Chance of being late", sort: "delay_probability", num: true, cell: (r) => prob(r.delay_probability) },
  { key: "b", label: "Risk", cell: (r) => <Risk level={r.risk_band} /> },
  { key: "d", label: "Ordered", sort: "order_date", cell: (r) => day(r.order_date), className: "whitespace-nowrap" },
  { key: "pr", label: "Promised", cell: (r) => day(r.promised_date), className: "whitespace-nowrap" },
  { key: "m", label: "Mode", sort: "shipping_mode", cell: (r) => r.shipping_mode },
  { key: "r", label: "Region", sort: "market", cell: (r) => r.order_region },
  { key: "w", label: "Warehouse", cell: (r) => r.warehouse_code ?? "–" },
  { key: "c", label: "Carrier", cell: (r) => r.carrier_code ?? "–" },
  { key: "v", label: "Order value", sort: "order_value", num: true, cell: (r) => usd(r.order_value) },
  { key: "s", label: "Outcome", sort: "delivery_status", cell: (r) => <>{r.delivery_status}{r.delay_days ? <span className="text-ink-3"> ({r.delay_days > 0 ? "+" : ""}{r.delay_days} d)</span> : null}</> },
];

export default function Shipments() {
  const { filters, query } = useFilters();
  const router = useRouter();
  const [view, setView] = useState<"scored" | "all">("scored");
  const base = { ...filters, scored_only: true, page_size: 1 };
  const c = useApi<Shipment[]>("/shipments", { ...base, risk_category: "critical" });
  const h = useApi<Shipment[]>("/shipments", { ...base, risk_category: "high" });
  const m = useApi<Shipment[]>("/shipments", { ...base, risk_category: "medium" });
  const l = useApi<Shipment[]>("/shipments", { ...base, risk_category: "low" });
  const counts = [c, h, m, l].map((x, i) => ({ band: BANDS[i], name: words(BANDS[i]), n: x.meta?.total ?? 0 }));
  const ready = [c, h, m, l].every((x) => x.meta);
  const total = counts.reduce((s, x) => s + x.n, 0);
  return (
    <>
      <PageHeader title="Shipments">Which orders are likely to arrive late, why, and what to do about each one.</PageHeader>
      <FilterBar use={["date_from", "date_to", "market", "order_region", "shipping_mode", "customer_segment", "warehouse_id", "product_id", "shipment_status", "risk_category"]} />
      <div className="mb-4 grid gap-4 lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
        <Panel title="Scored shipments by risk" sub={ready ? `${int(total)} January 2018 shipments carry a stored model score.` : undefined} origin="derived">
          {ready ? (
            <div className="h-32"><HBars rows={counts} name="name" value="n" width={70} fmt={int} label="Shipments" colorOf={(r) => riskTone(r.band)} /></div>
          ) : <Skeleton h={128} />}
        </Panel>
        <Panel title="How to read the score">
          <div className="space-y-2 text-[13px] text-ink-2">
            <p>The delay model estimates the chance that a shipment arrives after its promised date, using only what is known when the order is placed.</p>
            <p>Shipping mode explains most of it: First Class orders, and Same Day orders placed after noon, are almost always late in this data, whatever the region or customer. Read a high score on those as a promise that is too tight, not as an unusual shipment.</p>
            <Note>The data is historical, so each row also shows what happened in the end. The model did not see it.</Note>
          </div>
        </Panel>
      </div>
      <ServerTable<Shipment>
        key={view}
        title={view === "scored" ? "Most at risk first" : "All shipments"}
        sub="Open a shipment to see what drives its score and what to do."
        path="/shipments"
        params={{ ...filters, scored_only: view === "scored" || undefined }}
        defaultSort={view === "scored" ? "-delay_probability" : "-order_date"}
        columns={columns}
        rowKey={(r) => r.shipment_id}
        onRow={(r) => router.push(`/shipments/${r.shipment_id}${query ? `?${query}` : ""}`)}
        search="Shipment or order number, warehouse, carrier or region"
        empty={view === "scored" ? "No scored shipments match. Scores are stored for January 2018 only; switch to All to see other dates." : undefined}
        actions={<Tabs label="Which shipments" value={view} onChange={setView} items={[{ id: "scored", label: "Scored" }, { id: "all", label: "All" }]} />}
      />
    </>
  );
}
