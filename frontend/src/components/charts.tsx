"use client";

import { Table2, ChartLine } from "lucide-react";
import { useState, type ReactNode } from "react";
import {
  Area, Bar, BarChart, CartesianGrid, Cell, ComposedChart, LabelList, Legend, Line, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";
import { Table, type Column } from "./table";
import { Empty, Panel } from "./ui";

const tick = { fill: "var(--ink-2)", fontSize: 12 };
const tip = {
  contentStyle: { background: "var(--surface)", border: "1px solid var(--line-strong)", borderRadius: 6, fontSize: 12.5, color: "var(--ink)" },
  labelStyle: { color: "var(--ink-2)", marginBottom: 2 },
  itemStyle: { color: "var(--ink)", padding: 0 },
};
type Fmt = (v: number) => string;

const clip = (s: string, n: number) => (s.length > n ? `${s.slice(0, n - 1)}…` : s);

export interface Series {
  key: string;
  label: string;
  color?: string;
}

/** A panel with one chart and the same numbers as a table, so no value is only readable by hovering. */
export function ChartPanel<T extends object>({ title, sub, origin, rows, columns, children, className, actions, h = 260 }: {
  title: string; sub?: ReactNode; origin?: unknown; rows: T[]; columns: Column<T>[]; children: ReactNode; className?: string; actions?: ReactNode; h?: number;
}) {
  const [table, setTable] = useState(false);
  return (
    <Panel
      title={title}
      sub={sub}
      origin={origin}
      className={className}
      actions={
        <>
          {actions}
          <button type="button" className="btn btn-quiet px-2" aria-pressed={table} onClick={() => setTable(!table)} title={table ? "Show the chart" : "Show the numbers"}>
            {table ? <ChartLine size={15} aria-hidden /> : <Table2 size={15} aria-hidden />}
            <span className="sr-only">{table ? "Show the chart" : "Show the numbers"}: {title}</span>
          </button>
        </>
      }
    >
      {rows.length === 0 ? (
        <Empty>No data for these filters.</Empty>
      ) : table ? (
        <div className="-mx-4 overflow-y-auto" style={{ maxHeight: h + 40 }}>
          <Table rows={rows} columns={columns} rowKey={(r) => rows.indexOf(r)} caption={title} />
        </div>
      ) : (
        <div style={{ height: h }}>{children}</div>
      )}
    </Panel>
  );
}

export function Lines({ rows, x, series, fx, fy, band, split, domain }: {
  rows: object[]; x: string; series: Series[]; fx?: (v: string) => string; fy: Fmt; band?: { key: string; label: string; color: string };
  split?: { at: string; label: string }; domain?: [number | "auto", number | "auto"];
}) {
  const many = series.length > 1 || !!band;
  return (
    <ResponsiveContainer width="100%" height="100%">
      <ComposedChart data={rows} margin={{ top: 12, right: 16, bottom: 0, left: 0 }}>
        <CartesianGrid vertical={false} stroke="var(--grid)" />
        <XAxis dataKey={x} tickFormatter={fx} tick={tick} tickLine={false} axisLine={{ stroke: "var(--line-strong)" }} minTickGap={36} />
        <YAxis tickFormatter={fy} tick={tick} tickLine={false} axisLine={false} width={52} domain={domain} />
        <Tooltip
          {...tip}
          cursor={{ stroke: "var(--line-strong)" }}
          labelFormatter={(v) => (fx ? fx(String(v)) : String(v))}
          formatter={(v, n) => [Array.isArray(v) ? v.map((z) => fy(Number(z))).join(" to ") : v == null ? "no data" : fy(Number(v)), n]}
        />
        {many && <Legend iconType="plainline" iconSize={16} wrapperStyle={{ fontSize: 12.5 }} formatter={(v) => <span style={{ color: "var(--ink-2)" }}>{v}</span>} />}
        {band && <Area dataKey={band.key} name={band.label} stroke="none" fill={band.color} fillOpacity={0.14} isAnimationActive={false} activeDot={false} />}
        {split && <ReferenceLine x={split.at} stroke="var(--line-strong)" label={{ value: split.label, position: "insideTopLeft", fill: "var(--ink-2)", fontSize: 12 }} />}
        {series.map((s, i) => (
          <Line
            key={s.key}
            dataKey={s.key}
            name={s.label}
            stroke={s.color ?? `var(--s${i + 1})`}
            strokeWidth={2}
            strokeLinecap="round"
            dot={rows.length < 3}
            activeDot={{ r: 5, stroke: "var(--surface)", strokeWidth: 2 }}
            isAnimationActive={false}
          />
        ))}
      </ComposedChart>
    </ResponsiveContainer>
  );
}

/** Horizontal bars for comparing named items; the value sits at the end of each bar. */
export function HBars<T extends object>({ rows, name, value, fmt, color = "var(--s1)", colorOf, width = 150, label }: {
  rows: T[]; name: string; value: string; fmt: Fmt; color?: string; colorOf?: (r: T) => string; width?: number; label: string;
}) {
  return (
    <ResponsiveContainer width="100%" height="100%">
      <BarChart data={rows} layout="vertical" margin={{ top: 0, right: 64, bottom: 0, left: 0 }} barCategoryGap={4}>
        <XAxis type="number" hide domain={[(min: number) => Math.min(0, min * 1.4), "auto"]} />
        <YAxis type="category" dataKey={name} width={width} tick={tick} tickLine={false} axisLine={{ stroke: "var(--line-strong)" }} interval={0} tickFormatter={(v: string) => clip(v, Math.floor(width / 7))} />
        <Tooltip {...tip} cursor={{ fill: "var(--sunken)" }} formatter={(v) => [fmt(Number(v)), label]} />
        <Bar dataKey={value} maxBarSize={20} radius={[0, 4, 4, 0]} fill={color} isAnimationActive={false}>
          {colorOf && rows.map((r, i) => <Cell key={i} fill={colorOf(r)} />)}
          <LabelList dataKey={value} position="right" formatter={(v) => fmt(Number(v))} style={{ fill: "var(--ink)", fontSize: 12 }} />
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  );
}

/** Columns side by side for the same measure in two or three states. */
export function Columns({ rows, x, series, fy }: { rows: object[]; x: string; series: Series[]; fy: Fmt }) {
  return (
    <ResponsiveContainer width="100%" height="100%">
      <BarChart data={rows} margin={{ top: 12, right: 8, bottom: 0, left: 0 }} barGap={2}>
        <CartesianGrid vertical={false} stroke="var(--grid)" />
        <XAxis dataKey={x} tick={tick} tickLine={false} axisLine={{ stroke: "var(--line-strong)" }} />
        <YAxis tickFormatter={fy} tick={tick} tickLine={false} axisLine={false} width={56} />
        <Tooltip {...tip} cursor={{ fill: "var(--sunken)" }} formatter={(v, n) => [fy(Number(v)), n]} />
        {series.length > 1 && <Legend iconType="square" iconSize={10} wrapperStyle={{ fontSize: 12.5 }} formatter={(v) => <span style={{ color: "var(--ink-2)" }}>{v}</span>} />}
        {series.map((s, i) => (
          <Bar key={s.key} dataKey={s.key} name={s.label} fill={s.color ?? `var(--s${i + 1})`} maxBarSize={24} radius={[4, 4, 0, 0]} isAnimationActive={false} />
        ))}
      </BarChart>
    </ResponsiveContainer>
  );
}
