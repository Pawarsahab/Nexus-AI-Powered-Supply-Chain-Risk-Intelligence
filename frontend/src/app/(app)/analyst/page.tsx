"use client";

import { Check, Download, LoaderCircle } from "lucide-react";
import { useState, type FormEvent } from "react";
import { AnyRows, plain, Prose } from "@/components/data";
import { ServerTable } from "@/components/table";
import { Drawer, Empty, ErrorNote, Facts, Load, Note, OriginTag, PageHeader, Panel, Skeleton, Status, Tabs, Tag } from "@/components/ui";
import { buildUrl, download, send } from "@/lib/api";
import { dec, int, stamp, words } from "@/lib/format";
import { refresh, useAction, useApi, useMe } from "@/lib/hooks";
import { can, ROLE_LABEL } from "@/lib/roles";
import { askAgent, stepText } from "@/lib/stream";
import type { AgentAnswer, AgentProgress, Envelope, Evidence, KnowledgeAnswer, Report, Role, Trace } from "@/lib/types";

type View = "ask" | "documents" | "report" | "history";
const EXAMPLES = [
  "Which suppliers carry the highest risk and why?",
  "Which products may run out of stock soon?",
  "Which shipments are most likely to be late?",
  "What if demand increases by 20%?",
];
const DOC_EXAMPLES = ["When must a critical-risk supplier be escalated and who approves it?", "What is the penalty for late delivery in supplier contracts?"];

export default function Analyst() {
  const { user } = useMe();
  const [view, setView] = useState<View>("ask");
  const items: { id: View; label: string }[] = [{ id: "ask", label: "Ask about the data" }, { id: "documents", label: "Ask the documents" }];
  if (can(user?.role, "report")) items.push({ id: "report", label: "Executive report" });
  items.push({ id: "history", label: "Past questions" });
  return (
    <>
      <PageHeader title="AI analyst">Answers in plain language, with the tables behind every number. The figures come from the database, models and solvers; the language model only writes the text.</PageHeader>
      <div className="mb-4"><Tabs label="Analyst views" value={view} onChange={setView} items={items} /></div>
      {view === "ask" && <Ask />}
      {view === "documents" && <Documents />}
      {view === "report" && <ExecutiveReport />}
      {view === "history" && <History />}
    </>
  );
}

function Question({ busy, onAsk, examples, label, children }: { busy: boolean; onAsk: (q: string) => void; examples: string[]; label: string; children?: React.ReactNode }) {
  const [q, setQ] = useState("");
  const submit = (e: FormEvent) => { e.preventDefault(); if (q.trim().length >= 4) onAsk(q.trim()); };
  return (
    <Panel>
      <form onSubmit={submit} className="space-y-3">
        <textarea
          className="field w-full text-[15px]" rows={2} maxLength={1000} minLength={4} required aria-label={label} placeholder={label} value={q} onChange={(e) => setQ(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); if (!busy) e.currentTarget.form?.requestSubmit(); } }}
        />
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2"><button className="btn btn-primary" disabled={busy}>{busy ? "Working on it" : "Ask"}</button>{children}</div>
        <div className="flex flex-wrap gap-2">
          {examples.map((x) => <button key={x} type="button" className="btn btn-quiet border-line text-left whitespace-normal h-auto py-1" disabled={busy} onClick={() => { setQ(x); onAsk(x); }}>{x}</button>)}
        </div>
      </form>
    </Panel>
  );
}

function AnswerNote({ status, model, rejected }: { status: string; model: string | null; rejected?: boolean }) {
  if (status === "answered") return null;
  if (rejected) return <Note>The language model&rsquo;s draft did not cite its sources properly, so it was dropped. These are the most relevant passages, quoted.</Note>;
  const text: Record<string, string> = {
    answered_template: model ? "The language model's draft failed the number check, so this answer is the tables themselves." : "Written without the language model, straight from the tables.",
    extractive: "The language model was not available, so these are the most relevant passages, quoted.",
    partial: "Some of the data could not be read. The answer covers what was found.",
    refused: "The analyst did not answer this question.",
    no_evidence: "The documents you may read do not answer this question.",
    failed: "No data could be read for this question.",
  };
  return <Note tone={status === "failed" ? "warn" : "plain"}>{text[status] ?? words(status)}</Note>;
}

function EvidenceList({ items }: { items: Evidence[] }) {
  return (
    <div className="space-y-2">
      {items.map((e) => (
        <details key={e.tag} className="rounded-lg border border-line bg-surface">
          <summary className="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-2.5 text-[13px]">
            <span className="font-mono text-xs">[{e.tag}]</span>
            <span className="font-medium">{words(e.tool)}</span>
            <span className="text-ink-2">{int(e.rows_total)} rows{Object.keys(e.args ?? {}).length > 0 && `, ${plain(e.args)}`}{e.as_of && `, as of ${e.as_of}`}</span>
            <span className="ml-auto"><OriginTag origin={e.data_origin} /></span>
          </summary>
          <div className="border-t border-line py-2">
            {e.rows?.length ? <AnyRows rows={e.rows} caption={`Evidence ${e.tag}`} /> : <p className="px-4 text-[13px] text-ink-2">No rows.</p>}
            {e.notes?.length > 0 && <ul className="px-4 pt-2 text-xs text-ink-2">{e.notes.map((n, i) => <li key={i}>{n}</li>)}</ul>}
          </div>
        </details>
      ))}
    </div>
  );
}

function Progress({ steps }: { steps: AgentProgress[] }) {
  const last = steps.at(-1);
  const lines = steps.map(stepText).filter((x): x is string => x !== null);
  const next = !last ? "Reading the question" : last.lookups_done < last.lookups_planned ? `Looking up data, ${last.lookups_done + 1} of ${last.lookups_planned}` : "Writing and checking the answer";
  return (
    <Panel>
      <div role="status" aria-label="Progress" className="space-y-1.5 text-[13px]">
        {lines.map((t, i) => <p key={i} className="flex items-start gap-2 text-ink-2"><Check size={15} aria-hidden className="mt-0.5 shrink-0 text-good-ink" />{t}</p>)}
        <p className="flex items-start gap-2 font-medium"><LoaderCircle size={15} aria-hidden className="mt-0.5 shrink-0 animate-spin motion-reduce:animate-none" />{next}</p>
      </div>
    </Panel>
  );
}

function Ask() {
  const act = useAction();
  const [llm, setLlm] = useState(true);
  const [a, setA] = useState<AgentAnswer | null>(null);
  const [steps, setSteps] = useState<AgentProgress[]>([]);
  const ask = async (question: string) => {
    setA(null);
    setSteps([]);
    const r = await act.run(() => askAgent(question, llm, (p) => setSteps((s) => [...s, p])));
    if (r) { setA(r); void refresh("/agents/traces", "/approvals"); }
  };
  return (
    <div className="space-y-4">
      <Question busy={act.busy} onAsk={(q) => void ask(q)} examples={EXAMPLES} label="Ask about shipments, suppliers, stock, forecasts, the network or a what-if">
        <label className="flex items-center gap-1.5 text-[13px]"><input type="checkbox" checked={llm} onChange={(e) => setLlm(e.target.checked)} /> Use the language model</label>
        <span className="text-xs text-ink-3">Off means rules and templates only. Up to 10 questions a minute.</span>
      </Question>
      {act.error && <ErrorNote error={act.error} />}
      {act.busy && <Progress steps={steps} />}
      {a && (
        <>
          <Panel title={a.question}>
            <div className="space-y-3" aria-live="polite">
              <AnswerNote status={a.status} model={a.model} />
              <Prose>{a.answer}</Prose>
              {a.notes?.map((n, i) => <Note key={i}>{n}</Note>)}
              {!!a.review_requests?.length && <Note tone="good">{a.review_requests.length} request(s) for human review were filed in Approvals.</Note>}
              <p className="text-xs text-ink-3">{words(a.task_type)}, {a.tool_calls} data lookup{a.tool_calls !== 1 && "s"}, {a.llm_calls} model call{a.llm_calls !== 1 && "s"}{a.model && ` (${a.model})`}{a.tokens > 0 && `, ${int(a.tokens)} tokens`}, {dec(a.latency_ms / 1000)} s. Trace {a.trace_id}.</p>
            </div>
          </Panel>
          {a.evidence.length > 0 && <section><h2 className="mb-2 text-[15px] font-semibold">Evidence</h2><EvidenceList items={a.evidence} /></section>}
        </>
      )}
      {!a && !act.busy && !act.error && <Empty>Ask a question, or pick an example.</Empty>}
    </div>
  );
}

function Documents() {
  const act = useAction();
  const [a, setA] = useState<{ q: string; r: KnowledgeAnswer; origin: unknown } | null>(null);
  const ask = async (question: string) => {
    setA(null);
    const r = await act.run(() => send<Envelope<KnowledgeAnswer>>("POST", "/knowledge/ask", { question }));
    if (r) setA({ q: question, r: r.data, origin: r.meta.data_origin });
  };
  return (
    <div className="space-y-4">
      <Question busy={act.busy} onAsk={(q) => void ask(q)} examples={DOC_EXAMPLES} label="Ask about policies, contracts, supplier reports or procedures">
        <span className="text-xs text-ink-3">You only get answers from documents your role may read.</span>
      </Question>
      {act.error && <ErrorNote error={act.error} />}
      {act.busy && <Skeleton h={160} />}
      {a && (
        <Panel title={a.q} origin={a.origin}>
          <div className="space-y-3" aria-live="polite">
            <AnswerNote status={a.r.status} model={a.r.model} rejected={a.r.flags.some((x) => x.startsWith("generated answer rejected"))} />
            <Prose>{a.r.answer}</Prose>
            {a.r.citations.length > 0 && (
              <div><h3 className="mb-1 text-[13px] font-semibold">Sources</h3>
                <ul className="space-y-1 text-[13px]">{a.r.citations.map((c) => <li key={c.tag}><span className="font-mono text-xs">[{c.tag}]</span> {c.title ?? c.doc_id}, section &ldquo;{c.section}&rdquo; <span className="text-ink-3">{c.title && c.doc_id}</span></li>)}</ul>
              </div>
            )}
          </div>
        </Panel>
      )}
      {!a && !act.busy && !act.error && <Empty>Ask a question, or pick an example.</Empty>}
    </div>
  );
}

function ExecutiveReport() {
  const act = useAction();
  const pdf = useAction();
  const [llm, setLlm] = useState(false);
  const [r, setR] = useState<Report | null>(null);
  const build = async () => {
    const x = await act.run(() => send<Envelope<Report>>("POST", "/reports/executive", { use_llm: llm }));
    if (x) setR(x.data);
  };
  const saveMd = () => {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([r!.markdown], { type: "text/markdown" }));
    a.download = "nexus_executive_risk_report.md";
    a.click();
    URL.revokeObjectURL(a.href);
  };
  return (
    <Panel title="Executive risk report" sub="A fixed set of tables on delivery, suppliers, stock, network and plans, with a short summary on top.">
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <button type="button" className="btn btn-primary" disabled={act.busy} onClick={() => void build()}>{act.busy ? "Building the report" : r ? "Build again" : "Build the report"}</button>
        <button type="button" className="btn" disabled={pdf.busy} onClick={() => void pdf.run(() => download("POST", buildUrl("/reports/executive/pdf"), "report.pdf", { use_llm: llm }))}><Download size={13} aria-hidden /> {pdf.busy ? "Making the PDF" : "Download PDF"}</button>
        {r && <button type="button" className="btn" onClick={saveMd}><Download size={13} aria-hidden /> Download Markdown</button>}
        <label className="flex items-center gap-1.5 text-[13px]"><input type="checkbox" checked={llm} onChange={(e) => setLlm(e.target.checked)} /> Let the language model write the summary</label>
      </div>
      {(act.error || pdf.error) && <div className="mb-3"><ErrorNote error={(act.error ?? pdf.error)!} /></div>}
      {act.busy ? <Skeleton h={300} /> : r ? <div className="[&_.prose-nexus]:max-w-none"><Prose>{r.markdown}</Prose></div> : <Empty>Nothing built yet. It takes a few seconds.</Empty>}
    </Panel>
  );
}

function History() {
  const [open, setOpen] = useState<Trace | null>(null);
  return (
    <>
      <ServerTable<Trace>
        title="Past questions" sub="Every question is kept with the data lookups it made. Most roles see their own role's questions." path="/agents/traces" rowKey={(r) => r.trace_id} onRow={setOpen} search="Question"
        columns={[
          { key: "q", label: "Question", cell: (r) => <span className="font-medium">{r.question}</span> },
          { key: "t", label: "Kind", cell: (r) => words(r.task_type) },
          { key: "s", label: "Status", cell: (r) => <Status value={r.status} /> },
          { key: "r", label: "Asked by", cell: (r) => ROLE_LABEL[r.user_role as Role] ?? r.user_role },
          { key: "l", label: "Time taken", sort: "latency_ms", num: true, cell: (r) => `${dec(r.latency_ms / 1000)} s` },
          { key: "c", label: "Asked", sort: "created_at", cell: (r) => stamp(r.created_at), className: "whitespace-nowrap" },
        ]}
      />
      <Drawer open={!!open} onClose={() => setOpen(null)} title={open?.question ?? ""}>{open && <TraceDetail id={open.trace_id} />}</Drawer>
    </>
  );
}

type TraceFull = Trace & { answer: string | null; classified_by: string; steps: { agent: string; tool: string; args: Record<string, unknown>; status: string; ms?: number; rows?: number; error?: string | null }[] | null };
function TraceDetail({ id }: { id: number }) {
  const q = useApi<TraceFull>(`/agents/traces/${id}`);
  return (
    <Load q={q} h={300}>
      {(d) => (
        <>
          <Prose>{d.answer ?? "No answer was stored."}</Prose>
          <div>
            <h3 className="mb-1 font-semibold">Steps</h3>
            <ol className="space-y-1.5 text-[13px]">
              {(d.steps ?? []).map((s, i) => <li key={i} className="flex flex-wrap items-center gap-2"><Status value={s.status} /><span className="font-medium">{words(s.tool)}</span><Tag>{words(s.agent)}</Tag><span className="text-ink-2">{plain(s.args)}{s.rows !== undefined && `, ${s.rows} rows`}{s.ms !== undefined && `, ${s.ms} ms`}</span>{s.error && <span className="text-crit-ink">{s.error}</span>}</li>)}
            </ol>
          </div>
          <Facts items={[["Status", words(d.status)], ["Classified by", words(d.classified_by)], ["Model", d.model ?? "Not used"], ["Model calls", d.llm_calls], ["Asked", stamp(d.created_at)], ["Trace", d.trace_id]]} />
        </>
      )}
    </Load>
  );
}
