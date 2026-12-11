"use client";

import { ArrowLeft } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { ChartPanel, HBars } from "@/components/charts";
import { plain } from "@/components/data";
import { Table } from "@/components/table";
import { Facts, Load, Note, PageHeader, Panel, Risk } from "@/components/ui";
import { day, dec, int, prob, share, signed, stamp, usd, words } from "@/lib/format";
import { useApi, useFilters } from "@/lib/hooks";
import type { LiveScore, ShipmentDetail } from "@/lib/types";

export default function ShipmentPage() {
  const { id } = useParams<{ id: string }>();
  const { query } = useFilters();
  const s = useApi<ShipmentDetail>(`/shipments/${encodeURIComponent(id)}`);
  const score = useApi<LiveScore>(s.data ? `/shipments/${encodeURIComponent(id)}/score` : null);
  return (
    <>
      <Link href={`/shipments${query ? `?${query}` : ""}`} className="mb-2 inline-flex items-center gap-1 text-[13px] text-ink-2 hover:text-ink"><ArrowLeft size={14} aria-hidden /> Shipments</Link>
      <PageHeader title={`Shipment ${id}`}>{s.data && `${s.data.shipping_mode} to ${s.data.order_region}, ordered ${day(s.data.order_date)}`}</PageHeader>
      <Load q={s} h={400}>
        {(d) => (
          <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
            <div className="space-y-4">
              <Load q={score} h={300}>
                {(x) => {
                  const rows = x.top_features.map((f) => ({ ...f, name: `${words(f.feature)}: ${plain(f.value)}` }));
                  return (
                    <>
                      <Panel title="Delay risk" sub={`Scored now with ${x.model.name} ${x.model.version}.`} origin={score.meta?.data_origin}>
                        <div className="flex flex-wrap items-center gap-x-8 gap-y-3">
                          <div>
                            <div className="text-[44px] leading-none font-semibold">{prob(x.probability)}</div>
                            <div className="mt-1 text-[13px] text-ink-2">chance of arriving late</div>
                          </div>
                          <div className="space-y-1 text-[13px]">
                            <Risk level={x.risk_band} />
                            <p>The model says <strong>{x.predicted_class ? "late" : "on time"}</strong>; its cut-off is {share(x.threshold)}.</p>
                          </div>
                        </div>
                        {x.intervention && (
                          <div className="mt-4 rounded-md bg-accent-wash px-4 py-3">
                            <h3 className="text-[13px] font-semibold">What to do</h3>
                            <p>{x.intervention}</p>
                          </div>
                        )}
                      </Panel>
                      <ChartPanel
                        title="What drives this score"
                        sub="Orange pushes towards late, blue towards on time. Values are the model's contributions in log-odds."
                        origin="derived"
                        rows={rows}
                        h={36 * rows.length + 8}
                        columns={[
                          { key: "n", label: "Factor", cell: (r) => r.name },
                          { key: "c", label: "Contribution", num: true, cell: (r) => signed(r.contribution, (v) => dec(v, 2)) },
                        ]}
                      >
                        <HBars rows={rows} name="name" value="contribution" width={250} fmt={(v) => signed(v, (z) => dec(z, 2))} label="Contribution" colorOf={(r) => (r.contribution > 0 ? "var(--s2)" : "var(--s1)")} />
                      </ChartPanel>
                    </>
                  );
                }}
              </Load>
              <Panel title="Stored predictions" sub="Scores saved by the batch runs. The demo model was trained on rebuilt labels and is not used for decisions." origin="derived" flush>
                {d.predictions.length ? (
                  <Table
                    rows={d.predictions}
                    rowKey={(r) => r.batch_id}
                    caption="Stored predictions"
                    columns={[
                      { key: "m", label: "Model", cell: (r) => `${r.model} ${r.version}` },
                      { key: "p", label: "Chance of being late", num: true, cell: (r) => prob(r.probability) },
                      { key: "b", label: "Risk", cell: (r) => <Risk level={r.risk_band} /> },
                      { key: "t", label: "Scored", cell: (r) => stamp(r.predicted_at) },
                    ]}
                  />
                ) : <p className="px-4 pb-4 text-[13px] text-ink-2">None stored. Batch scores cover January 2018 only; the score above is computed live.</p>}
              </Panel>
            </div>
            <div className="space-y-4">
              <Panel title="Details" origin="real and synthetic">
                <Facts items={[
                  ["Outcome", `${d.delivery_status}${d.delay_days ? ` (${d.delay_days > 0 ? "+" : ""}${d.delay_days} days)` : ""}`],
                  ["Order", d.order_id], ["Promised", day(d.promised_date)], ["Delivered", day(d.actual_date)],
                  ["Market", d.market], ["Segment", d.customer_segment], ["Units", int(d.units)], ["Order value", usd(d.order_value)],
                  ["Warehouse (synthetic)", d.warehouse_code ?? "–"], ["Carrier (synthetic)", d.carrier_code ?? "–"], ["Freight (synthetic)", usd(d.freight_cost)],
                ]} />
              </Panel>
              <Panel title="Events" origin={d.events[0]?.data_origin}>
                <ol className="relative space-y-3 border-l border-line-strong pl-4">
                  {d.events.map((e, i) => (
                    <li key={i} className="relative">
                      <span aria-hidden className="absolute top-1.5 -left-[21px] size-2 rounded-full bg-accent" />
                      <div className="font-medium">{words(e.event_type)}</div>
                      <div className="text-xs text-ink-2">{e.event_ts.slice(0, 16).replace("T", " ")}{e.location && `, ${e.location}`}</div>
                    </li>
                  ))}
                </ol>
              </Panel>
              <Note>Event times inside the day are synthetic; the order, promise and delivery dates are real.</Note>
            </div>
          </div>
        )}
      </Load>
    </>
  );
}
