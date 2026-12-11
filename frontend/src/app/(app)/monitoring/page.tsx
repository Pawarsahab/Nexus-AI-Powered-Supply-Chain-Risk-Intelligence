"use client";

import { useState } from "react";
import { Table } from "@/components/table";
import { Empty, Facts, Load, Meter, Note, PageHeader, Panel, Status, Tabs } from "@/components/ui";
import { dec, int, stamp, words } from "@/lib/format";
import { useApi, useMe } from "@/lib/hooks";
import { can } from "@/lib/roles";
import type { AiUsage, EvaluationSummary, RequestStats } from "@/lib/types";

type View = "ai" | "api" | "tests";
type Source = "user" | "evaluation" | "all";
const secs = (ms: number | null | undefined) => (ms == null ? "–" : ms < 1000 ? `${int(ms)} ms` : `${dec(ms / 1000)} s`);
const cost = (v: number | null | undefined) => (v == null ? "–" : `$${v.toFixed(4)}`);

export default function Monitoring() {
  const { user } = useMe();
  const [view, setView] = useState<View>("ai");
  if (user && !can(user.role, "monitoring")) return <><PageHeader title="Monitoring" /><Empty>Monitoring is for analysts, data scientists and admins.</Empty></>;
  return (
    <>
      <PageHeader title="Monitoring">How the AI analyst and the API are behaving, and what the last full round of tests found.</PageHeader>
      <div className="mb-4"><Tabs label="Monitoring views" value={view} onChange={setView} items={[{ id: "ai", label: "AI analyst" }, { id: "api", label: "API" }, { id: "tests", label: "Test results" }]} /></div>
      {view === "ai" && <Ai />}
      {view === "api" && <Api />}
      {view === "tests" && <Tests />}
    </>
  );
}

function Ai() {
  const [source, setSource] = useState<Source>("user");
  const q = useApi<AiUsage>("/monitoring/ai", { source });
  return (
    <div className="space-y-4">
      <Tabs label="Whose questions" value={source} onChange={setSource} items={[{ id: "user", label: "People" }, { id: "evaluation", label: "Evaluation runs" }, { id: "all", label: "All" }]} />
      <Load q={q} h={420}>
        {(d) => {
          const o = d.overall;
          return (
            <>
              <Panel title="Questions to the analyst" origin={q.meta?.data_origin}>
                {o.questions === 0 ? <Empty>No questions yet.</Empty> : (
                  <Facts cols={4} items={[
                    ["Questions", int(o.questions)], ["Text by the language model", int(o.written_by_llm)], ["Answered with tables only", int(o.from_tables)], ["No answer", int(o.failed + o.refused)],
                    ["Drafts that failed the number check", int(o.llm_draft_rejected)], ["Language model unavailable", int(o.with_llm_error)], ["Stopped at the token budget", int(o.over_budget)], ["Data lookups", int(o.tool_calls)],
                    ["Typical time", secs(o.p50_ms)], ["Slowest 5% take over", secs(o.p95_ms)], ["Tokens", o.prompt_tokens === null ? "–" : int(o.prompt_tokens + (o.completion_tokens ?? 0))], ["Cost at list price", cost(o.est_cost_usd)],
                  ]} />
                )}
              </Panel>
              <Panel title="Groq free tier, last 24 hours" sub={`${int(d.limits.free_tokens_per_day)} tokens a day for each model, counting everything sent from this database. One question may use ${int(d.limits.max_tokens_per_question)} at most.`}>
                {d.last_24_hours.length === 0 ? <Empty>No tokens used.</Empty> : (
                  <ul className="space-y-2 text-[13px]">{d.last_24_hours.map((m) => (
                    <li key={m.model} className="grid gap-x-4 sm:grid-cols-[220px_minmax(0,1fr)_120px]"><span className="font-medium">{m.model}</span><Meter value={m.tokens} max={d.limits.free_tokens_per_day} label={`${Math.round((100 * m.tokens) / d.limits.free_tokens_per_day)}%`} /><span className="text-ink-2 sm:text-right">{int(m.tokens)} tokens</span></li>
                  ))}</ul>
                )}
              </Panel>
              <div className="grid items-start gap-4 xl:grid-cols-2">
                <Panel title="Data lookups" sub="Each tool the analyst can call." flush>
                  {d.by_tool.length === 0 ? <div className="px-4 pb-4"><Empty>No lookups yet.</Empty></div> : <Table rows={d.by_tool} rowKey={(r) => r.tool} caption="Data lookups by tool" columns={[
                    { key: "t", label: "Tool", cell: (r) => <span className="font-medium">{words(r.tool)}</span> }, { key: "c", label: "Calls", num: true, cell: (r) => int(r.calls) },
                    { key: "f", label: "Failed", num: true, cell: (r) => int(r.failed_calls) }, { key: "r", label: "Retries", num: true, cell: (r) => int(r.retries) }, { key: "p", label: "Slowest 5%", num: true, cell: (r) => secs(r.p95_ms) },
                  ]} />}
                </Panel>
                <Panel title="Document questions" flush>
                  {d.documents.length === 0 ? <div className="px-4 pb-4"><Empty>No document questions yet.</Empty></div> : <Table rows={d.documents} rowKey={(r) => r.status} caption="Document questions by result" columns={[
                    { key: "s", label: "Result", cell: (r) => <Status value={r.status} /> }, { key: "n", label: "Questions", num: true, cell: (r) => int(r.questions) },
                    { key: "t", label: "Tokens", num: true, cell: (r) => int(r.tokens) }, { key: "p", label: "Slowest 5%", num: true, cell: (r) => secs(r.p95_ms) },
                  ]} />}
                </Panel>
              </div>
              {d.tool_errors.length > 0 && <Panel title="Failed lookups" flush><Table rows={d.tool_errors} rowKey={(r) => r.tool + r.error} caption="Failed lookups" columns={[
                { key: "t", label: "Tool", cell: (r) => words(r.tool) }, { key: "e", label: "Reason", cell: (r) => r.error }, { key: "n", label: "Times", num: true, cell: (r) => int(r.times) }, { key: "l", label: "Last seen", cell: (r) => stamp(r.last_seen), className: "whitespace-nowrap" },
              ]} /></Panel>}
              {q.meta?.notes?.map((n) => <Note key={n}>{n}</Note>)}
            </>
          );
        }}
      </Load>
    </div>
  );
}

function Api() {
  const q = useApi<RequestStats>("/monitoring/requests");
  return (
    <Load q={q} h={360}>
      {(d) => (
        <Panel title="Response times by endpoint" sub={`${int(d.requests)} requests since the API started (${stamp(d.since)}), ${int(d.server_errors)} of them server errors. Slowest first; times cover the last 500 requests of each.`} flush
          actions={<button type="button" className="btn" onClick={() => void q.reload()}>Refresh</button>}>
          <Table rows={d.endpoints} rowKey={(r) => r.endpoint} caption="Response times by endpoint" columns={[
            { key: "e", label: "Endpoint", cell: (r) => <span className="font-mono text-xs break-all">{r.endpoint}</span> }, { key: "n", label: "Requests", num: true, cell: (r) => int(r.requests) },
            { key: "m", label: "Typical", num: true, cell: (r) => secs(r.p50_ms) }, { key: "p", label: "Slowest 5%", num: true, cell: (r) => secs(r.p95_ms) },
            { key: "c", label: "Refused", num: true, cell: (r) => int(r.client_errors) }, { key: "s", label: "Server errors", num: true, cell: (r) => int(r.server_errors) },
          ]} />
        </Panel>
      )}
    </Load>
  );
}

function Tests() {
  const q = useApi<EvaluationSummary | null>("/monitoring/evaluation");
  return (
    <Load q={q} h={360}>
      {(d) => (d === null ? <Empty>No results are stored yet. Run scripts/evaluation_report.py.</Empty> : (
        <Panel title="Last full round of tests" sub={`Put together on ${stamp(d.generated_at)} from stored results. The full report is reports/phase15/evaluation_report.md.`} flush>
          <Table rows={d.areas} rowKey={(r) => r.area} caption="Test results" columns={[
            { key: "a", label: "Area", cell: (r) => <span className="font-medium">{r.area}</span> }, { key: "r", label: "Result", cell: (r) => <Status value={r.result} /> },
            { key: "h", label: "Finding", cell: (r) => <>{r.headline}{r.detail && <span className="block text-ink-2">{r.detail}</span>}</> },
          ]} />
        </Panel>
      ))}
    </Load>
  );
}
