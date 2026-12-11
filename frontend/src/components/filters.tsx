"use client";

import { RotateCcw, SlidersHorizontal } from "lucide-react";
import { words } from "@/lib/format";
import { useFilterOptions, useFilters, type FilterKey } from "@/lib/hooks";
import { cx } from "./ui";

/**
 * The global filters (FR-P-3). Each page lists the ones its data can use. A filter chosen on another
 * page that this page cannot use stays in the address and is named here, so nothing is dropped silently.
 */
export function FilterBar({ use }: { use: FilterKey[] }) {
  const { filters, set } = useFilters();
  const opt = useFilterOptions();
  const active = Object.keys(filters) as FilterKey[];
  const unused = active.filter((k) => !use.includes(k));
  const lists: Partial<Record<FilterKey, { v: string; t: string }[]>> = {
    market: opt?.market.map((x) => ({ v: x, t: x })),
    order_region: opt?.order_region.map((x) => ({ v: x, t: x })),
    shipping_mode: opt?.shipping_mode.map((x) => ({ v: x, t: x })),
    customer_segment: opt?.customer_segment.map((x) => ({ v: x, t: x })),
    shipment_status: opt?.shipment_status.map((x) => ({ v: x, t: x })),
    risk_category: opt?.risk_category.map((x) => ({ v: x, t: words(x) })),
    warehouse_id: opt?.warehouses.map((x) => ({ v: String(x.warehouse_id), t: `${x.code} ${x.name}` })),
    supplier_id: opt?.suppliers.map((x) => ({ v: String(x.supplier_id), t: `${x.code} (${x.country})` })),
    product_id: opt?.products.map((x) => ({ v: String(x.product_id), t: x.name })),
  };
  const LABEL: Partial<Record<FilterKey, string>> = {
    date_from: "From", date_to: "To", order_region: "Region", warehouse_id: "Warehouse", supplier_id: "Supplier", product_id: "Product",
    shipment_status: "Status", risk_category: "Risk", shipping_mode: "Mode", customer_segment: "Segment",
  };
  const name = (k: FilterKey) => LABEL[k] ?? words(k);
  return (
    <div role="group" aria-label="Filters" className="mb-4 flex flex-wrap items-end gap-x-3 gap-y-2">
      <SlidersHorizontal size={15} aria-hidden className="mb-2 text-ink-3" />
      {use.map((k) => (
        <label key={k} className="flex flex-col gap-0.5 text-xs text-ink-2">
          {name(k)}
          {k === "date_from" || k === "date_to" ? (
            <input
              type="date"
              className={cx("field w-34", filters[k] && "border-accent")}
              value={filters[k] ?? ""}
              min={opt?.order_dates.min}
              max={opt?.order_dates.max}
              onChange={(e) => set({ [k]: e.target.value || null })}
            />
          ) : (
            <select
              className={cx("field w-34", filters[k] && "border-accent")}
              value={filters[k] ?? ""}
              disabled={!opt}
              onChange={(e) => set({ [k]: e.target.value || null })}
            >
              <option value="">All</option>
              {lists[k]?.map((o) => <option key={o.v} value={o.v}>{o.t}</option>)}
            </select>
          )}
        </label>
      ))}
      {active.length > 0 && (
        <button type="button" className="btn btn-quiet" onClick={() => set(Object.fromEntries(active.map((k) => [k, null])))}>
          <RotateCcw size={13} aria-hidden /> Clear filters
        </button>
      )}
      {unused.length > 0 && (
        <p className="basis-full text-xs text-ink-3">
          Kept from another page but not used here: {unused.map((k) => name(k).toLowerCase()).join(", ")}.
        </p>
      )}
    </div>
  );
}
