"use client";

import { ArrowDown, ArrowUp, ChevronLeft, ChevronRight, ChevronsUpDown, Download, Search } from "lucide-react";
import { useState, type ReactNode } from "react";
import { buildUrl, download, type Params } from "@/lib/api";
import { int, words } from "@/lib/format";
import { useAction, useApi, useDebounced } from "@/lib/hooks";
import { cx, Empty, ErrorNote, Panel, Skeleton } from "./ui";

export interface Column<T> {
  key: string;
  label: string;
  cell: (row: T) => ReactNode;
  num?: boolean;
  /** The API sort name, where the endpoint can sort by this column. */
  sort?: string;
  className?: string;
}

export function Table<T>({ rows, columns, rowKey, onRow, sort, onSort, caption, selected }: {
  rows: T[]; columns: Column<T>[]; rowKey: (r: T) => string | number; onRow?: (r: T) => void; sort?: string | null;
  onSort?: (s: string) => void; caption: string; selected?: string | number | null;
}) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse text-[13px]">
        <caption className="sr-only">{caption}</caption>
        <thead>
          <tr className="border-b border-line-strong text-left text-xs text-ink-2">
            {columns.map((c) => {
              const active = c.sort && sort?.replace("-", "") === c.sort;
              const desc = sort?.startsWith("-");
              return (
                <th
                  key={c.key}
                  scope="col"
                  aria-sort={active ? (desc ? "descending" : "ascending") : undefined}
                  className={cx("px-3 py-2 font-medium whitespace-nowrap first:pl-4 last:pr-4", c.num && "text-right")}
                >
                  {c.sort && onSort ? (
                    <button
                      type="button"
                      className={cx("inline-flex items-center gap-1 hover:text-ink", active && "text-ink")}
                      onClick={() => onSort(active && desc ? c.sort! : `-${c.sort}`)}
                    >
                      {c.label}
                      {active ? desc ? <ArrowDown size={12} aria-hidden /> : <ArrowUp size={12} aria-hidden /> : <ChevronsUpDown size={12} aria-hidden className="opacity-40" />}
                    </button>
                  ) : (
                    c.label
                  )}
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => {
            const k = rowKey(r);
            return (
              <tr
                key={k}
                tabIndex={onRow ? 0 : undefined}
                onClick={onRow ? () => onRow(r) : undefined}
                onKeyDown={onRow ? (e) => {
                  if (e.target === e.currentTarget && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); onRow(r); }
                } : undefined}
                className={cx("border-b border-line last:border-0", onRow && "cursor-pointer hover:bg-sunken", selected === k && "bg-accent-wash")}
              >
                {columns.map((c) => (
                  <td key={c.key} className={cx("px-3 py-2 align-top first:pl-4 last:pr-4", c.num && "text-right tabular-nums", c.className)}>
                    {c.cell(r)}
                  </td>
                ))}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

/** A list endpoint as a table: search, sort, paging and CSV export all run in the API (FR-P-6). */
export function ServerTable<T>({ title, sub, path, params, columns, rowKey, onRow, search, empty, actions, pageSize = 25, selected, defaultSort = null }: {
  title: string; sub?: ReactNode; path: string; params?: Params; columns: Column<T>[]; rowKey: (r: T) => string | number;
  onRow?: (r: T) => void; search?: string; empty?: ReactNode; actions?: ReactNode; pageSize?: number; selected?: string | number | null;
  defaultSort?: string | null;
}) {
  const [q, setQ] = useState("");
  const [sort, setSort] = useState<string | null>(defaultSort);
  const dq = useDebounced(q.trim());
  // Any change to what is listed starts again at page 1.
  const listKey = JSON.stringify([params, dq, sort, path]);
  const [at, setAt] = useState({ key: listKey, page: 1 });
  const page = at.key === listKey ? at.page : 1;
  const setPage = (p: number) => setAt({ key: listKey, page: p });
  const query = { ...params, q: dq || undefined, sort: sort ?? undefined };
  const list = useApi<T[]>(path, { ...query, page, page_size: pageSize });
  const csv = useAction();
  const { meta } = list;
  const total = meta?.total ?? 0;
  const pages = meta?.pages ?? 1;
  const ignored = meta?.ignored_filters ?? [];
  return (
    <Panel
      title={title}
      sub={sub}
      origin={meta?.data_origin}
      flush
      actions={
        <>
          {actions}
          <button
            type="button"
            className="btn"
            disabled={csv.busy || !total}
            onClick={() => void csv.run(() => download("GET", buildUrl(path, { ...query, format: "csv" }), "export.csv"))}
          >
            <Download size={13} aria-hidden /> {csv.busy ? "Exporting" : "Export CSV"}
          </button>
        </>
      }
    >
      {search && (
        <div className="relative px-4 pb-2">
          <Search size={14} aria-hidden className="absolute top-2 left-6.5 text-ink-3" />
          <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder={search} aria-label={search} maxLength={100} className="field w-full max-w-sm pl-8" />
        </div>
      )}
      {csv.error && <div className="px-4 pb-2"><ErrorNote error={csv.error} /></div>}
      {ignored.length > 0 && (
        <p className="px-4 pb-2 text-xs text-ink-3">Not applied to this table: {ignored.map((x) => words(x).toLowerCase()).join(", ")}.</p>
      )}
      {list.error && !list.data ? (
        <div className="px-4 pb-4"><ErrorNote error={list.error} retry={list.reload} /></div>
      ) : !list.data ? (
        <div className="px-4 pb-4"><Skeleton h={240} /></div>
      ) : list.data.length === 0 ? (
        <div className="px-4 pb-4"><Empty>{empty ?? "Nothing matches these filters."}</Empty></div>
      ) : (
        <div className={cx(list.stale && "opacity-70 transition-opacity")}>
          <Table rows={list.data} columns={columns} rowKey={rowKey} onRow={onRow} sort={sort} onSort={setSort} caption={title} selected={selected} />
          <div className="flex items-center justify-between gap-3 border-t border-line px-4 py-2 text-xs text-ink-2">
            <span className="tabular-nums">
              {int((page - 1) * pageSize + 1)} to {int(Math.min(page * pageSize, total))} of {int(total)}
            </span>
            <span className="flex items-center gap-1">
              <button type="button" className="btn btn-quiet px-2" disabled={page <= 1} onClick={() => setPage(page - 1)} aria-label="Previous page"><ChevronLeft size={15} aria-hidden /></button>
              <span className="tabular-nums">Page {int(page)} of {int(pages)}</span>
              <button type="button" className="btn btn-quiet px-2" disabled={page >= pages} onClick={() => setPage(page + 1)} aria-label="Next page"><ChevronRight size={15} aria-hidden /></button>
            </span>
          </div>
        </div>
      )}
    </Panel>
  );
}
