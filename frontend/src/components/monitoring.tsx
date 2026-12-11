"use client";

import Link from "next/link";
import { ChartPanel, Lines } from "@/components/charts";
import { Table } from "@/components/table";
import { Load, Note, Panel, Status, Tabs } from "@/components/ui";
import { dec, int, month, share, words } from "@/lib/format";
import { useApi } from "@/lib/hooks";
import type { ModelHealth, MonitorCheck } from "@/lib/types";
import { useState } from "react";

const NAME: Record<string, string> = { shipment_delay: "Shipment delay model", demand_forecast: "Demand forecast", supplier_risk_score: "Supplier risk score" };
const name = (k: string) => NAME[k] ?? words(k);
const num = (c: MonitorCheck, k: string) => (typeof c.metrics[k] === "number" ? (c.metrics[k] as number) : null);

/** Shown wherever people act on the demand forecast, for as long as monitoring says not to rely on it. */
export function ForecastWarning() {
  const q = useApi<ModelHealth>("/monitoring/models", { model: "demand_forecast" });
  const d = q.data?.decisions[0];
  if (!d || (d.decision !== "stop_using" && d.decision !== "retrain")) return null;
  const last = q.data!.checks.at(-1);
  const wape = last ? num(last, "wape") : null;
  return (
    <div className="mb-4">
      <Note tone="warn">
        <strong>Do not rely on the demand forecast for decisions.</strong> Since October 2017 each product sells for a week or two and then stops, so past sales no longer show what comes next.
        {wape !== null && <> In the latest check the forecast missed by {share(wape, 0)} of the units sold.</>} Reorder points, stock-out chances and live purchase proposals are built on it. <Link href="/models" className="underline">See model health</Link>
      </Note>
    </div>
  );
}

export function ModelHealthPanel() {
  const q = useApi<ModelHealth>("/monitoring/models");
  return (
    <Load q={q} h={420}>
      {(h) => (h.decisions.length === 0 ? (
        <Panel title="Model health"><Note>No checks have run yet. Run scripts/monitor_models.py.</Note></Panel>
      ) : (
        <>
          <Panel title="Model health" sub="Each model is checked against what happened after it was trained. The rules are in configs/monitoring.yaml; a person decides what to do." origin={q.meta?.data_origin} flush>
            <Table rows={h.decisions} rowKey={(r) => r.model_name} caption="Model health" columns={[
              { key: "n", label: "Model", cell: (r) => <span className="font-medium">{name(r.model_name)} {r.model_version}</span>, className: "whitespace-nowrap" },
              { key: "d", label: "Advice", cell: (r) => <Status value={r.decision} /> },
              { key: "w", label: "Why", cell: (r) => r.reasons.join("; ") },
            ]} />
          </Panel>
          <Checks health={h} />
        </>
      ))}
    </Load>
  );
}

function Checks({ health }: { health: ModelHealth }) {
  const [view, setView] = useState("shipment_delay");
  const of = (m: string, t: MonitorCheck["check_type"]) => health.checks.filter((c) => c.model_name === m && c.check_type === t && c.status !== "insufficient_data");
  const tabs = <Tabs label="Monitored model" value={view} onChange={setView} items={health.decisions.map((d) => ({ id: d.model_name, label: name(d.model_name) }))} />;
  if (view === "demand_forecast") {
    const rows = of(view, "forecast_accuracy");
    return (
      <Panel title="Forecast error after October 2017" sub="Four-week forecasts remade at three later dates and compared with sales. Error is the units missed as a share of the units sold; having no forecast scores 100%." actions={tabs} flush>
        <Table rows={rows} rowKey={(r) => r.period_start} caption="Forecast accuracy by period" columns={[
          { key: "p", label: "Four weeks from", cell: (r) => r.period_start },
          { key: "w", label: "Forecast error", num: true, cell: (r) => share(num(r, "wape"), 0) },
          { key: "n", label: "Repeat last week", num: true, cell: (r) => share(num(r, "naive_wape"), 0) },
          { key: "b", label: "Error when chosen", num: true, cell: (r) => share(num(r, "backtest_wape"), 0) },
          { key: "c", label: "Sales covered", num: true, cell: (r) => share(num(r, "share_of_units_forecast"), 0) },
          { key: "s", label: "Status", cell: (r) => <Status value={r.status} /> },
        ]} />
      </Panel>
    );
  }
  if (view === "supplier_risk_score") {
    const rows = of(view, "score_validity").map((c) => ({ month: c.period_start, rho: num(c, "spearman_risk"), suppliers: c.n, status: c.status }));
    return (
      <ChartPanel title="Does the supplier score predict lateness?" sub="Rank correlation between each month's score and the late rate of orders due in the next three months. 1 is a perfect ranking, 0 is chance." actions={tabs} rows={rows} columns={[
        { key: "m", label: "Month", cell: (r) => month(r.month) }, { key: "r", label: "Rank correlation", num: true, cell: (r) => dec(r.rho, 2) },
        { key: "n", label: "Suppliers", num: true, cell: (r) => int(r.suppliers) }, { key: "s", label: "Status", cell: (r) => <Status value={r.status} /> },
      ]}>
        <Lines rows={rows} x="month" fx={month} fy={(v) => dec(v, 1)} series={[{ key: "rho", label: "Rank correlation" }]} domain={[-1, 1]} />
      </ChartPanel>
    );
  }
  const drift = new Map(of("shipment_delay", "data_drift").map((c) => [c.period_start, c]));
  const rows = of("shipment_delay", "performance").map((c) => ({
    month: c.period_start, n: c.n, model: num(c, "roc_auc"), fresh: num(c, "challenger_roc_auc"), gap: num(c, "calibration_gap"), status: c.status,
    drifted: drift.has(c.period_start) ? num(drift.get(c.period_start)!, "features_over_act") : null,
    weight: drift.has(c.period_start) ? num(drift.get(c.period_start)!, "model_weight_of_drifted_features") : null,
  }));
  const last = rows.at(-1);
  return (
    <ChartPanel
      title="Delay model month by month" origin="real labels, derived scores" actions={tabs} rows={rows}
      sub={last && <>ROC AUC on each month&rsquo;s shipments: 0.5 is chance, 1 is perfect. {last.drifted} inputs no longer look like the training data, but they carry only {share(last.weight, 0)} of the model&rsquo;s weight, so accuracy has held.</>}
      columns={[
        { key: "m", label: "Month", cell: (r) => month(r.month) }, { key: "n", label: "Shipments", num: true, cell: (r) => int(r.n) },
        { key: "a", label: "ROC AUC", num: true, cell: (r) => dec(r.model, 3) }, { key: "f", label: "If retrained monthly", num: true, cell: (r) => dec(r.fresh, 3) },
        { key: "g", label: "Predicted minus actual late rate", num: true, cell: (r) => share(r.gap) }, { key: "d", label: "Drifted inputs", num: true, cell: (r) => int(r.drifted) },
        { key: "s", label: "Status", cell: (r) => <Status value={r.status} /> },
      ]}
    >
      <Lines rows={rows} x="month" fx={month} fy={(v) => dec(v, 2)} domain={[0.5, 1]} series={[{ key: "model", label: "Model in use" }, { key: "fresh", label: "Retrained every month" }]} />
    </ChartPanel>
  );
}
