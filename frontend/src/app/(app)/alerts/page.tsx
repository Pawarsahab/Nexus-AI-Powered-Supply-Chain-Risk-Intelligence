"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useState } from "react";
import { EntityLink, Evidence } from "@/components/data";
import { ServerTable } from "@/components/table";
import { Drawer, ErrorNote, Facts, Labeled, Load, Note, PageHeader, Risk, Status, useToast } from "@/components/ui";
import { send } from "@/lib/api";
import { day, dec, int, stamp, words } from "@/lib/format";
import { refresh, useAction, useApi, useFilterOptions } from "@/lib/hooks";
import type { Alert, AlertDetail, Severity } from "@/lib/types";

const TYPES = ["shipment_delay", "supplier_deterioration", "demand_spike", "stockout_risk", "warehouse_capacity", "route_disruption", "supplier_concentration"];
const LEVELS: Severity[] = ["critical", "high", "medium", "low"];

export default function Alerts() {
  const sp = useSearchParams();
  const [status, setStatus] = useState("unresolved");
  const [type, setType] = useState("");
  const [severity, setSeverity] = useState<"" | Severity>("");
  const [open, setOpen] = useState<number | null>(Number(sp.get("alert")) || null);
  const sum = useApi<{ alert_type: string; severity: Severity; n: number }[]>("/alerts/summary");
  const count = (s: Severity) => sum.data?.filter((x) => x.severity === s).reduce((a, x) => a + x.n, 0) ?? 0;
  return (
    <>
      <PageHeader title="Alerts" actions={<Link className="btn" href="/settings?tab=thresholds">Thresholds</Link>}>Problems the rules found in the data, most urgent first. Each one shows its evidence and a suggested action.</PageHeader>
      <Load q={sum} h={70}>
        {() => (
          <div role="group" aria-label="Filter by severity" className="mb-4 grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-line bg-line md:grid-cols-4">
            {LEVELS.map((s) => (
              <button key={s} type="button" aria-pressed={severity === s} onClick={() => setSeverity(severity === s ? "" : s)} className={severity === s ? "bg-accent-wash px-4 py-3 text-left" : "bg-surface px-4 py-3 text-left hover:bg-sunken"}>
                <Risk level={s} /><span className="mt-1 block text-[26px] leading-tight font-semibold">{int(count(s))}</span>
              </button>
            ))}
          </div>
        )}
      </Load>
      <ServerTable<Alert>
        title="Alerts"
        path="/alerts"
        params={{ status, alert_type: type || undefined, severity: severity || undefined }}
        rowKey={(r) => r.alert_id}
        onRow={(r) => setOpen(r.alert_id)}
        selected={open}
        search="Title, supplier, warehouse or product number"
        empty="No alerts match."
        actions={
          <>
            <select className="field" aria-label="Status" value={status} onChange={(e) => setStatus(e.target.value)}>{["unresolved", "open", "acknowledged", "resolved", "all"].map((x) => <option key={x} value={x}>{words(x)}</option>)}</select>
            <select className="field" aria-label="Type" value={type} onChange={(e) => setType(e.target.value)}><option value="">All types</option>{TYPES.map((x) => <option key={x} value={x}>{words(x)}</option>)}</select>
          </>
        }
        columns={[
          { key: "s", label: "Severity", cell: (r) => <Risk level={r.severity} /> },
          { key: "t", label: "Alert", cell: (r) => <><span className="font-medium">{r.title}</span><span className="block text-xs text-ink-2">{r.recommended_action}</span></>, className: "min-w-72" },
          { key: "k", label: "Type", cell: (r) => words(r.alert_type), className: "whitespace-nowrap" },
          { key: "st", label: "Status", cell: (r) => <Status value={r.status} /> },
          { key: "p", label: "Priority", sort: "priority", num: true, cell: (r) => dec(r.priority) },
          { key: "n", label: "Seen", num: true, cell: (r) => `${r.occurrences}×` },
          { key: "d", label: "Data date", cell: (r) => day(r.as_of_date), className: "whitespace-nowrap" },
        ]}
      />
      <Detail id={open} close={() => setOpen(null)} />
    </>
  );
}

function Detail({ id, close }: { id: number | null; close: () => void }) {
  const q = useApi<AlertDetail>(id ? `/alerts/${id}` : null);
  const current = q.data?.alert_id === id ? q.data : undefined;
  return (
    <Drawer open={id !== null} onClose={close} title={current?.title ?? "Alert"}>
      <Load q={{ ...q, data: current }} h={400}>{(d) => <Body key={d.alert_id} a={d} />}</Load>
    </Drawer>
  );
}

function Body({ a }: { a: AlertDetail }) {
  const opt = useFilterOptions();
  const act = useAction();
  const toast = useToast();
  const [note, setNote] = useState("");
  const [request, setRequest] = useState<number | null>(null);
  const go = async (what: "acknowledge" | "resolve" | "escalate", done: string) => {
    const r = await act.run(() => send<{ request_id?: number }>("POST", `/alerts/${a.alert_id}/${what}`, { note: note.trim() || (what === "resolve" ? "" : null) }));
    if (r) {
      toast(done);
      setNote("");
      if (r.request_id) setRequest(r.request_id);
      void refresh("/alerts", "/approvals");
    }
  };
  return (
    <>
      <div className="flex flex-wrap items-center gap-2"><Risk level={a.severity} /><Status value={a.status} /><span className="text-[13px] text-ink-2">{words(a.alert_type)}</span></div>
      <div className="rounded-md bg-accent-wash px-4 py-3"><h3 className="text-[13px] font-semibold">What to do</h3><p>{a.recommended_action}</p><p className="mt-1 text-[13px]"><EntityLink type={a.entity_type} id={a.entity_id} opt={opt} /></p></div>
      {a.resolution_note && <Note tone="good">Resolved: {a.resolution_note}</Note>}
      <div><h3 className="mb-2 font-semibold">Evidence</h3><Evidence data={a.evidence} skip={["thresholds"]} /></div>
      {a.evidence.thresholds && <div><h3 className="mb-2 font-semibold">Thresholds used</h3><Facts items={Object.entries(a.evidence.thresholds).map(([k, v]) => [words(k), String(v)])} /></div>}
      {a.status !== "resolved" && (
        <div className="border-t border-line pt-4">
          <h3 className="mb-2 font-semibold">Act on it</h3>
          {a.you_may_act ? (
            <div className="space-y-3">
              {act.error && <ErrorNote error={act.error} />}
              {request && <Note tone="good">Sent as request {request}. <Link className="link" href={`/approvals?request=${request}`}>Open the request</Link></Note>}
              <Labeled label="Note" hint="Needed to resolve: say what was done."><textarea className="field" rows={2} maxLength={2000} value={note} onChange={(e) => setNote(e.target.value)} /></Labeled>
              <div className="flex flex-wrap gap-2">
                {a.status === "open" && <button type="button" className="btn" disabled={act.busy} onClick={() => void go("acknowledge", "Alert acknowledged")}>Acknowledge</button>}
                <button type="button" className="btn btn-primary" disabled={act.busy || note.trim().length < 3} onClick={() => void go("resolve", "Alert resolved")}>Resolve</button>
                <button type="button" className="btn" disabled={act.busy} onClick={() => void go("escalate", "Sent for a decision")}>Send for a decision</button>
              </div>
            </div>
          ) : <Note>Your role can read this alert but not act on it.</Note>}
        </div>
      )}
      <div>
        <h3 className="mb-2 font-semibold">History</h3>
        <ul className="space-y-1.5 text-[13px]">{a.events.map((e, i) => <li key={i}><span className="font-medium">{words(e.event)}</span> <span className="text-ink-2">{stamp(e.created_at)}, {e.user_email ?? "alert engine"}</span></li>)}</ul>
      </div>
      <Facts items={[["First seen", stamp(a.created_at)], ["Last seen", stamp(a.last_seen_at)], ["Times seen", int(a.occurrences)], ["Data date", day(a.as_of_date)]]} />
    </>
  );
}
