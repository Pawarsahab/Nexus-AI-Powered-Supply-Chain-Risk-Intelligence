"use client";

import { Plus, Trash2 } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useState } from "react";
import { ServerTable, Table } from "@/components/table";
import { Empty, ErrorNote, Labeled, Load, Note, PageHeader, Panel, Status, Tag, useToast } from "@/components/ui";
import { send } from "@/lib/api";
import { dec, signed, stamp, words } from "@/lib/format";
import { refresh, useAction, useApi, useFilterOptions, useMe } from "@/lib/hooks";
import { can } from "@/lib/roles";
import { changeFormat, groupLabel, impactFormat, newShock, SHOCK_LABEL, shockText, verdict } from "@/lib/scenario";
import type { Envelope, GraphNode, ImpactRow, ScenarioResult, ScenarioRow, ScenarioSpec, ScenarioTemplates, Shock } from "@/lib/types";

export default function Scenarios() {
  const sp = useSearchParams();
  const { user } = useMe();
  const t = useApi<ScenarioTemplates>("/scenarios/templates");
  const [spec, setSpec] = useState<ScenarioSpec>({ name: "Demand +20%", shocks: [{ type: "demand_change", pct: 20 }] });
  const [picked, setPicked] = useState<number | null>(null);
  const run = useAction();
  const toast = useToast();
  const fromUrl = Number(sp.get("scenario")) || null;
  const id = picked ?? fromUrl;
  const result = useApi<ScenarioResult>(id ? `/scenarios/${id}` : null);
  const simulate = async () => {
    const r = await run.run(() => send<Envelope<ScenarioResult>>("POST", "/scenarios/simulate", { spec, reuse: true }));
    if (r) {
      setPicked(r.data.scenario_id);
      toast(r.data.reused ? "Showing the stored result of the same scenario" : "Scenario finished");
      void refresh("/scenarios");
    }
  };
  const allowed = can(user?.role, "simulate");
  return (
    <>
      <PageHeader title="Scenarios">Try a disruption before it happens: what it costs if nothing changes, and how much a new plan wins back.</PageHeader>
      <div className="grid items-start gap-4 xl:grid-cols-[380px_minmax(0,1fr)]">
        <div className="space-y-4">
          <Panel title="Build a scenario" origin="config">
            <Load q={t} h={280}>
              {(d) => (
                <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); void simulate(); }}>
                  <Labeled label="Start from">
                    <select className="field" value="" onChange={(e) => { const x = d.templates[Number(e.target.value)]; if (x) setSpec(structuredClone(x)); }}>
                      <option value="">Choose a ready-made scenario</option>
                      {d.templates.map((x, i) => <option key={x.name} value={i}>{x.name}</option>)}
                    </select>
                  </Labeled>
                  <Labeled label="Name"><input className="field" required maxLength={120} value={spec.name} onChange={(e) => setSpec({ ...spec, name: e.target.value })} /></Labeled>
                  <fieldset className="space-y-2">
                    <legend className="text-[13px] font-medium">What happens</legend>
                    {spec.shocks.map((s, i) => (
                      <ShockEditor key={i} s={s} limits={d.limits} onChange={(x) => setSpec({ ...spec, shocks: spec.shocks.map((y, j) => (j === i ? x : y)) })}
                        onRemove={spec.shocks.length > 1 ? () => setSpec({ ...spec, shocks: spec.shocks.filter((_, j) => j !== i) }) : undefined} />
                    ))}
                    {spec.shocks.length < 5 && <button type="button" className="btn btn-quiet" onClick={() => setSpec({ ...spec, shocks: [...spec.shocks, newShock("lead_time_change")] })}><Plus size={14} aria-hidden /> Add another event</button>}
                  </fieldset>
                  {run.error && <ErrorNote error={run.error} />}
                  <button className="btn btn-primary w-full" disabled={run.busy || !allowed}>{run.busy ? "Solving, this takes up to a minute" : "Run scenario"}</button>
                  {user && !allowed && <Note>Your role can read scenarios but not run them.</Note>}
                </form>
              )}
            </Load>
          </Panel>
          <ServerTable<ScenarioRow>
            title="Past scenarios" path="/scenarios" rowKey={(r) => r.scenario_id} onRow={(r) => setPicked(r.scenario_id)} selected={id} pageSize={10} search="Name"
            columns={[
              { key: "n", label: "Scenario", sort: "name", cell: (r) => <><span className="font-medium">{r.name}</span><span className="block text-xs text-ink-3">{stamp(r.created_at)}</span></> },
              { key: "s", label: "Status", cell: (r) => <Status value={r.status} /> },
            ]}
          />
        </div>
        {id ? <Load q={result} h={560}>{(d) => <Result r={d} origin={result.meta?.data_origin} maySubmit={!!user && !!t.data?.submit_roles.includes(user.role)} />}</Load>
          : <Panel><Empty>Run a scenario, or open a past one, to see what it does to cost, service, stock and risk.</Empty></Panel>}
      </div>
    </>
  );
}

function ShockEditor({ s, limits, onChange, onRemove }: { s: Shock; limits: ScenarioTemplates["limits"]; onChange: (s: Shock) => void; onRemove?: () => void }) {
  const opt = useFilterOptions();
  const g = useApi<{ nodes: GraphNode[] }>(s.type === "route_unavailable" ? "/network/graph" : null);
  const supplierList = opt?.suppliers.map((x) => <option key={x.code} value={x.code}>{x.code} ({x.country})</option>);
  const num = (label: string, value: number, [min, max]: [number, number], set: (v: number) => void) => (
    <Labeled label={label} hint={`Between ${min} and ${max}`}>
      <input className="field" type="number" required min={min} max={max} value={Number.isNaN(value) ? "" : value} onChange={(e) => set(e.target.valueAsNumber)} />
    </Labeled>
  );
  return (
    <div className="space-y-2 rounded-md bg-sunken p-3">
      <div className="flex gap-2">
        <select className="field min-w-0 flex-1" aria-label="Event type" value={s.type} onChange={(e) => onChange(newShock(e.target.value as Shock["type"]))}>
          {Object.entries(SHOCK_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
        {onRemove && <button type="button" className="btn btn-quiet px-2" aria-label="Remove this event" onClick={onRemove}><Trash2 size={14} aria-hidden /></button>}
      </div>
      {s.type === "supplier_unavailable" && <Labeled label="Supplier"><select className="field" value={s.supplier} onChange={(e) => onChange({ ...s, supplier: e.target.value })}><option value="top_volume">The largest supplier</option>{supplierList}</select></Labeled>}
      {s.type === "demand_change" && num("Change, %", s.pct, limits.demand_pct, (pct) => onChange({ ...s, pct }))}
      {s.type === "transport_cost_change" && num("Change, %", s.pct, limits.transport_pct, (pct) => onChange({ ...s, pct }))}
      {s.type === "lead_time_change" && (
        <>
          {num("Extra days", s.days, limits.lead_days, (days) => onChange({ ...s, days }))}
          <Labeled label="Supplier"><select className="field" value={s.supplier} onChange={(e) => onChange({ ...s, supplier: e.target.value })}><option value="all">All suppliers</option>{supplierList}</select></Labeled>
        </>
      )}
      {s.type === "route_unavailable" && (
        <Labeled label="What is lost">
          <select className="field" value={s.carrier ?? "busiest_inbound"} onChange={(e) => onChange(e.target.value === "busiest_inbound" ? { type: s.type, route: "busiest_inbound" } : { type: s.type, carrier: e.target.value })}>
            <option value="busiest_inbound">The busiest inbound route</option>
            {g.data?.nodes.filter((n) => n.type === "carrier").map((n) => <option key={n.id} value={n.label}>Carrier {n.label}</option>)}
          </select>
        </Labeled>
      )}
    </div>
  );
}

function Change({ row, v }: { row: ImpactRow; v: number | null }) {
  const f = changeFormat(row);
  const x = verdict(row, v);
  if (v === null) return <>–</>;
  if (x === "same") return <span className="text-ink-3">no change</span>;
  return <span>{signed(v, f)}{x && <span className={x === "better" ? "ml-1 text-xs text-good-ink" : "ml-1 text-xs text-crit-ink"}>{x}</span>}</span>;
}

function Result({ r, origin, maySubmit }: { r: ScenarioResult; origin: unknown; maySubmit: boolean }) {
  const [note, setNote] = useState("");
  const act = useAction();
  const [request, setRequest] = useState<{ scenario: number; id: number } | null>(null);
  const cost = r.impact.find((x) => x.key === "cost_incl_lost_sales" && x.section === "procurement");
  const back = cost?.scenario_change != null && cost.reoptimised_change != null ? cost.scenario_change - cost.reoptimised_change : null;
  const f = impactFormat({ key: "cost" });
  const groups = [...new Set(r.impact.map((x) => x.group))];
  const submit = async () => {
    const x = await act.run(() => send<{ request_id: number }>("POST", `/scenarios/${r.scenario_id}/submit`, { note: note.trim() || null }));
    if (x) { setRequest({ scenario: r.scenario_id, id: x.request_id }); setNote(""); void refresh("/approvals"); }
  };
  const solved = [r.procurement?.reoptimised, r.routing?.reoptimised].filter(Boolean);
  return (
    <div className="space-y-4">
      <Panel title={r.name} sub={r.shocks.map(shockText).join("; ")} origin={origin}>
        {cost && (
          <div className="grid gap-6 sm:grid-cols-3">
            <Big label="Extra cost if the plan stays the same" v={signed(cost.scenario_change, f)} />
            <Big label="Extra cost with a new plan" v={signed(cost.reoptimised_change, f)} />
            <Big label="Won back by replanning" v={f(back)} />
          </div>
        )}
        <p className="mt-3 text-[13px] text-ink-2">Procurement cost including lost sales, for {r.windows ? `${r.windows.procurement_and_routing[0]} to ${r.windows.procurement_and_routing[1]}` : "the planning window"}. {r.runtime_s !== null && `Solved in ${dec(r.runtime_s)} s.`}</p>
        <div className="mt-2 flex flex-wrap gap-2">{solved.map((s, i) => <Tag key={i} tone={s!.verified ? "good" : "bad"}>{i ? "Routing" : "Procurement"}: {words(s!.status.toLowerCase())}{s!.verified ? ", verified" : ", not verified"}</Tag>)}</div>
      </Panel>
      <Panel title="Effect on each measure" sub="Change is against today's plan with no disruption." origin="derived" flush>
        {groups.map((g) => (
          <div key={g} className="border-t border-line pt-2 first:border-0">
            <h3 className="px-4 text-[13px] font-semibold">{groupLabel(g)}</h3>
            <Table rows={r.impact.filter((x) => x.group === g)} rowKey={(x) => x.section + x.key} caption={groupLabel(g)} columns={[
              { key: "k", label: "Measure", cell: (x) => x.kpi, className: "w-[30%]" },
              { key: "b", label: "Today", num: true, cell: (x) => impactFormat(x)(x.baseline), className: "w-[12%]" },
              { key: "s", label: "Same plan", num: true, cell: (x) => impactFormat(x)(x.scenario), className: "w-[12%]" },
              { key: "sc", label: "Change", num: true, cell: (x) => <Change row={x} v={x.scenario_change} />, className: "w-[17%]" },
              { key: "o", label: "New plan", num: true, cell: (x) => impactFormat(x)(x.reoptimised), className: "w-[12%]" },
              { key: "oc", label: "Change", num: true, cell: (x) => <Change row={x} v={x.reoptimised_change} />, className: "w-[17%]" },
            ]} />
          </div>
        ))}
      </Panel>
      <Panel title="Send the new plan for approval" sub="Someone else has to approve it; nobody can approve their own request.">
        {request?.scenario === r.scenario_id ? <Note tone="good">Sent as request {request.id}. <Link className="link" href={`/approvals?request=${request.id}`}>Open the request</Link></Note> : maySubmit ? (
          <div className="space-y-3">
            {act.error && <ErrorNote error={act.error} />}
            <Labeled label="Note for the approver"><textarea className="field" rows={2} maxLength={2000} value={note} onChange={(e) => setNote(e.target.value)} /></Labeled>
            <button type="button" className="btn btn-primary" disabled={act.busy} onClick={() => void submit()}>Send for approval</button>
          </div>
        ) : <Note>Your role can read this plan but not send it for approval.</Note>}
      </Panel>
    </div>
  );
}
const Big = ({ label, v }: { label: string; v: string }) => <div><div className="text-[13px] text-ink-2">{label}</div><div className="text-[26px] leading-tight font-semibold">{v}</div></div>;
