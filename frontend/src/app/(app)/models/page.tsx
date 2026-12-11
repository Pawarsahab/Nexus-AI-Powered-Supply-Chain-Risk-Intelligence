"use client";

import { useState } from "react";
import { HBars } from "@/components/charts";
import { AnyRows, plain } from "@/components/data";
import { ModelHealthPanel } from "@/components/monitoring";
import { Table } from "@/components/table";
import { Drawer, Empty, Facts, Load, Note, PageHeader, Panel, riskTone, Status, Tag } from "@/components/ui";
import { day, dec, int, share, stamp, words } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import type { Batch, ModelDetail, ModelRow, Severity } from "@/lib/types";

const BANDS: Severity[] = ["critical", "high", "medium", "low"];
const SHOWN = ["roc_auc", "pr_auc", "f1", "precision", "recall", "accuracy", "brier", "ece"];
type Metrics = Record<string, number>;

export default function Models() {
  const q = useApi<ModelRow[]>("/models");
  const b = useApi<Batch[]>("/models/monitoring/batches");
  const [open, setOpen] = useState<ModelRow | null>(null);
  const delay = q.data?.find((m) => m.name === "shipment_delay" && m.stage === "production");
  return (
    <>
      <PageHeader title="Models">Which models are in use, how well they did on data they had not seen, and whether new data still looks like the training data.</PageHeader>
      <div className="space-y-4">
        <Panel title="Registered models" sub="Figures were stored when each model was trained. Open a model for all of them." origin={q.meta?.data_origin} flush>
          <div className="pb-2"><Load q={q} h={240} empty="No models are registered.">
            {(d) => <Table rows={d} rowKey={(r) => r.model_id} onRow={setOpen} caption="Registered models" columns={[
              { key: "n", label: "Model", cell: (r) => <span className="font-medium">{words(r.name)} {r.version}</span> },
              { key: "s", label: "Stage", cell: (r) => <Status value={r.stage} /> },
              { key: "m", label: "Headline result", cell: (r) => headline(r) },
              { key: "t", label: "Labels", cell: (r) => r.target ? <Tag tone={r.target === "real" ? "good" : "warn"}>{words(r.target)}</Tag> : "–" },
              { key: "d", label: "Trained", cell: (r) => stamp(r.trained_at), className: "whitespace-nowrap" },
            ]} />}
          </Load></div>
        </Panel>
        <ModelHealthPanel />
        {delay && <DelayModel id={delay.model_id} />}
        <Load q={b} h={320} empty="No batch reports yet. Run scripts/score_shipments.py to make one.">{(d) => <Batches list={d} origin={b.meta?.data_origin} />}</Load>
      </div>
      <Drawer open={!!open} onClose={() => setOpen(null)} title={open ? `${words(open.name)} ${open.version}` : ""}>{open && <Detail id={open.model_id} />}</Drawer>
    </>
  );
}

function headline(r: ModelRow) {
  if (r.test_metrics?.roc_auc !== undefined) return `ROC AUC ${dec(r.test_metrics.roc_auc, 3)}, F1 ${dec(r.test_metrics.f1, 3)} on ${int(r.test_metrics.n)} test shipments`;
  if (r.chosen?.high_volume) return `WAPE ${share(r.chosen.high_volume.wape)} for high-volume products (naive ${share(r.chosen.high_volume.naive_wape)})`;
  return "See details";
}

function DelayModel({ id }: { id: number }) {
  const q = useApi<ModelDetail>(`/models/${id}`);
  return (
    <Panel title="Shipment delay model against a one-line rule" sub="The rule only looks at the shipping mode. Both were measured on the same held-out shipments." origin="real labels, derived scores" flush>
      <Load q={q} h={260}>
        {(d) => {
          const t = d.metrics.test as Metrics | undefined;
          const r = d.metrics.baseline_mode_cutoff as Metrics | undefined;
          if (!t) return <div className="px-4 pb-4"><Empty>No test metrics were stored for this model.</Empty></div>;
          const low = (k: string) => k === "brier" || k === "ece";
          const wins = r ? SHOWN.filter((k) => (low(k) ? t[k] < r[k] : t[k] > r[k])).length : 0;
          return (
            <>
              <Table rows={SHOWN.filter((k) => t[k] !== undefined)} rowKey={(k) => k} caption="Delay model metrics" columns={[
                { key: "k", label: "Metric", cell: (k) => words(k) },
                { key: "m", label: "Model", num: true, cell: (k) => dec(t[k], 4) },
                { key: "r", label: "Shipping mode rule", num: true, cell: (k) => dec(r?.[k], 4) },
                { key: "b", label: "Better", cell: (k) => (r ? ((low(k) ? t[k] < r[k] : t[k] > r[k]) ? "Model" : "Rule") : "–") },
              ]} />
              {r && <div className="px-4 py-3"><Note>The model is better on {wins} of {SHOWN.length} metrics, by small margins. Shipping mode carries almost all of the signal in this data, so the model adds an explanation of each score more than it adds accuracy.</Note></div>}
            </>
          );
        }}
      </Load>
    </Panel>
  );
}

function Batches({ list, origin }: { list: Batch[]; origin: unknown }) {
  const good = list.filter((x) => !x.error);
  const [file, setFile] = useState(good.find((x) => x.model === "shipment_delay")?.file ?? good[0]?.file);
  const b = good.find((x) => x.file === file);
  if (!b) return <Empty>The batch reports could not be read.</Empty>;
  const psi = Object.entries({ ...b.drift?.numeric_psi, ...b.drift?.categorical_psi }).map(([k, v]) => ({ name: words(k), v })).sort((x, y) => y.v - x.v);
  return (
    <Panel title="Batch scoring and drift" sub={`${int(b.scored)} shipments scored, ${day(b.window[0])} to ${day(b.window[1])}.`} origin={origin}
      actions={<select className="field" aria-label="Batch" value={file} onChange={(e) => setFile(e.target.value)}>{good.map((x) => <option key={x.file} value={x.file}>{x.batch_id}</option>)}</select>}>
      <div className="grid gap-6 lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
        <div>
          <h3 className="mb-2 text-[13px] font-semibold">Shipments by predicted risk</h3>
          <div className="h-32"><HBars rows={BANDS.map((k) => ({ k, name: words(k), n: b.bands[k] ?? 0 }))} name="name" value="n" width={70} fmt={int} label="Shipments" colorOf={(r) => riskTone(r.k)} /></div>
          <div className="mt-4"><Facts items={[["Predicted late", int(b.predicted_late)], ["Mean probability", share(b.drift?.score_distribution.mean)], ["Model", `${b.model} ${b.version}`], ["Labels", words(b.target)]]} /></div>
        </div>
        <div>
          <h3 className="text-[13px] font-semibold">Feature drift (PSI)</h3>
          <p className="mb-2 text-[13px] text-ink-2">Above 0.2, shown in orange, the feature no longer looks like the training data.</p>
          {psi.length ? <div style={{ height: 24 * psi.length }}><HBars rows={psi} name="name" value="v" width={170} fmt={(v) => dec(v, v < 1 ? 3 : 1)} label="PSI" colorOf={(r) => (r.v > 0.2 ? "var(--s2)" : "var(--s1)")} /></div> : <Empty>This batch stored no drift figures.</Empty>}
          {!!b.drift?.features_psi_over_0_2.length && <div className="mt-3"><Note tone="warn">{b.drift.features_psi_over_0_2.length} features drifted in this batch. Model health above shows whether that cost any accuracy.</Note></div>}
        </div>
      </div>
    </Panel>
  );
}

function Detail({ id }: { id: number }) {
  const q = useApi<ModelDetail>(`/models/${id}`);
  return (
    <Load q={q} h={400}>
      {(d) => (
        <>
          <Facts items={[["Stage", words(d.stage)], ["Trained", stamp(d.trained_at)], ["Data", d.data_snapshot ?? "–"], ["Labels", plain(d.metrics.target)]]} />
          {typeof d.metrics.label_note === "string" && <Note>{d.metrics.label_note}</Note>}
          {Object.entries(d.metrics).filter(([k]) => !["target", "label_note"].includes(k)).map(([k, v]) => {
            const rows = Array.isArray(v) && v.length && typeof v[0] === "object" ? (v as Record<string, unknown>[])
              : v && typeof v === "object" && !Array.isArray(v) && Object.values(v).every((x) => x && typeof x === "object" && !Array.isArray(x)) && Object.keys(v).length
                ? Object.entries(v).map(([g, x]) => ({ group: words(g), ...(x as object) })) : null;
            return (
              <section key={k}>
                <h3 className="mb-1 font-semibold">{words(k)}</h3>
                {rows ? <div className="-mx-5"><AnyRows rows={rows} caption={words(k)} /></div>
                  : v && typeof v === "object" && !Array.isArray(v) ? <Facts items={Object.entries(v).map(([a, x]) => [words(a), plain(x)])} /> : <p className="text-[13px]">{plain(v)}</p>}
              </section>
            );
          })}
          {d.prediction_batches.length > 0 && <section><h3 className="mb-1 font-semibold">Stored predictions</h3><div className="-mx-5"><Table rows={d.prediction_batches} rowKey={(r) => r.batch_id} caption="Stored predictions" columns={[
            { key: "b", label: "Batch", cell: (r) => r.batch_id }, { key: "n", label: "Predictions", num: true, cell: (r) => int(r.predictions) }, { key: "m", label: "Mean probability", num: true, cell: (r) => share(r.mean_probability) },
          ]} /></div></section>}
        </>
      )}
    </Load>
  );
}
