"use client";

import { TrendingUp } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { HBars } from "@/components/charts";
import { FilterBar } from "@/components/filters";
import { ServerTable, Table, type Column } from "@/components/table";
import { Empty, Facts, Load, Meter, Note, PageHeader, Panel, Risk, riskTone, Tabs, Tag } from "@/components/ui";
import { dec, int, share, supplierNote, usd, words } from "@/lib/format";
import { useApi, useFilterOptions, useFilters } from "@/lib/hooks";
import type { Alternative, ScoreMethod, Supplier, SupplierCompare } from "@/lib/types";

type View = "ranking" | "compare" | "alternatives" | "method";

export default function Suppliers() {
  const { filters, query, set } = useFilters();
  const router = useRouter();
  const [view, setView] = useState<View>("ranking");
  const [picked, setPicked] = useState<Supplier[]>([]);
  const ids = picked.map((p) => p.supplier_id);
  const toggle = (s: Supplier) =>
    setPicked((x) => (x.some((y) => y.supplier_id === s.supplier_id) ? x.filter((y) => y.supplier_id !== s.supplier_id) : x.length < 4 ? [...x, s] : x));
  const columns: Column<Supplier>[] = [
    {
      key: "pick", label: "Compare", cell: (r) => (
        <input
          type="checkbox"
          aria-label={`Compare ${r.code}`}
          checked={ids.includes(r.supplier_id)}
          disabled={!ids.includes(r.supplier_id) && ids.length >= 4}
          onClick={(e) => e.stopPropagation()}
          onChange={() => toggle(r)}
          className="size-4 accent-[var(--accent)]"
        />
      ),
    },
    { key: "code", label: "Supplier", sort: "code", cell: (r) => <><span className="font-medium">{r.code}</span><span className="block text-xs text-ink-3">{supplierNote(r.name)}</span></> },
    { key: "country", label: "Country", sort: "country", cell: (r) => r.country },
    { key: "tier", label: "Tier", sort: "tier", num: true, cell: (r) => r.tier },
    { key: "risk", label: "Risk score", sort: "risk_score", cell: (r) => <Meter value={r.risk_score} label={dec(r.risk_score)} tone={riskTone(r.risk_category)} /> },
    { key: "cat", label: "Category", cell: (r) => <Risk level={r.risk_category} /> },
    { key: "rel", label: "Reliability", sort: "reliability_score", num: true, cell: (r) => dec(r.reliability_score) },
    { key: "spend", label: "Spend, 6 months", sort: "spend_6m", num: true, cell: (r) => usd(r.spend_6m) },
    { key: "trend", label: "Long-run trend", cell: (r) => (r.deteriorating ? <Tag tone="bad"><TrendingUp size={12} aria-hidden className="mr-1" />Getting worse</Tag> : <span className="text-ink-3">No clear trend</span>) },
  ];
  return (
    <>
      <PageHeader title="Suppliers">Who is likely to let you down, who depends on whom, and where else you can buy.</PageHeader>
      <FilterBar use={["date_to", "supplier_id", "product_id", "risk_category"]} />
      <div className="mb-4">
        <Tabs label="Supplier views" value={view} onChange={setView} items={[
          { id: "ranking", label: "Ranking" }, { id: "compare", label: `Compare (${picked.length})` },
          { id: "alternatives", label: "Alternatives" }, { id: "method", label: "How scores work" },
        ]} />
      </div>
      {view === "ranking" && (
        <ServerTable<Supplier>
          title="Suppliers by risk"
          sub="Higher risk first. The risk score is a heuristic; the reliability score was checked against later orders. Tick up to 4 to compare."
          path="/suppliers"
          params={filters}
          defaultSort="-risk_score"
          columns={columns}
          rowKey={(r) => r.supplier_id}
          onRow={(r) => router.push(`/suppliers/${r.supplier_id}${query ? `?${query}` : ""}`)}
          search="Code, name or country"
          pageSize={40}
        />
      )}
      {view === "compare" && <Compare ids={ids} back={() => setView("ranking")} />}
      {view === "alternatives" && <Alternatives productId={filters.product_id} pick={(p) => set({ product_id: p })} />}
      {view === "method" && <Method />}
    </>
  );
}

const ROWS: { key: keyof SupplierCompare["kpis"]; label: string; f: (v: number | null) => string; better: "high" | "low" }[] = [
  { key: "otd", label: "On-time delivery", f: share, better: "high" },
  { key: "mean_delay_days", label: "Mean delay, days", f: (v) => dec(v, 2), better: "low" },
  { key: "fill_rate", label: "Fill rate", f: share, better: "high" },
  { key: "defect_rate", label: "Defect rate", f: (v) => share(v, 2), better: "low" },
  { key: "lead_time_days", label: "Lead time, days", f: (v) => dec(v), better: "low" },
  { key: "price_cv", label: "Price variation", f: (v) => share(v), better: "low" },
  { key: "spend_share", label: "Share of its department's spend", f: share, better: "low" },
  { key: "sole_source_share", label: "Share of its products with no other source", f: share, better: "low" },
  { key: "disruptions", label: "Disruptions", f: int, better: "low" },
];

function Compare({ ids, back }: { ids: number[]; back: () => void }) {
  const q = useApi<SupplierCompare[]>(ids.length ? "/suppliers/compare" : null, { ids });
  if (ids.length < 2)
    return <Empty>Tick 2 to 4 suppliers in the ranking to see them side by side. <button type="button" className="link" onClick={back}>Go to the ranking</button></Empty>;
  return (
    <Panel title="Side by side" sub="The best value in each row is marked." origin={q.meta?.data_origin} flush>
      <Load q={q} h={360}>
        {(d) => {
          const value = (s: SupplierCompare, k: string) =>
            k === "risk_score" || k === "reliability_score" ? s[k] : (s.kpis[k as keyof SupplierCompare["kpis"]] as number | null);
          const rows = [
            { key: "risk_score", label: "Risk score", f: (v: number | null) => dec(v), better: "low" },
            { key: "reliability_score", label: "Reliability score", f: (v: number | null) => dec(v), better: "high" },
            ...ROWS,
          ];
          return (
            <Table
              rows={rows}
              rowKey={(r) => r.key}
              caption="Supplier comparison"
              columns={[
                { key: "l", label: "Measure", cell: (r) => r.label },
                ...d.map((s): Column<(typeof rows)[number]> => ({
                  key: String(s.supplier_id),
                  label: `${s.code}, ${s.country}`,
                  num: true,
                  cell: (r) => {
                    const v = value(s, r.key);
                    const all = d.map((x) => value(x, r.key)).filter((x): x is number => x !== null && x !== undefined);
                    const best = r.better === "high" ? Math.max(...all) : Math.min(...all);
                    const only = all.filter((x) => x === best).length < all.length;
                    return <span className={v === best && only ? "font-semibold" : undefined}>{r.f(v)}{v === best && only && <span className="ml-1 text-xs text-good-ink">best</span>}</span>;
                  },
                })),
              ]}
            />
          );
        }}
      </Load>
    </Panel>
  );
}

function Alternatives({ productId, pick }: { productId?: string; pick: (id: string | null) => void }) {
  const opt = useFilterOptions();
  const q = useApi<Alternative[]>(productId ? `/suppliers/alternatives/${productId}` : null);
  return (
    <Panel
      title="Who else sells this product"
      sub="Ranked by risk, then cost and lead time. Capacity shows whether they could take the volume."
      origin={q.meta?.data_origin}
      flush
      actions={
        <select className="field max-w-60" aria-label="Product" value={productId ?? ""} onChange={(e) => pick(e.target.value || null)}>
          <option value="">Choose a product</option>
          {opt?.products.map((p) => <option key={p.product_id} value={p.product_id}>{p.name}</option>)}
        </select>
      }
    >
      <div className="pb-2">
        {!productId ? <div className="px-4 pb-2"><Empty>Choose a product to list its suppliers.</Empty></div> : (
          <Load q={q} h={200} empty="No supplier in the catalogue sells this product.">
            {(d) => (
              <>
                {d.length === 1 && <div className="px-4 pb-2"><Note tone="warn">This product has a single source. If {d[0].code} fails, there is nowhere else to buy it.</Note></div>}
                <Table
                  rows={d}
                  rowKey={(r) => r.supplier_id}
                  caption="Alternative suppliers"
                  columns={[
                    { key: "s", label: "Supplier", cell: (r) => <span className="font-medium">{r.code} {r.is_primary && <Tag tone="accent">Primary</Tag>}</span> },
                    { key: "c", label: "Country", cell: (r) => r.country },
                    { key: "r", label: "Risk", cell: (r) => <span className="inline-flex items-center gap-2"><Risk level={r.risk_category} /> {dec(r.risk_score)}</span> },
                    { key: "rel", label: "Reliability", num: true, cell: (r) => dec(r.reliability_score) },
                    { key: "u", label: "Unit cost", num: true, cell: (r) => usd(r.unit_cost) },
                    { key: "lt", label: "Lead time, days", num: true, cell: (r) => int(r.lead_time_days) },
                    { key: "cap", label: "Units per month", num: true, cell: (r) => int(r.capacity_per_month) },
                    { key: "moq", label: "Minimum order", num: true, cell: (r) => int(r.moq) },
                  ]}
                />
              </>
            )}
          </Load>
        )}
      </div>
    </Panel>
  );
}

function Method() {
  const q = useApi<ScoreMethod>("/suppliers/method");
  return (
    <Load q={q} h={300}>
      {(m) => {
        const rel = Object.entries(m.reliability).map(([k, v]) => ({ name: words(k), w: v.weight, worst: v.worst, best: v.best }));
        const risk = Object.entries(m.risk.weights).map(([k, v]) => ({ name: words(k), w: v }));
        return (
          <div className="grid gap-4 lg:grid-cols-2">
            <Panel title="Reliability score" sub="How well the supplier has delivered. 100 is best. Checked against the following months' orders." origin="config">
              <div style={{ height: 32 * rel.length }}><HBars rows={rel} name="name" value="w" fmt={(v) => share(v, 0)} label="Weight" /></div>
              <div className="mt-3 -mx-4">
                <Table rows={rel} rowKey={(r) => r.name} caption="Reliability bounds" columns={[
                  { key: "n", label: "Measure", cell: (r) => r.name },
                  { key: "w", label: "Scores 0 at", num: true, cell: (r) => r.worst },
                  { key: "b", label: "Scores 100 at", num: true, cell: (r) => r.best },
                ]} />
              </div>
            </Panel>
            <Panel title="Risk score" sub="Reliability combined with how exposed you are to this supplier. 100 is worst. It is a heuristic: no real supplier failures exist to test it on." origin="config">
              <div style={{ height: 32 * risk.length }}><HBars rows={risk} name="name" value="w" fmt={(v) => share(v, 0)} label="Weight" /></div>
              <div className="mt-4">
                <Facts items={[
                  ...Object.entries(m.risk.categories).map(([k, v]): [string, string] => [`${words(k)} starts at`, String(v)]),
                  ["Window", `${m.window_months} months`], ["Method version", m.method_version],
                ]} />
              </div>
            </Panel>
          </div>
        );
      }}
    </Load>
  );
}
