"use client";

import Link from "next/link";
import { useState } from "react";
import { ChartPanel, Lines } from "@/components/charts";
import { EntityLink } from "@/components/data";
import { FilterBar } from "@/components/filters";
import { KpiCard, KpiGroup } from "@/components/kpi";
import { RegionMap } from "@/components/region-map";
import { Load, PageHeader, Panel, Risk, Tabs } from "@/components/ui";
import { compact, day, dec, int, month, pct, usd } from "@/lib/format";
import { useApi, useFilterOptions, useFilters } from "@/lib/hooks";
import type { Alert, Kpi, RegionPoint, TrendPoint } from "@/lib/types";

const GROUPS: [string, string[]][] = [
  ["Delivery", ["total_shipments", "delayed_shipments", "cancelled_shipments", "avg_delay_days", "late_order_value", "late_order_value_share", "transportation_cost", "high_risk_shipments"]],
  ["Suppliers and network", ["supplier_risk_index", "supplier_otd_pct", "order_fulfilment_rate", "supplier_defect_rate", "procurement_cost", "supplier_concentration_hhi", "critical_network_nodes", "worst_single_node_loss"]],
  ["Stock, forecast and plans", ["inventory_availability_pct", "stockout_risk", "median_days_of_supply", "historical_stockout_units_pct", "forecast_accuracy", "optimization_saving", "proposals_awaiting_approval"]],
];

export default function Overview() {
  const { filters, set } = useFilters();
  const [grain, setGrain] = useState<"week" | "month">("month");
  const kpis = useApi<Kpi[]>("/kpis", filters);
  const trend = useApi<TrendPoint[]>("/kpis/trend", { ...filters, grain });
  const regions = useApi<RegionPoint[]>("/kpis/regions", { ...filters, order_region: undefined });
  const alerts = useApi<Alert[]>("/alerts", { page_size: 10 });
  const opt = useFilterOptions();
  const fx = grain === "month" ? month : day;
  const find = (k: string) => kpis.data?.find((x) => x.key === k);
  const cols = [
    { key: "p", label: grain === "month" ? "Month" : "Week starting", cell: (r: TrendPoint) => fx(r.period) },
    { key: "n", label: "Shipments", num: true, cell: (r: TrendPoint) => int(r.shipments) },
    { key: "o", label: "On time", num: true, cell: (r: TrendPoint) => pct(r.otd_pct) },
    { key: "d", label: "Days late (late ones)", num: true, cell: (r: TrendPoint) => dec(r.avg_delay_days_late, 2) },
    { key: "s", label: "Order value", num: true, cell: (r: TrendPoint) => usd(r.sales_net) },
  ];
  const grainTabs = (
    <Tabs label="Period" value={grain} onChange={setGrain} items={[{ id: "week", label: "Week" }, { id: "month", label: "Month" }]} />
  );
  const otd = find("otd_pct");
  const exposure = find("estimated_disruption_exposure");
  return (
    <>
      <PageHeader title="Overview">How deliveries, suppliers and stock are doing, and what needs attention first.</PageHeader>
      <FilterBar use={["date_from", "date_to", "market", "order_region", "shipping_mode", "customer_segment", "warehouse_id", "supplier_id", "product_id"]} />

      <div className="grid gap-4 xl:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
        <div className="flex flex-col gap-4">
          <Load q={kpis} h={110}>
            {() => (
              <div className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-line bg-line">
                {otd && <KpiCard kpi={otd} big />}
                {exposure && <KpiCard kpi={exposure} big />}
              </div>
            )}
          </Load>
          <Panel title="Needs attention first" sub="The 10 open alerts with the highest priority." origin={alerts.meta?.data_origin} flush className="flex-1"
            actions={<Link className="link text-[13px]" href="/alerts">All alerts</Link>}>
            <div className="px-4 pb-3">
              <Load q={alerts} h={320} empty="There are no open alerts.">
                {(d) => (
                  <ol className="divide-y divide-line">
                    {d.map((a) => (
                      <li key={a.alert_id} className="flex items-start gap-3 py-2">
                        <span className="w-20 shrink-0"><Risk level={a.severity} /></span>
                        <div className="min-w-0 flex-1 text-[13px]">
                          <Link href={`/alerts?alert=${a.alert_id}`} className="font-medium hover:underline">{a.title}</Link>
                          <div className="text-xs"><EntityLink type={a.entity_type} id={a.entity_id} opt={opt} /></div>
                        </div>
                      </li>
                    ))}
                  </ol>
                )}
              </Load>
            </div>
          </Panel>
        </div>
        <div className="flex flex-col gap-4">
          <Panel title="Late deliveries by region" sub="Select a region to filter the whole page." origin={regions.meta?.data_origin}>
            <Load q={regions} h={380} empty="No shipments match these filters.">
              {(d) => <RegionMap rows={d} selected={filters.order_region} onSelect={(r) => set({ order_region: r })} />}
            </Load>
          </Panel>
          <div className="grid gap-4 lg:grid-cols-2">
            <Load q={trend} h={320}>
              {(d) => (
                <ChartPanel title="On-time delivery" sub="Share that arrived by the promised date." origin={trend.meta?.data_origin} rows={d} columns={cols} actions={grainTabs}>
                  <Lines rows={d} x="period" fx={fx} fy={(v) => `${dec(v, 1)}%`} series={[{ key: "otd_pct", label: "On time" }]} domain={["auto", "auto"]} />
                </ChartPanel>
              )}
            </Load>
            <Load q={trend} h={320}>
              {(d) => (
                <ChartPanel title="How late the late ones are" sub="Average days past the promised date." origin={trend.meta?.data_origin} rows={d} columns={cols}>
                  <Lines rows={d} x="period" fx={fx} fy={(v) => `${dec(v, 2)} d`} series={[{ key: "avg_delay_days_late", label: "Days late" }]} domain={["auto", "auto"]} />
                </ChartPanel>
              )}
            </Load>
          </div>
        </div>
      </div>

      <div className="mt-5 space-y-5">
        <Load q={kpis} h={360}>{(d) => <>{GROUPS.map(([t, k]) => <KpiGroup key={t} title={t} keys={k} kpis={d} />)}</>}</Load>
        {kpis.data && (
          <p className="text-xs text-ink-3">
            Each figure uses the filters that fit its data. Select one to see how it is worked out. {compact(find("total_shipments")?.value)} shipments are in view. In the charts, the first and last period can be partial.
          </p>
        )}
      </div>
    </>
  );
}
