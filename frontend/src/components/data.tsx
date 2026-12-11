"use client";

import Link from "next/link";
import type { ReactNode } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { dec, int, words } from "@/lib/format";
import type { FilterOptions } from "@/lib/types";
import { Table } from "./table";
import { Facts } from "./ui";

/** Text from the assistant or a report. Raw HTML and images are never rendered. */
export function Prose({ children }: { children: string }) {
  return (
    <div className="prose-nexus">
      <Markdown remarkPlugins={[remarkGfm]} disallowedElements={["img"]}>{children}</Markdown>
    </div>
  );
}

export function plain(v: unknown): string {
  if (v === null || v === undefined || v === "") return "–";
  if (typeof v === "boolean") return v ? "Yes" : "No";
  if (typeof v === "number") return Number.isInteger(v) ? (Math.abs(v) >= 10_000 ? int(v) : String(v)) : dec(v, Math.abs(v) < 1 ? 4 : 2);
  if (typeof v === "string") return v;
  if (Array.isArray(v)) return v.length ? v.map(plain).join(", ") : "None";
  return Object.entries(v as object).map(([k, x]) => `${words(k).toLowerCase()} ${plain(x)}`).join("; ");
}

/** Rows whose columns are only known at run time (tool results, evidence lists). */
export function AnyRows({ rows, caption }: { rows: Record<string, unknown>[]; caption: string }) {
  const keys = [...new Set(rows.flatMap((r) => Object.keys(r)))];
  return (
    <Table<{ i: number; r: Record<string, unknown> }>
      rows={rows.map((r, i) => ({ i, r }))}
      rowKey={(x) => x.i}
      caption={caption}
      columns={keys.map((k) => ({ key: k, label: words(k), num: typeof rows[0]?.[k] === "number" && !/_id$|^id$/.test(k), cell: (x) => plain(x.r[k]) }))}
    />
  );
}

/** Evidence as label and value pairs, with lists of objects as small tables. */
export function Evidence({ data, skip = [] }: { data: Record<string, unknown>; skip?: string[] }) {
  const all = Object.entries(data).filter(([k]) => !skip.includes(k));
  const isRows = (v: unknown): v is Record<string, unknown>[] => Array.isArray(v) && v.length > 0 && typeof v[0] === "object" && v[0] !== null;
  const tables = all.filter(([, v]) => isRows(v));
  return (
    <div className="space-y-4">
      <Facts items={all.filter(([, v]) => !isRows(v)).map(([k, v]) => [words(k), plain(v)] as [ReactNode, ReactNode])} />
      {tables.map(([k, v]) => (
        <div key={k}>
          <h4 className="mb-1 text-xs text-ink-3">{words(k)}</h4>
          <AnyRows rows={v as Record<string, unknown>[]} caption={words(k)} />
        </div>
      ))}
    </div>
  );
}

/** The page that shows an alert's or a request's subject (FR-A-4). */
export function entityHref(type: string | null, id: string | null, opt?: FilterOptions): string | null {
  if (!type || !id) return null;
  const wh = (code: string) => opt?.warehouses.find((x) => x.code === code)?.warehouse_id;
  switch (type) {
    case "supplier": {
      const s = opt?.suppliers.find((x) => x.code === id);
      return s ? `/suppliers/${s.supplier_id}` : null;
    }
    case "product":
      return `/forecasting?product_id=${encodeURIComponent(id)}`;
    case "product_warehouse": {
      const [p, code] = id.split("@");
      const w = wh(code ?? "");
      return `/inventory?product_id=${encodeURIComponent(p)}${w ? `&warehouse_id=${w}` : ""}`;
    }
    case "warehouse": {
      const w = wh(id);
      return w ? `/inventory?warehouse_id=${w}` : null;
    }
    case "warehouse_mode": {
      const at = id.indexOf("/");
      const w = wh(id.slice(0, at));
      return w ? `/shipments?warehouse_id=${w}&shipping_mode=${encodeURIComponent(id.slice(at + 1))}` : null;
    }
    case "scenario":
    case "scenario_simulation":
      return `/scenarios?scenario=${encodeURIComponent(id)}`;
    case "alert":
      return `/alerts?alert=${encodeURIComponent(id)}`;
    case "route":
    case "carrier":
    case "lane":
      return "/network";
    default:
      return null;
  }
}
export function EntityLink({ type, id, opt }: { type: string | null; id: string | null; opt?: FilterOptions }) {
  const href = entityHref(type, id, opt);
  return href ? <Link className="link" href={href}>Open {words(type).toLowerCase()}</Link> : null;
}
