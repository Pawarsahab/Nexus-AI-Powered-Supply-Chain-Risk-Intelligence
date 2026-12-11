"use client";

import { Controls, Handle, Position, ReactFlow, type Edge, type Node, type NodeProps } from "@xyflow/react";
import { AlertOctagon, AlertTriangle, CircleAlert } from "lucide-react";
import { memo, useMemo } from "react";
import { layout, NODE_H, NODE_W, nodeRisk, viewHeight, type Lane } from "@/lib/network";
import type { GraphNode } from "@/lib/types";
import { cx, riskTone } from "./ui";

type Data = { node: GraphNode; dim: boolean; on: boolean };
type PlaceNode = Node<Data, "place">;
const ICON = { medium: CircleAlert, high: AlertTriangle, critical: AlertOctagon, low: null, none: null };

const Place = memo(function Place({ data }: NodeProps<PlaceNode>) {
  const risk = nodeRisk(data.node);
  const Icon = ICON[risk];
  return (
    <div
      style={{ width: NODE_W, height: NODE_H, borderLeftColor: risk === "none" ? "var(--line-strong)" : riskTone(risk) }}
      className={cx(
        "flex items-center gap-1.5 rounded border border-l-4 border-line-strong bg-surface px-2 text-[12px] text-ink transition-opacity",
        data.dim && "opacity-25", data.on && "ring-2 ring-accent",
      )}
    >
      <Handle type="target" position={Position.Left} isConnectable={false} className="!size-0 !min-h-0 !min-w-0 !border-0" />
      <span className="flex-1 truncate">{data.node.label}</span>
      {Icon && <Icon size={13} aria-label={`${risk} impact if lost`} />}
      <Handle type="source" position={Position.Right} isConnectable={false} className="!size-0 !min-h-0 !min-w-0 !border-0" />
    </div>
  );
});
const nodeTypes = { place: Place };

export function NetworkView({ nodes, lanes, selected, onSelect }: { nodes: GraphNode[]; lanes: Lane[]; selected: string | null; onSelect: (id: string | null) => void }) {
  const base = useMemo(() => {
    const used = new Set(lanes.flatMap((l) => [l.source, l.target]));
    return { used, pos: layout(nodes, used), max: Math.max(...lanes.map((l) => l.units), 1) };
  }, [nodes, lanes]);

  const { flowNodes, flowEdges } = useMemo(() => {
    const near = new Set<string>(selected ? [selected] : []);
    if (selected) for (const l of lanes) if (l.source === selected || l.target === selected) near.add(l.source).add(l.target);
    const picked = !!selected && base.used.has(selected);
    const flowNodes: PlaceNode[] = nodes
      .filter((n) => base.pos.has(n.id))
      .map((n) => ({
        id: n.id, type: "place", position: base.pos.get(n.id)!, data: { node: n, dim: picked && !near.has(n.id), on: n.id === selected },
        ariaLabel: `${n.type} ${n.label}, ${nodeRisk(n)} impact if lost`, width: NODE_W, height: NODE_H,
      }));
    const flowEdges: Edge[] = lanes.map((l) => {
      const on = picked && (l.source === selected || l.target === selected);
      return {
        id: l.id, source: l.source, target: l.target, focusable: false,
        style: {
          stroke: on ? "var(--s1)" : "var(--muted-mark)", strokeWidth: 1 + 4 * Math.sqrt(l.units / base.max),
          opacity: picked ? (on ? 0.95 : 0.08) : 0.45, strokeDasharray: l.kind === "transfer" ? "5 4" : undefined,
        },
      };
    });
    return { flowNodes, flowEdges };
  }, [nodes, lanes, base, selected]);

  return (
    <div style={{ height: viewHeight(base.pos) }} data-testid="network">
      <ReactFlow
        nodes={flowNodes}
        edges={flowEdges}
        nodeTypes={nodeTypes}
        fitView
        fitViewOptions={{ padding: 0.03 }}
        minZoom={0.2}
        nodesDraggable={false}
        nodesConnectable={false}
        onNodeClick={(_, n) => onSelect(n.id === selected ? null : n.id)}
        onPaneClick={() => onSelect(null)}
        preventScrolling={false}
        zoomOnScroll={false}
      >
        <Controls showInteractive={false} position="bottom-center" orientation="horizontal" />
      </ReactFlow>
    </div>
  );
}
