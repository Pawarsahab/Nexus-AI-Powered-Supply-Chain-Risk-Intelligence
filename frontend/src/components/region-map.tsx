"use client";

import { geoNaturalEarth1, geoPath } from "d3-geo";
import { useMemo, useState } from "react";
import { feature } from "topojson-client";
import type { GeometryCollection, Topology } from "topojson-specification";
import world from "world-atlas/land-110m.json";
import { dec, int, pct } from "@/lib/format";
import type { RegionPoint } from "@/lib/types";

const W = 900;
const H = 440;
const land = feature(world as unknown as Topology, (world as unknown as { objects: { land: GeometryCollection } }).objects.land);
const projection = geoNaturalEarth1().fitExtent([[4, 4], [W - 4, H - 4]], { type: "Sphere" });
const LAND = geoPath(projection)(land) ?? "";

/** Four steps of one hue. The breaks come from the regions on screen, so small differences stay visible. */
const STEPS = ["var(--q1)", "var(--q2)", "var(--q3)", "var(--q4)"];
export function breaks(values: number[]): number[] {
  const lo = Math.min(...values);
  const hi = Math.max(...values);
  return [1, 2, 3].map((i) => lo + ((hi - lo) * i) / 4);
}

export function RegionMap({ rows, selected, onSelect }: { rows: RegionPoint[]; selected?: string; onSelect: (region: string | null) => void }) {
  const [hover, setHover] = useState<string | null>(null);
  const pts = useMemo(() => {
    const max = Math.max(...rows.map((r) => r.shipments), 1);
    return rows
      .filter((r) => r.lat !== null && r.lon !== null && r.late_pct !== null)
      .map((r) => {
        const [x, y] = projection([r.lon!, r.lat!]) ?? [0, 0];
        return { r, x, y, size: 5 + 17 * Math.sqrt(r.shipments / max) };
      })
      .sort((a, b) => b.size - a.size);
  }, [rows]);
  const b = breaks(pts.map((p) => p.r.late_pct!));
  const color = (v: number) => STEPS[b.filter((x) => v >= x).length];
  const shown = pts.find((p) => p.r.order_region === (hover ?? selected));
  const lo = Math.min(...pts.map((p) => p.r.late_pct!));
  const edges = [lo, ...b];
  return (
    <div className="relative">
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="group" aria-label="Map of destination regions">
        <path d={LAND} fill="var(--land)" />
        {pts.map(({ r, x, y, size }) => {
          const on = r.order_region === selected;
          return (
            <circle
              key={r.order_region}
              cx={x}
              cy={y}
              r={size}
              fill={color(r.late_pct!)}
              fillOpacity={0.9}
              stroke={on ? "var(--ink)" : "var(--surface)"}
              strokeWidth={on ? 3 : 2}
              role="button"
              tabIndex={0}
              aria-pressed={on}
              aria-label={`${r.order_region}: ${int(r.shipments)} shipments, ${pct(r.late_pct)} late`}
              className="cursor-pointer"
              onMouseEnter={() => setHover(r.order_region)}
              onMouseLeave={() => setHover(null)}
              onFocus={() => setHover(r.order_region)}
              onBlur={() => setHover(null)}
              onClick={() => onSelect(on ? null : r.order_region)}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  onSelect(on ? null : r.order_region);
                }
              }}
            />
          );
        })}
      </svg>
      {shown && (
        <div
          className="pointer-events-none absolute z-10 w-48 rounded-md border border-line-strong bg-surface px-3 py-2 text-[12.5px] shadow-md"
          style={{ left: `${Math.min(78, (100 * shown.x) / W + 2)}%`, top: `${Math.min(70, (100 * shown.y) / H)}%` }}
        >
          <div className="font-semibold">{shown.r.order_region}</div>
          <div>{int(shown.r.shipments)} shipments</div>
          <div>{pct(shown.r.late_pct)} delivered late</div>
          <div>{dec(shown.r.avg_delay_days_late, 2)} days late on average</div>
        </div>
      )}
      <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-ink-2">
        <span>Share delivered late</span>
        {STEPS.map((c, i) => (
          <span key={c} className="inline-flex items-center gap-1.5">
            <span className="size-3 rounded-full" style={{ background: c }} aria-hidden />
            from {pct(edges[i])}
          </span>
        ))}
        <span>Circles sit at approximate region centres, not facilities. Their area follows the number of shipments.</span>
      </div>
    </div>
  );
}
