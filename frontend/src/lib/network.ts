import type { GraphEdge, GraphNode, Severity } from "./types";

export interface LaneFilter {
  market?: string;
  carrier?: string;
  activeOnly: boolean;
  transfers: boolean;
}
export interface Lane {
  id: string;
  source: string;
  target: string;
  kind: GraphEdge["kind"];
  units: number;
  routes: GraphEdge[];
}

/** Parallel routes between the same two places become one line; filters apply to the routes first. */
export function lanes(nodes: GraphNode[], edges: GraphEdge[], f: LaneFilter): Lane[] {
  const market = new Map(nodes.map((n) => [n.id, n.market]));
  const out = new Map<string, Lane>();
  for (const e of edges) {
    if (e.kind === "transfer" ? !f.transfers : f.activeOnly && e.units <= 0) continue;
    if (f.carrier && e.carrier !== f.carrier) continue;
    if (f.market && market.get(e.target) !== f.market) continue;
    const id = `${e.source}>${e.target}`;
    const l = out.get(id) ?? { id, source: e.source, target: e.target, kind: e.kind, units: 0, routes: [] };
    l.units += e.units;
    l.routes.push(e);
    out.set(id, l);
  }
  return [...out.values()];
}

/** What losing this place would mean. "none" means every product still has another way through. */
export const nodeRisk = (n: GraphNode): Severity | "none" => n.metrics?.criticality ?? "none";

const COLUMN: Record<string, number> = { supplier: 0, dc: 1, warehouse: 1, region: 2 };
export const NODE_W = 150;
export const NODE_H = 22;

const ROW = 27;
const COL = 330;
/** Height that shows every row at a readable size. */
export const viewHeight = (pos: Map<string, { y: number }>) => Math.max(360, Math.max(0, ...[...pos.values()].map((p) => p.y)) + NODE_H + 50);

/** Three columns that follow the goods: suppliers, warehouses, regions. Largest impact at the top. */
export function layout(nodes: GraphNode[], used: Set<string>): Map<string, { x: number; y: number }> {
  const pos = new Map<string, { x: number; y: number }>();
  const cols: GraphNode[][] = [[], [], []];
  for (const n of nodes) if (n.type in COLUMN && used.has(n.id)) cols[COLUMN[n.type]].push(n);
  const tallest = Math.max(...cols.map((c) => c.length), 1) * ROW;
  cols.forEach((c, i) => {
    c.sort((a, b) => (b.metrics?.share_units_lost ?? 0) - (a.metrics?.share_units_lost ?? 0) || a.label.localeCompare(b.label));
    const step = tallest / Math.max(c.length, 1);
    c.forEach((n, j) => pos.set(n.id, { x: i * COL, y: step * (j + 0.5) - NODE_H / 2 }));
  });
  return pos;
}
