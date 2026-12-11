"use client";

import { useState } from "react";
import { plain } from "@/components/data";
import { ForecastWarning } from "@/components/monitoring";
import { ServerTable, Table, type Column } from "@/components/table";
import { Drawer, Empty, ErrorNote, Facts, Labeled, Load, Note, PageHeader, Status, Tabs, Tag, useToast } from "@/components/ui";
import { send } from "@/lib/api";
import { day, dec, int, pct, share, signed, stamp, usd, words } from "@/lib/format";
import { refresh, useAction, useApi, useFilterOptions, useMe } from "@/lib/hooks";
import { can } from "@/lib/roles";
import type { OptRun, OptRunDetail, Recommendation } from "@/lib/types";

export default function Optimization() {
  const [view, setView] = useState<"proposals" | "runs">("proposals");
  return (
    <>
      <PageHeader title="Optimization">Cheapest feasible orders, transfers and routes, worked out by a solver. Nothing happens until someone approves it.</PageHeader>
      <ForecastWarning />
      <div className="mb-4"><Tabs label="Optimization views" value={view} onChange={setView} items={[{ id: "proposals", label: "Proposals" }, { id: "runs", label: "Solver runs" }]} /></div>
      {view === "proposals" ? <Proposals /> : <Runs />}
    </>
  );
}

function Proposals() {
  const { user } = useMe();
  const opt = useFilterOptions();
  const toast = useToast();
  const act = useAction();
  const [status, setStatus] = useState("proposed");
  const [type, setType] = useState("");
  const [picked, setPicked] = useState<Map<number, Recommendation>>(new Map());
  const [note, setNote] = useState("");
  const wh = (id: number | null) => (id === null ? "–" : (opt?.warehouses.find((w) => w.warehouse_id === id)?.code ?? `Warehouse ${id}`));
  const may = (r: Recommendation) => r.status === "proposed" && can(user?.role, `decide_${r.rec_type}`);
  const toggle = (r: Recommendation) => setPicked((m) => { const n = new Map(m); if (!n.delete(r.rec_id)) n.set(r.rec_id, r); return n; });
  const decide = async (decision: "approved" | "rejected") => {
    const ids = [...picked.keys()];
    const ok = await act.run(() => send<{ decided: number }>("POST", "/optimization/recommendations/decision", { rec_ids: ids, decision, note: note.trim() || null }));
    if (ok) {
      toast(`${ok.decided} proposal${ok.decided === 1 ? "" : "s"} ${decision}`);
      setPicked(new Map());
      setNote("");
      void refresh("/optimization", "/kpis");
    }
  };
  const rows = [...picked.values()];
  const columns: Column<Recommendation>[] = [
    {
      key: "x", label: "Select", cell: (r) => (
        <input type="checkbox" className="size-4 accent-[var(--accent)]" aria-label={`Select proposal ${r.rec_id}`} disabled={!may(r)} checked={picked.has(r.rec_id)} onChange={() => toggle(r)}
          title={may(r) ? undefined : r.status !== "proposed" ? "Already decided" : "Your role cannot decide this type"} />
      ),
    },
    { key: "i", label: "No.", sort: "rec_id", cell: (r) => <span className="font-mono text-xs">{r.rec_id}</span> },
    { key: "t", label: "Type", cell: (r) => words(r.rec_type) },
    { key: "p", label: "Product", cell: (r) => r.product_name ?? "–" },
    { key: "f", label: "From", cell: (r) => r.supplier_code ?? wh(r.from_warehouse_id) },
    { key: "to", label: "To", cell: (r) => wh(r.to_warehouse_id) },
    { key: "u", label: "Units", sort: "units", num: true, cell: (r) => int(r.units) },
    { key: "c", label: "Cost", sort: "est_cost", num: true, cell: (r) => usd(r.est_cost) },
    { key: "d", label: "Details", cell: (r) => <span className="text-xs text-ink-2">{r.detail ? plain(r.detail) : "–"}</span> },
    { key: "s", label: "Status", cell: (r) => <>{<Status value={r.status} />}{r.decision_note && <span className="block text-xs text-ink-3">{r.decision_note}</span>}</> },
  ];
  return (
    <>
      {rows.length > 0 && (
        <div className="sticky top-0 z-20 mb-4 flex flex-wrap items-end gap-3 rounded-lg border border-accent bg-surface px-4 py-3 shadow-md">
          <div className="flex-1 font-medium">{rows.length} selected, {int(rows.reduce((s, r) => s + r.units, 0))} units, {usd(rows.reduce((s, r) => s + r.est_cost, 0))}</div>
          <Labeled label="Note (kept in the audit log)"><input className="field w-72" value={note} maxLength={2000} onChange={(e) => setNote(e.target.value)} /></Labeled>
          <button type="button" className="btn btn-primary" disabled={act.busy} onClick={() => void decide("approved")}>Approve {rows.length}</button>
          <button type="button" className="btn btn-danger" disabled={act.busy} onClick={() => void decide("rejected")}>Reject {rows.length}</button>
          <button type="button" className="btn btn-quiet" onClick={() => setPicked(new Map())}>Clear</button>
          {act.error && <div className="basis-full"><ErrorNote error={act.error} /></div>}
        </div>
      )}
      <ServerTable<Recommendation>
        title="Proposals"
        sub="Approving records the decision in the audit log. NEXUS does not send orders to anyone."
        path="/optimization/recommendations"
        params={{ status: status || undefined, rec_type: type || undefined }}
        columns={columns}
        rowKey={(r) => r.rec_id}
        empty="There are no proposals with this status."
        actions={
          <>
            <select className="field" aria-label="Status" value={status} onChange={(e) => setStatus(e.target.value)}>
              {["proposed", "approved", "rejected", "superseded"].map((x) => <option key={x} value={x}>{words(x)}</option>)}<option value="">All statuses</option>
            </select>
            <select className="field" aria-label="Type" value={type} onChange={(e) => setType(e.target.value)}>
              <option value="">All types</option>{["purchase_order", "transfer", "route"].map((x) => <option key={x} value={x}>{words(x)}</option>)}
            </select>
          </>
        }
      />
    </>
  );
}

function Runs() {
  const [model, setModel] = useState("");
  const [open, setOpen] = useState<OptRun | null>(null);
  return (
    <>
      <ServerTable<OptRun>
        title="Solver runs"
        sub="Open a run to compare it with the baseline, or to see why no plan exists."
        path="/optimization/runs"
        params={{ model: model || undefined }}
        rowKey={(r) => r.run_id}
        onRow={setOpen}
        search="Scenario name"
        actions={<select className="field" aria-label="Model" value={model} onChange={(e) => setModel(e.target.value)}><option value="">All models</option>{["procurement", "transfers", "routing"].map((x) => <option key={x} value={x}>{words(x)}</option>)}</select>}
        columns={[
          { key: "i", label: "Run", sort: "run_id", cell: (r) => <span className="font-mono text-xs">{r.run_id}</span> },
          { key: "m", label: "Model", cell: (r) => words(r.model) },
          { key: "n", label: "Scenario", cell: (r) => <span className="font-medium">{r.scenario}</span> },
          { key: "s", label: "Result", cell: (r) => <Status value={r.status} /> },
          { key: "b", label: "Baseline cost", num: true, cell: (r) => usd(r.baseline_cost) },
          { key: "o", label: "Optimised cost", num: true, cell: (r) => usd(r.optimized_cost) },
          { key: "v", label: "Checked", cell: (r) => (r.verified ? <Tag tone="good">Verified</Tag> : r.verified === false ? <Tag tone="bad">Failed</Tag> : "–") },
          { key: "t", label: "Solve time", sort: "solve_seconds", num: true, cell: (r) => `${dec(r.solve_seconds, 2)} s` },
          { key: "c", label: "Run on", sort: "created_at", cell: (r) => stamp(r.created_at), className: "whitespace-nowrap" },
        ]}
      />
      <Drawer open={!!open} onClose={() => setOpen(null)} title={open ? `${words(open.model)}: ${open.scenario}` : ""}>{open && <RunDetail id={open.run_id} />}</Drawer>
    </>
  );
}

function fmtFor(k: string): (v: number) => string {
  if (/cost|value|penalty|saving/.test(k)) return usd;
  if (/rate|share|coverage|service_level/.test(k)) return share;
  return (v) => (Number.isInteger(v) ? int(v) : dec(v, 2));
}

function RunDetail({ id }: { id: number }) {
  const q = useApi<OptRunDetail>(`/optimization/runs/${id}`);
  return (
    <Load q={q} h={400}>
      {(d) => {
        const b = d.baseline ?? {};
        const o = d.optimized ?? {};
        const keys = [...new Set([...Object.keys(b), ...Object.keys(o)])].filter((k) => typeof (o[k] ?? b[k]) === "number");
        const bt = b.total_cost, ot = o.total_cost;
        const same = typeof bt === "number" && typeof ot === "number" && b.units === o.units && b.fill_rate === o.fill_rate;
        return (
          <>
            <div className="flex flex-wrap items-center gap-2"><Status value={d.status} />{d.verified && <Tag tone="good">Constraints verified</Tag>}<Tag>{d.solver}</Tag></div>
            {d.diagnosis && (
              <div className="space-y-3">
                <Note tone="warn">No plan meets every rule. {d.diagnosis.explanation}</Note>
                {d.diagnosis.constraints_needing_slack && (
                  <div>
                    <h3 className="mb-1 font-semibold">Smallest change that would make it work</h3>
                    <Table rows={d.diagnosis.constraints_needing_slack} rowKey={(r) => r.name} caption="Constraints needing slack" columns={[
                      { key: "n", label: "Rule", cell: (r) => r.name }, { key: "g", label: "Group", cell: (r) => words(r.group) },
                      { key: "s", label: "Short by", num: true, cell: (r) => int(r.below_lower_by || r.above_upper_by) },
                    ]} />
                  </div>
                )}
              </div>
            )}
            {same && bt !== 0 && <p>The optimised plan costs <strong>{pct((100 * (bt - ot)) / bt, 2)}</strong> less than the baseline for the same units.</p>}
            {!same && typeof bt === "number" && typeof ot === "number" && <Note>The two plans do not deliver the same amount, so compare the fill rate as well as the cost.</Note>}
            {keys.length ? (
              <Table rows={keys} rowKey={(k) => k} caption="Baseline and optimised" columns={[
                { key: "k", label: "Measure", cell: (k) => words(k) },
                { key: "b", label: "Baseline", num: true, cell: (k) => (typeof b[k] === "number" ? fmtFor(k)(b[k] as number) : "–") },
                { key: "o", label: "Optimised", num: true, cell: (k) => (typeof o[k] === "number" ? fmtFor(k)(o[k] as number) : "–") },
                { key: "d", label: "Change", num: true, cell: (k) => (typeof b[k] === "number" && typeof o[k] === "number" ? signed((o[k] as number) - (b[k] as number), fmtFor(k)) : "–") },
              ]} />
            ) : <Empty>This run stored no figures.</Empty>}
            {d.violations.length > 0 && <ErrorNote error={`${d.violations.length} rule(s) broken: ${plain(d.violations)}`} />}
            <Facts items={[["Plan covers", `${day(d.window_start)} to ${day(d.window_end)}`], ["Purpose", words(d.purpose)], ["Solve time", `${dec(d.solve_seconds, 2)} s`], ["Optimality gap", d.mip_gap === null ? "–" : pct(100 * d.mip_gap, 3)]]} />
          </>
        );
      }}
    </Load>
  );
}
