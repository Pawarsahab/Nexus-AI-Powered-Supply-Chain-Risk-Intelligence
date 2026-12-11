"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useState } from "react";
import { EntityLink, Evidence } from "@/components/data";
import { ServerTable } from "@/components/table";
import { Drawer, ErrorNote, Facts, Labeled, Load, Note, PageHeader, Status, Tabs, useToast } from "@/components/ui";
import { send } from "@/lib/api";
import { stamp, words } from "@/lib/format";
import { refresh, useAction, useApi, useFilterOptions, useMe } from "@/lib/hooks";
import { ROLE_LABEL } from "@/lib/roles";
import type { Approval, Role } from "@/lib/types";

const who = (r: string | null) => (r ? (ROLE_LABEL[r as Role] ?? words(r)) : "NEXUS");

export default function Approvals() {
  const sp = useSearchParams();
  const [status, setStatus] = useState<"pending" | "approved" | "rejected" | "withdrawn" | "all">("pending");
  const [open, setOpen] = useState<number | null>(Number(sp.get("request")) || null);
  const q = useApi<Approval & { you_may_decide: boolean }>(open ? `/approvals/${open}` : null);
  const current = q.data?.request_id === open ? q.data : undefined;
  return (
    <>
      <PageHeader title="Approvals" actions={<Link className="btn" href="/optimization">Purchase and transfer proposals</Link>}>Requests from people and from the AI analyst that need a decision. You cannot decide a request you made.</PageHeader>
      <ServerTable<Approval>
        title="Requests"
        path="/approvals"
        params={{ status }}
        rowKey={(r) => r.request_id}
        onRow={(r) => setOpen(r.request_id)}
        selected={open}
        empty={status === "pending" ? "Nothing is waiting for a decision." : "No requests with this status."}
        actions={<Tabs label="Status" value={status} onChange={setStatus} items={(["pending", "approved", "rejected", "withdrawn", "all"] as const).map((x) => ({ id: x, label: words(x) }))} />}
        columns={[
          { key: "i", label: "No.", sort: "request_id", cell: (r) => <span className="font-mono text-xs">{r.request_id}</span> },
          { key: "s", label: "Request", cell: (r) => <span className="font-medium">{r.summary}</span> },
          { key: "t", label: "Type", sort: "action_type", cell: (r) => words(r.action_type) },
          { key: "b", label: "Asked by", cell: (r) => `${who(r.requested_by_role)}${r.trace_id ? ", through the analyst" : ""}` },
          { key: "st", label: "Status", cell: (r) => <Status value={r.status} /> },
          { key: "c", label: "Asked", sort: "created_at", cell: (r) => stamp(r.created_at), className: "whitespace-nowrap" },
        ]}
      />
      <Drawer open={open !== null} onClose={() => setOpen(null)} title={current?.summary ?? "Request"}>
        <Load q={{ ...q, data: current }} h={300}>{(d) => <Decide key={d.request_id} r={d} />}</Load>
      </Drawer>
    </>
  );
}

function Decide({ r }: { r: Approval & { you_may_decide: boolean } }) {
  const { user } = useMe();
  const opt = useFilterOptions();
  const act = useAction();
  const toast = useToast();
  const [note, setNote] = useState("");
  const mine = r.requested_by !== null && r.requested_by === user?.user_id;
  const go = async (decision: "approved" | "rejected" | "withdrawn") => {
    const x = await act.run(() => send("POST", `/approvals/${r.request_id}/decision`, { decision, note: note.trim() || null }));
    if (x) { toast(`Request ${decision}`); void refresh("/approvals"); }
  };
  return (
    <>
      <div className="flex flex-wrap items-center gap-2"><Status value={r.status} /><span className="text-[13px] text-ink-2">{words(r.action_type)}</span></div>
      <Facts items={[["Asked by", who(r.requested_by_role)], ["Asked", stamp(r.created_at)], ...(r.decided_at ? [["Decided", stamp(r.decided_at)], ["Note", r.decision_note ?? "None"]] as [string, string][] : [])]} />
      <p className="text-[13px]"><EntityLink type={r.entity_type} id={r.entity_id} opt={opt} /></p>
      {r.evidence && Object.keys(r.evidence).length > 0 && <div><h3 className="mb-2 font-semibold">Evidence</h3><Evidence data={r.evidence} /></div>}
      {r.status === "pending" && (
        <div className="space-y-3 border-t border-line pt-4">
          {act.error && <ErrorNote error={act.error} />}
          {(r.you_may_decide || mine) && <Labeled label="Note (kept in the audit log)"><textarea className="field" rows={2} maxLength={2000} value={note} onChange={(e) => setNote(e.target.value)} /></Labeled>}
          <div className="flex flex-wrap gap-2">
            {r.you_may_decide && <><button type="button" className="btn btn-primary" disabled={act.busy} onClick={() => void go("approved")}>Approve</button><button type="button" className="btn btn-danger" disabled={act.busy} onClick={() => void go("rejected")}>Reject</button></>}
            {(mine || user?.role === "admin") && <button type="button" className="btn" disabled={act.busy} onClick={() => void go("withdrawn")}>Withdraw</button>}
          </div>
          {!r.you_may_decide && <Note>{mine ? "You made this request, so someone else has to decide it." : "Your role cannot decide this type of request."}</Note>}
          <Note>Approving records the decision. NEXUS does not place orders or contact suppliers.</Note>
        </div>
      )}
    </>
  );
}
