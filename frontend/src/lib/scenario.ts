import { dec, int, share, usd, words } from "./format";
import type { ImpactRow, Shock } from "./types";

export const SHOCK_LABEL: Record<Shock["type"], string> = {
  supplier_unavailable: "A supplier stops delivering",
  demand_change: "Demand changes",
  transport_cost_change: "Transport costs change",
  route_unavailable: "A route or carrier is lost",
  lead_time_change: "Lead times change",
};

export function newShock(type: Shock["type"]): Shock {
  switch (type) {
    case "supplier_unavailable": return { type, supplier: "top_volume" };
    case "demand_change": return { type, pct: 20 };
    case "transport_cost_change": return { type, pct: 20 };
    case "route_unavailable": return { type, route: "busiest_inbound" };
    case "lead_time_change": return { type, days: 7, supplier: "all" };
  }
}

const pm = (v: number) => `${v > 0 ? "+" : ""}${v}`;
export function shockText(s: Shock): string {
  switch (s.type) {
    case "supplier_unavailable": return `${s.supplier === "top_volume" ? "Largest supplier" : s.supplier} unavailable`;
    case "demand_change": return `Demand ${pm(s.pct)}%`;
    case "transport_cost_change": return `Transport cost ${pm(s.pct)}%`;
    case "route_unavailable": return s.carrier ? `Carrier ${s.carrier} unavailable` : s.route === "busiest_inbound" ? "Busiest inbound route unavailable" : `Route ${s.route} unavailable`;
    case "lead_time_change": return `Lead time ${pm(s.days)} days${s.supplier === "all" ? "" : ` at ${s.supplier}`}`;
  }
}

export function impactFormat(r: Pick<ImpactRow, "key">): (v: number | null) => string {
  if (/cost/.test(r.key)) return usd;
  if (/rate|share|service_level|probability/.test(r.key)) return (v) => share(v);
  if (/pairs|products/.test(r.key)) return int;
  return (v) => dec(v, 1);
}

/** A change in a share is in percentage points, not in percent. */
export function changeFormat(r: Pick<ImpactRow, "key">): (v: number | null) => string {
  return !/cost/.test(r.key) && /rate|share|service_level|probability/.test(r.key) ? (v) => (v === null ? "–" : `${dec(v * 100, 1)} pts`) : impactFormat(r);
}

/** Whether a change is good or bad news, given which direction is better. */
export function verdict(r: Pick<ImpactRow, "better">, change: number | null): "better" | "worse" | "same" | null {
  if (change === null) return null;
  if (Math.abs(change) < 1e-9) return "same";
  if (r.better !== "lower" && r.better !== "higher") return null;
  return change < 0 === (r.better === "lower") ? "better" : "worse";
}
export const groupLabel = (g: string) => words(g);
