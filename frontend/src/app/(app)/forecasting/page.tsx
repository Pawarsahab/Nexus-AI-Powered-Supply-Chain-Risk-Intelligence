"use client";

import { useState } from "react";
import { ChartPanel, Columns, Lines } from "@/components/charts";
import { FilterBar } from "@/components/filters";
import { ForecastWarning } from "@/components/monitoring";
import { ServerTable, Table } from "@/components/table";
import { Empty, Load, Note, PageHeader, Panel, Tabs, Tag } from "@/components/ui";
import { day, dec, int, pct, share, words } from "@/lib/format";
import { useApi, useFilters } from "@/lib/hooks";
import { joinSeries } from "@/lib/series";
import type { ForecastProduct, ForecastSeries, ModelRow } from "@/lib/types";

const short = (v: string) => day(v).replace(/ \d{4}$/, "");

export default function Forecasting() {
  const { filters, set } = useFilters();
  const [weeks, setWeeks] = useState<"26" | "52" | "104">("52");
  const top = useApi<ForecastProduct[]>("/forecasts/products", { page_size: 1 });
  const id = filters.product_id ?? (top.data?.[0] ? String(top.data[0].product_id) : null);
  const s = useApi<ForecastSeries>(id ? `/forecasts/${id}/series` : null, { weeks });
  const models = useApi<ModelRow[]>("/models");
  const prod = models.data?.find((m) => m.name === "demand_forecast" && m.stage === "production") ?? models.data?.find((m) => m.chosen && m.stage !== "archived");
  const groups = Object.entries(prod?.chosen ?? {}).map(([k, v]) => ({ name: words(k), ...v, wape: 100 * v.wape, naive: 100 * v.naive_wape }));
  return (
    <>
      <PageHeader title="Forecasting">Expected weekly demand for the next 13 weeks, with how far off each forecast tends to be.</PageHeader>
      <FilterBar use={["product_id"]} />
      <ForecastWarning />
      <Load q={s} h={380}>
        {(d) => {
          const rows = joinSeries(d);
          return (
            <ChartPanel
              title={d.product_name}
              sub={`Units sold a week, then the forecast with its 80% range.${filters.product_id ? "" : " This product has the highest expected demand; choose another above or below."}`}
              origin={s.meta?.data_origin}
              rows={rows}
              h={320}
              actions={<Tabs label="History" value={weeks} onChange={setWeeks} items={[{ id: "26", label: "26 weeks" }, { id: "52", label: "1 year" }, { id: "104", label: "2 years" }]} />}
              columns={[
                { key: "w", label: "Week starting", cell: (r) => day(r.week) },
                { key: "u", label: "Sold", num: true, cell: (r) => int(r.units) },
                { key: "f", label: "Forecast", num: true, cell: (r) => dec(r.yhat) },
                { key: "r", label: "Range", num: true, cell: (r) => (r.range ? `${dec(r.range[0], 0)} to ${dec(r.range[1], 0)}` : "–") },
              ]}
            >
              {d.forecast.length === 0 && <div className="mb-2"><Note>There is no live forecast for this product: it had no demand in the recent weeks the forecast learns from.</Note></div>}
              <Lines rows={rows} x="week" fx={short} fy={(v) => int(v)} series={[{ key: "units", label: "Sold (real)" }, { key: "yhat", label: "Forecast", color: "var(--s2)" }]}
                band={d.forecast.length ? { key: "range", label: "80% range", color: "var(--s2)" } : undefined}
                split={d.forecast.length ? { at: d.forecast[0].week, label: "Forecast starts" } : undefined} />
            </ChartPanel>
          );
        }}
      </Load>
      <div className="mt-4 grid items-start gap-4 xl:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <ServerTable<ForecastProduct>
          title="Demand by product"
          sub="Select a product to plot it. 30, 60 and 90 days are the first 4, 9 and 13 forecast weeks."
          path="/forecasts/products"
          defaultSort="-units_90d"
          rowKey={(r) => r.product_id}
          selected={id ? Number(id) : null}
          onRow={(r) => { set({ product_id: String(r.product_id) }); window.scrollTo({ top: 0 }); }}
          search="Product name"
          pageSize={12}
          columns={[
            { key: "p", label: "Product", sort: "product_name", cell: (r) => r.product_name },
            { key: "g", label: "Group", sort: "segment", cell: (r) => (r.segment ? <Tag>{words(r.segment)}</Tag> : "–") },
            { key: "3", label: "30 days", sort: "units_30d", num: true, cell: (r) => int(r.units_30d) },
            { key: "6", label: "60 days", sort: "units_60d", num: true, cell: (r) => int(r.units_60d) },
            { key: "9", label: "90 days", sort: "units_90d", num: true, cell: (r) => int(r.units_90d) },
            { key: "m", label: "Model", cell: (r) => words(r.model_name), className: "whitespace-nowrap" },
          ]}
        />
        {!models.data || groups.length ? (
          <Panel title="How accurate it is" sub="Weighted error (WAPE) over rolling past forecasts, next to simply repeating recent demand. Lower is better." origin="real">
            <Load q={models} h={260}>
              {() => (
                <>
                  <div className="h-56"><Columns rows={groups} x="name" fy={(v) => pct(v, 0)} series={[{ key: "wape", label: "Chosen model" }, { key: "naive", label: "Naive baseline", color: "var(--muted-mark)" }]} /></div>
                  <div className="-mx-4 mt-2">
                    <Table rows={groups} rowKey={(r) => r.name} caption="Backtest accuracy" columns={[
                      { key: "n", label: "Group", cell: (r) => r.name }, { key: "m", label: "Model", cell: (r) => words(r.model) },
                      { key: "s", label: "Products", num: true, cell: (r) => int(r.series) }, { key: "w", label: "WAPE", num: true, cell: (r) => pct(r.wape) },
                      { key: "v", label: "Naive", num: true, cell: (r) => pct(r.naive) }, { key: "b", label: "Bias", num: true, cell: (r) => share(r.bias) },
                    ]} />
                  </div>
                  <p className="mt-3 text-[13px] text-ink-2">Only the high-volume group is accurate enough to plan on alone. Treat the others as a rough guide and lean on the range.</p>
                </>
              )}
            </Load>
          </Panel>
        ) : <Empty>No forecasting model is registered.</Empty>}
      </div>
    </>
  );
}
