"use client";

import { ArrowLeft } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { ChartPanel, HBars, Lines } from "@/components/charts";
import { Table } from "@/components/table";
import { Empty, Facts, Load, Note, PageHeader, Panel, Risk, Tag } from "@/components/ui";
import { day, dec, int, month, share, supplierNote, usd, words } from "@/lib/format";
import { useApi, useFilters } from "@/lib/hooks";
import type { SupplierDetail, SupplierMonth } from "@/lib/types";

export default function SupplierPage() {
  const { id } = useParams<{ id: string }>();
  const { query } = useFilters();
  const s = useApi<SupplierDetail>(`/suppliers/${encodeURIComponent(id)}`);
  const perf = useApi<SupplierMonth[]>(`/suppliers/${encodeURIComponent(id)}/performance`);
  return (
    <>
      <Link href={`/suppliers${query ? `?${query}` : ""}`} className="mb-2 inline-flex items-center gap-1 text-[13px] text-ink-2 hover:text-ink"><ArrowLeft size={14} aria-hidden /> Suppliers</Link>
      <Load q={s} h={500}>
        {(d) => {
          const c = d.components;
          const good = c ? Object.entries(c.goodness).map(([k, v]) => ({ name: words(k), v: v <= 1 ? v * 100 : v })) : [];
          return (
            <>
              <PageHeader title={d.code}>{supplierNote(d.name)}. {d.country}, tier {d.tier}. Latest score {day(d.as_of_date)}.</PageHeader>
              <div className="grid items-start gap-4 lg:grid-cols-3">
                <Panel title="Risk score" origin="derived from synthetic orders">
                  <div className="flex items-center gap-3"><span className="text-[40px] leading-none font-semibold">{dec(d.risk_score)}</span><Risk level={d.risk_category} /></div>
                  <p className="mt-2 text-[13px] text-ink-2">Out of 100, higher is worse. {c && <Tag>{words(c.score_label.risk)}</Tag>}</p>
                  {c?.deteriorating && <div className="mt-3"><Note tone="warn">The risk has been rising. Review open orders and alternatives.</Note></div>}
                  {c && <div className="mt-4"><Facts items={[["Exposure score", dec(c.exposure_score)], ["Dependency score", dec(c.dependency_score)], ["Share of its department's spend", share(c.spend_share)], ["Products with no other source", share(c.sole_source_share)]]} /></div>}
                </Panel>
                <Panel title="Reliability score" origin="derived from synthetic orders">
                  <div className="text-[40px] leading-none font-semibold">{dec(d.reliability_score)}</div>
                  <p className="mt-2 text-[13px] text-ink-2">Out of 100, higher is better. {c && <Tag>{words(c.score_label.reliability)}</Tag>}</p>
                  {c && <div className="mt-4"><Facts items={[["On-time delivery", share(c.otd)], ["Mean delay", `${dec(c.mean_delay_days, 2)} days`], ["Fill rate", share(c.fill_rate)], ["Defect rate", share(c.defect_rate, 2)], ["Orders seen", int(c.known_pos)], ["Confidence", words(c.confidence)]]} /></div>}
                </Panel>
                <Panel title="What makes up reliability" sub="Each measure from 0 (worst) to 100 (best)." origin="derived">
                  {good.length ? <div style={{ height: 34 * good.length }}><HBars rows={good} name="name" value="v" width={150} fmt={(v) => dec(v, 0)} label="Score" /></div> : <Empty>This supplier has no score yet.</Empty>}
                </Panel>
              </div>
              <div className="mt-4 grid gap-4 lg:grid-cols-2">
                <ChartPanel title="Scores over time" origin="derived" rows={d.history} columns={[
                  { key: "d", label: "Date", cell: (r) => day(r.as_of_date) },
                  { key: "r", label: "Risk", num: true, cell: (r) => dec(r.risk_score) },
                  { key: "l", label: "Reliability", num: true, cell: (r) => dec(r.reliability_score) },
                  { key: "c", label: "Category", cell: (r) => <Risk level={r.risk_category} /> },
                ]}>
                  <Lines rows={d.history} x="as_of_date" fx={month} fy={(v) => dec(v, 0)} domain={[0, 100]} series={[{ key: "risk_score", label: "Risk", color: "var(--s2)" }, { key: "reliability_score", label: "Reliability", color: "var(--s1)" }]} />
                </ChartPanel>
                <Load q={perf} h={320}>
                  {(p) => (
                    <ChartPanel title="On-time purchase orders by month" origin={perf.meta?.data_origin} rows={p} columns={[
                      { key: "m", label: "Month", cell: (r) => month(r.po_month) },
                      { key: "n", label: "Orders", num: true, cell: (r) => int(r.purchase_orders) },
                      { key: "o", label: "On time", num: true, cell: (r) => (r.otd_pct === null ? "–" : `${dec(r.otd_pct)}%`) },
                      { key: "s", label: "Spend", num: true, cell: (r) => usd(r.spend) },
                    ]}>
                      <Lines rows={p} x="po_month" fx={month} fy={(v) => `${dec(v, 0)}%`} domain={[0, 100]} series={[{ key: "otd_pct", label: "On time" }]} />
                    </ChartPanel>
                  )}
                </Load>
              </div>
              <div className="mt-4">
                <Panel title="Products supplied" origin="synthetic" flush>
                  <Table rows={d.products} rowKey={(r) => r.product_id} caption="Products supplied" columns={[
                    { key: "p", label: "Product", cell: (r) => <>{r.name} {r.is_primary && <Tag tone="accent">Primary source</Tag>}</> },
                    { key: "u", label: "Unit cost", num: true, cell: (r) => usd(r.unit_cost) },
                    { key: "l", label: "Lead time, days", num: true, cell: (r) => int(r.lead_time_days) },
                    { key: "c", label: "Units per month", num: true, cell: (r) => int(r.capacity_per_month) },
                  ]} />
                </Panel>
              </div>
            </>
          );
        }}
      </Load>
    </>
  );
}
