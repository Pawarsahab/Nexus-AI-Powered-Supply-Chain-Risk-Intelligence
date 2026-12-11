"use client";

import { useMemo, useState } from "react";
import { HBars } from "@/components/charts";
import { FilterBar } from "@/components/filters";
import { NetworkView } from "@/components/network-view";
import { ServerTable, Table } from "@/components/table";
import { Empty, Facts, Labeled, Load, Note, PageHeader, Panel, Risk, riskTone, Tabs, Tag } from "@/components/ui";
import { dec, int, share, usd, words } from "@/lib/format";
import { useApi, useFilterOptions, useFilters } from "@/lib/hooks";
import { lanes as toLanes, nodeRisk } from "@/lib/network";
import type { Disruption, GraphEdge, GraphNode, Kpi, NetworkPath, NodeMetrics } from "@/lib/types";

type View = "map" | "critical" | "paths" | "disruption" | "concentration";
type Graph = { nodes: GraphNode[]; edges: GraphEdge[] };

export default function Network() {
  const [view, setView] = useState<View>("map");
  const g = useApi<Graph>("/network/graph");
  const [lost, setLost] = useState<string[]>([]);
  return (
    <>
      <PageHeader title="Network">How goods flow from suppliers through warehouses to customers, and what breaks if one part fails.</PageHeader>
      <div className="mb-4">
        <Tabs label="Network views" value={view} onChange={setView} items={[
          { id: "map", label: "Flow" }, { id: "critical", label: "Critical points" }, { id: "paths", label: "Routes between places" },
          { id: "disruption", label: "Simulate a failure" }, { id: "concentration", label: "Concentration" },
        ]} />
      </div>
      <Load q={g} h={640}>
        {(d) => (
          <>
            {view === "map" && <Flow g={d} origin={g.meta?.data_origin} fail={(id) => { setLost([id]); setView("disruption"); }} />}
            {view === "critical" && <Critical fail={(id) => { setLost([id]); setView("disruption"); }} />}
            {view === "paths" && <Paths g={d} />}
            {view === "disruption" && <Failure g={d} lost={lost} setLost={setLost} />}
            {view === "concentration" && <Concentration />}
          </>
        )}
      </Load>
    </>
  );
}

function Impact({ m }: { m: NodeMetrics }) {
  return (
    <Facts items={[
      ["Demand lost if it fails", share(m.share_units_lost)], ["Value lost, 12 months", usd(m.value_lost)],
      ["Regions cut off", int(m.regions_cut)], ["Products affected", int(m.products_affected)],
      ["Betweenness", dec(m.betweenness, 4)], ["PageRank", dec(m.pagerank, 4)],
      ["Single point of failure", m.is_articulation_point ? "Yes" : "No"], ["Risk score", m.risk_score === null ? "None" : dec(m.risk_score)],
    ]} />
  );
}

function Flow({ g, origin, fail }: { g: Graph; origin: unknown; fail: (id: string) => void }) {
  const { filters } = useFilters();
  const opt = useFilterOptions();
  const [carrier, setCarrier] = useState("");
  const [idle, setIdle] = useState(false);
  const [transfers, setTransfers] = useState(false);
  const [sel, setSel] = useState<string | null>(null);
  const lanes = useMemo(() => {
    const all = toLanes(g.nodes, g.edges, { market: filters.market, carrier: carrier || undefined, activeOnly: !idle, transfers });
    const only = filters.supplier_id ? `S:${filters.supplier_id}` : filters.warehouse_id ? `W:${filters.warehouse_id}` : filters.order_region ? `R:${filters.order_region}` : null;
    return only ? all.filter((l) => l.source === only || l.target === only) : all;
  }, [g, filters, carrier, idle, transfers]);
  const node = g.nodes.find((n) => n.id === sel);
  const name = (id: string) => g.nodes.find((n) => n.id === id)?.label ?? id;
  const own = lanes.filter((l) => l.source === sel || l.target === sel).sort((a, b) => b.units - a.units);
  const carriers = g.nodes.filter((n) => n.type === "carrier");
  return (
    <>
      <FilterBar use={["market", "order_region", "warehouse_id", "supplier_id"]} />
      <div className="grid items-start gap-4 xl:grid-cols-[minmax(0,1fr)_340px]">
        <Panel
          title="Suppliers, warehouses, regions"
          sub={`${int(lanes.length)} lanes shown. Thicker lines carry more units. Within each column, the place whose loss hurts most is at the top.`}
          origin={origin}
          flush
          actions={
            <div className="flex flex-wrap items-center gap-3 text-[13px]">
              <select className="field" aria-label="Carrier" value={carrier} onChange={(e) => setCarrier(e.target.value)}>
                <option value="">All carriers</option>
                {carriers.map((c) => <option key={c.id} value={c.id}>{c.label}</option>)}
              </select>
              <label className="flex items-center gap-1.5"><input type="checkbox" checked={idle} onChange={(e) => setIdle(e.target.checked)} /> Unused lanes</label>
              <label className="flex items-center gap-1.5"><input type="checkbox" checked={transfers} onChange={(e) => setTransfers(e.target.checked)} /> Transfers (dashed)</label>
            </div>
          }
        >
          {lanes.length ? <NetworkView key={`${filters.market}${filters.supplier_id}${filters.warehouse_id}${filters.order_region}${carrier}`} nodes={g.nodes} lanes={lanes} selected={sel} onSelect={setSel} /> : <div className="px-4 pb-4"><Empty>No lanes match these filters.</Empty></div>}
          <div className="flex flex-wrap items-center gap-3 border-t border-line px-4 py-2 text-xs text-ink-2">
            Impact if lost:
            {(["critical", "high", "medium", "low", "none"] as const).map((r) => <Risk key={r} level={r} />)}
            <span>Transfer volumes are not recorded, so dashed lines have no thickness scale.</span>
          </div>
        </Panel>
        <div className="space-y-4">
          <Panel title={node ? node.label : "Pick a place"} sub={node ? [words(node.type), node.name, node.country ?? node.market].filter(Boolean).join(", ") : undefined} origin={node && "derived"}>
            {!node ? <p className="text-[13px] text-ink-2">Select a box to see its lanes and what its loss would mean. <select className="field mt-2 w-full" aria-label="Pick a place" value="" onChange={(e) => setSel(e.target.value)}><option value="">Or choose from a list</option>{g.nodes.filter((n) => n.type !== "carrier").map((n) => <option key={n.id} value={n.id}>{n.label}</option>)}</select></p> : (
              <div className="space-y-4">
                <Risk level={nodeRisk(node)} />
                {node.metrics && <Impact m={node.metrics} />}
                {node.type !== "region" && <button type="button" className="btn" onClick={() => fail(node.id)}>Simulate its failure</button>}
                <div>
                  <h3 className="mb-1 text-xs text-ink-3">Busiest lanes</h3>
                  <ul className="space-y-1 text-[13px]">
                    {own.slice(0, 6).map((l) => {
                      const other = l.source === node.id ? l.target : l.source;
                      const r = l.routes[0];
                      return <li key={l.id} className="flex justify-between gap-2"><span className="truncate">{l.source === node.id ? "to" : "from"} {name(other)}</span><span className="text-ink-2 tabular-nums">{l.kind === "transfer" ? `${r.days} d` : `${int(l.units)} units, ${r.days} d`}</span></li>;
                    })}
                    {!own.length && <li className="text-ink-2">No lanes in the current view.</li>}
                  </ul>
                </div>
              </div>
            )}
          </Panel>
          <Panel title="Carriers" sub="Carriers run the lanes, so they have no box of their own." origin="derived" flush>
            <Table
              rows={[...carriers].sort((a, b) => (b.metrics?.share_units_lost ?? 0) - (a.metrics?.share_units_lost ?? 0))}
              rowKey={(r) => r.id}
              caption="Carriers"
              onRow={(r) => fail(r.id)}
              columns={[
                { key: "c", label: "Carrier", cell: (r) => r.label },
                { key: "l", label: "Demand lost if it fails", num: true, cell: (r) => share(r.metrics?.share_units_lost) },
              ]}
            />
          </Panel>
          {opt && filters.market && <p className="text-xs text-ink-3">Market filter keeps lanes that end in {filters.market}.</p>}
        </div>
      </div>
    </>
  );
}

function Critical({ fail }: { fail: (id: string) => void }) {
  const [type, setType] = useState("");
  return (
    <ServerTable<NodeMetrics>
      title="Critical points"
      sub="Share of the last 12 months' demand that could not be served if this point failed and nothing else changed. Open one to simulate it."
      path="/network/nodes"
      params={{ node_type: type || undefined }}
      defaultSort="-share_units_lost"
      rowKey={(r) => r.node_key}
      onRow={(r) => fail(r.node_key)}
      search="Name or code"
      actions={
        <select className="field" aria-label="Type of place" value={type} onChange={(e) => setType(e.target.value)}>
          <option value="">All types</option>
          {["supplier", "warehouse", "dc", "carrier", "region"].map((t) => <option key={t} value={t}>{words(t)}</option>)}
        </select>
      }
      columns={[
        { key: "l", label: "Place", sort: "label", cell: (r) => <span className="font-medium">{r.label}</span> },
        { key: "t", label: "Type", cell: (r) => words(r.node_type) },
        { key: "c", label: "Impact", cell: (r) => <Risk level={r.criticality} /> },
        { key: "u", label: "Demand lost", sort: "share_units_lost", num: true, cell: (r) => share(r.share_units_lost) },
        { key: "v", label: "Value lost", num: true, cell: (r) => usd(r.value_lost) },
        { key: "p", label: "Products", num: true, cell: (r) => int(r.products_affected) },
        { key: "rg", label: "Regions cut", num: true, cell: (r) => int(r.regions_cut) },
        { key: "b", label: "Betweenness", sort: "betweenness", num: true, cell: (r) => dec(r.betweenness, 4) },
        { key: "pr", label: "PageRank", sort: "pagerank", num: true, cell: (r) => dec(r.pagerank, 4) },
        { key: "a", label: "Single point of failure", cell: (r) => (r.is_articulation_point ? <Tag tone="bad">Yes</Tag> : "No") },
      ]}
    />
  );
}

const placeOptions = (g: Graph, types: string[]) =>
  g.nodes.filter((n) => types.includes(n.type)).sort((a, b) => a.label.localeCompare(b.label)).map((n) => <option key={n.id} value={n.id}>{n.label}{n.country ? ` (${n.country})` : ""}</option>);

function Paths({ g }: { g: Graph }) {
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [by, setBy] = useState<"combined" | "cost" | "days">("combined");
  const [avoid, setAvoid] = useState("");
  const q = useApi<{ paths: NetworkPath[] }>(from && to ? "/network/paths" : null, {
    source: from, target: to, by, k: 5, avoid_carriers: avoid.startsWith("C:") ? avoid : undefined, avoid_nodes: avoid && !avoid.startsWith("C:") ? avoid : undefined,
  });
  const name = (id: string) => g.nodes.find((n) => n.id === id)?.label ?? id;
  return (
    <Panel title="Routes between two places" sub="The best route and up to 4 alternatives." origin={q.meta?.data_origin}>
      <div className="mb-4 flex flex-wrap items-end gap-3">
        <Labeled label="From"><select className="field w-52" value={from} onChange={(e) => setFrom(e.target.value)}><option value="">Choose a supplier or warehouse</option>{placeOptions(g, ["supplier", "warehouse", "dc"])}</select></Labeled>
        <Labeled label="To"><select className="field w-52" value={to} onChange={(e) => setTo(e.target.value)}><option value="">Choose a region or warehouse</option>{placeOptions(g, ["region", "warehouse", "dc"])}</select></Labeled>
        <Labeled label="Avoid"><select className="field w-44" value={avoid} onChange={(e) => setAvoid(e.target.value)}><option value="">Nothing</option>{placeOptions(g, ["carrier", "warehouse", "dc"])}</select></Labeled>
        <Tabs label="Rank by" value={by} onChange={setBy} items={[{ id: "combined", label: "Cost and time" }, { id: "cost", label: "Cost" }, { id: "days", label: "Time" }]} />
      </div>
      {!from || !to ? <Empty>Choose where the goods start and where they need to go.</Empty> : (
        <Load q={q} h={200}>
          {(d) => d.paths.length === 0 ? <Empty>No route connects these two places{avoid && ` without ${name(avoid)}`}.</Empty> : (
            <ol className="divide-y divide-line">
              {d.paths.map((p, i) => (
                <li key={i} className="flex flex-wrap items-start justify-between gap-3 py-3">
                  <div className="min-w-0 space-y-1">
                    <div className="font-medium">{p.nodes.map(name).join(" → ")}</div>
                    <ul className="text-xs text-ink-2">
                      {p.legs.map((l, j) => <li key={j}>{name(l.from)} to {name(l.to)}: {name(l.carrier)} by {l.mode}, {usd(l.cost_per_unit)} a unit, {l.transit_days} days</li>)}
                    </ul>
                  </div>
                  <div className="text-right tabular-nums"><div className="font-medium">{usd(p.cost_per_unit)} a unit</div><div className="text-[13px] text-ink-2">{p.transit_days} days{i === 0 ? ", best" : ""}</div></div>
                </li>
              ))}
            </ol>
          )}
        </Load>
      )}
    </Panel>
  );
}

function Failure({ g, lost, setLost }: { g: Graph; lost: string[]; setLost: (x: string[]) => void }) {
  const nodes = lost.filter((x) => !x.startsWith("C:"));
  const carriers = lost.filter((x) => x.startsWith("C:"));
  const q = useApi<Disruption>(lost.length ? "/network/disruption" : null, { nodes: nodes.join(","), carriers: carriers.join(",") });
  const opt = useFilterOptions();
  const name = (id: string) => g.nodes.find((n) => n.id === id)?.label ?? id;
  const product = (id: number) => opt?.products.find((p) => p.product_id === id)?.name ?? `Product ${id}`;
  return (
    <Panel title="What if these fail?" sub="Counts the demand left with no route at all. It does not check whether the remaining lanes have room; a scenario does." origin={q.meta?.data_origin}>
      <div className="mb-4 flex flex-wrap items-center gap-2">
        {lost.map((x) => <button key={x} type="button" className="btn" onClick={() => setLost(lost.filter((y) => y !== x))} aria-label={`Remove ${name(x)}`}>{name(x)} ×</button>)}
        <select className="field w-60" aria-label="Add a failure" value="" onChange={(e) => e.target.value && !lost.includes(e.target.value) && setLost([...lost, e.target.value])}>
          <option value="">{lost.length ? "Add another" : "Choose what fails"}</option>
          <optgroup label="Suppliers">{placeOptions(g, ["supplier"])}</optgroup>
          <optgroup label="Warehouses">{placeOptions(g, ["warehouse", "dc"])}</optgroup>
          <optgroup label="Carriers">{placeOptions(g, ["carrier"])}</optgroup>
        </select>
      </div>
      {!lost.length ? <Empty>Choose a supplier, warehouse or carrier to take out of the network.</Empty> : (
        <Load q={q} h={260}>
          {(d) => (
            <div className="space-y-5">
              <div className="flex flex-wrap items-end gap-x-8 gap-y-3">
                <div><div className="text-[44px] leading-none font-semibold">{share(d.share_units_lost)}</div><div className="mt-1 text-[13px] text-ink-2">of 12 months&rsquo; demand could not be served</div></div>
              </div>
              <Facts cols={4} items={[["Units", int(d.units_lost)], ["Value", usd(d.value_lost)], ["Products affected", int(d.products_affected)], ["Regions cut off completely", d.regions_cut.length ? d.regions_cut.join(", ") : "None"]]} />
              {d.largest_lost_flows.length > 0 && (
                <div className="-mx-4">
                  <Table rows={d.largest_lost_flows} rowKey={(r) => `${r.product_id}-${r.order_region}`} caption="Largest lost flows" columns={[
                    { key: "p", label: "Product", cell: (r) => product(r.product_id) },
                    { key: "r", label: "Region", cell: (r) => r.order_region },
                    { key: "u", label: "Units", num: true, cell: (r) => int(r.units) },
                    { key: "v", label: "Value", num: true, cell: (r) => usd(r.value) },
                    { key: "c", label: "Customers", num: true, cell: (r) => int(r.customers) },
                  ]} />
                </div>
              )}
              {d.units_lost === 0 && <Note tone="good">Every product still has at least one route to every region that buys it.</Note>}
            </div>
          )}
        </Load>
      )}
    </Panel>
  );
}

function Concentration() {
  const { filters } = useFilters();
  const q = useApi<Kpi[]>("/kpis", filters);
  const sup = useApi<NodeMetrics[]>("/network/nodes", { node_type: "supplier", sort: "-share_units_lost", page_size: 12 });
  return (
    <div className="grid items-start gap-4 lg:grid-cols-2">
      <Panel title="How concentrated spend is, by department" sub="Herfindahl index of supplier spend. 1 means a single supplier; 0.25 is four equal ones." origin="synthetic">
        <Load q={q} h={340}>
          {(d) => {
            const k = d.find((x) => x.key === "supplier_concentration_hhi");
            const rows = Object.entries(k?.breakdown ?? {}).map(([name, v]) => ({ name, v })).sort((a, b) => b.v - a.v);
            return rows.length ? <div style={{ height: 32 * rows.length }}><HBars rows={rows} name="name" value="v" width={130} fmt={(v) => dec(v, 2)} label="Index" /></div> : <Empty>No purchase orders match these filters.</Empty>;
          }}
        </Load>
      </Panel>
      <Panel title="Suppliers you depend on most" sub="Share of demand that has no other route or source if the supplier fails." origin="derived">
        <Load q={sup} h={340}>
          {(d) => {
            const rows = d.filter((x) => x.share_units_lost > 0).map((x) => ({ name: x.label, v: 100 * x.share_units_lost, c: x.criticality }));
            return rows.length ? <div style={{ height: 32 * rows.length }}><HBars rows={rows} name="name" value="v" width={70} fmt={(v) => `${dec(v)}%`} label="Demand lost" colorOf={(r) => riskTone(r.c)} /></div> : <Empty>No single supplier failure cuts any demand.</Empty>;
          }}
        </Load>
      </Panel>
    </div>
  );
}
