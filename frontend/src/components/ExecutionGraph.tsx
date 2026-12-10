import { Background, BackgroundVariant, Controls, Handle, MarkerType, Position, ReactFlow, type Edge, type Node, type NodeProps } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { memo, useMemo } from "react";
import { NODE_LABEL, fmtMs, fmtUsd, statusMeta } from "../lib";
import type { NodeRecord, Trace } from "../types";

interface StepData extends Record<string, unknown> {
  id: string; title: string; sub: string; status: string; duration: number | null; cost: number | null; costKnown: boolean; selected: boolean; round: number;
}
const W = 224, H = 96, LANE = 130;

const Step = memo(({ data }: NodeProps<Node<StepData>>) => {
  const m = statusMeta(data.status);
  return (
    <div className={`gnode ${data.status} ${data.selected ? "sel" : ""}`} style={{ borderLeftColor: m.color }}
      role="button" aria-label={`${data.title}, ${m.label}${data.duration != null ? `, ${fmtMs(data.duration)}` : ""}`}>
      <Handle type="target" position={Position.Left} isConnectable={false} />
      <div className="t"><span>{data.title}{data.round ? <span className="faint"> · round {data.round}</span> : null}</span>
        <span style={{ color: m.color }} title={m.label}>{m.icon}</span></div>
      <div className="muted" style={{ whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }} title={data.sub}>{data.sub || "n/a"}</div>
      <div className="m"><span>{data.duration != null ? fmtMs(data.duration) : m.label}</span>{data.cost != null || data.costKnown ? <span>{fmtUsd(data.cost)}</span> : null}</div>
      <Handle type="source" position={Position.Right} isConnectable={false} />
    </div>
  );
});
const nodeTypes = { step: Step };

const roundOf = (id: string) => { const m = /@e(\d+)$/.exec(id); return m ? Number(m[1]) : 0; };
const baseOf = (id: string) => id.replace(/@e\d+$/, "");

/** Builds the graph from recorded data only: planned nodes (with their dependencies) plus every executed record,
 *  including escalation rounds. Plan nodes with no record are shown as skipped. */
export function buildGraph(t: Trace, selected: string | null): { nodes: Node<StepData>[]; edges: Edge[]; records: Map<string, NodeRecord> } {
  const rec = new Map(t.nodes.map((r) => [r.node_id, r]));
  const nodes: Node<StepData>[] = [], edges: Edge[] = [];
  const mk = (id: string, title: string, sub: string, x: number, y: number, round: number, r?: NodeRecord): Node<StepData> => ({
    id, type: "step", position: { x, y }, draggable: false,
    data: { id, title, sub, status: r?.status ?? "skipped", duration: r?.duration_ms ?? null, cost: r?.estimated_cost_usd ?? null,
      costKnown: !!r?.model_id, selected: selected === id, round },
  });
  const sub = (r?: NodeRecord, purpose?: string) => (r?.model_id ? `${r.provider}:${r.model_id}` : r?.component ?? purpose ?? "");
  const edge = (a: string, b: string, esc = false): Edge => ({
    id: `${a}->${b}`, source: a, target: b, animated: esc, markerEnd: { type: MarkerType.ArrowClosed, color: esc ? "#fbb315" : "#6b6c74" },
    style: { stroke: esc ? "#fbb315" : "#6b6c74", strokeWidth: 1.6, strokeDasharray: esc ? "5 4" : undefined },
  });

  // round 0: estimator then the planned DAG laid out by dependency depth
  const level = new Map<string, number>();
  const plan = t.plan.nodes;
  const lv = (id: string): number => {
    if (level.has(id)) return level.get(id)!;
    const n = plan.find((p) => p.id === id);
    const l = !n || !n.depends_on.length ? 1 : 1 + Math.max(...n.depends_on.map(lv));
    level.set(id, l);
    return l;
  };
  plan.forEach((p) => lv(p.id));
  const est = rec.get("estimate");
  if (est) nodes.push(mk("estimate", NODE_LABEL.estimate, sub(est), 0, 0, 0, est));
  const perLevel = new Map<number, number>();
  for (const p of plan) {
    const l = level.get(p.id)!, row = perLevel.get(l) ?? 0;
    perLevel.set(l, row + 1);
    const r = rec.get(p.id);
    nodes.push(mk(p.id, NODE_LABEL[p.type] ?? p.type, sub(r, p.purpose), l * (W + 44), row * H, 0, r));
    for (const d of p.depends_on) edges.push(edge(d, p.id));
    if (!p.depends_on.length && est) edges.push(edge("estimate", p.id));
  }
  // escalation rounds: drawn in execution order on their own lane, linked from the previous round's evidence check
  const rounds = new Map<number, NodeRecord[]>();
  for (const r of t.nodes) if (roundOf(r.node_id) > 0) rounds.set(roundOf(r.node_id), [...(rounds.get(roundOf(r.node_id)) ?? []), r]);
  const maxRows = Math.max(1, ...[...perLevel.values()]);
  [...rounds.keys()].sort().forEach((k) => {
    const rs = rounds.get(k)!;
    const y = maxRows * H + 30 + (k - 1) * LANE;
    rs.forEach((r, i) => {
      nodes.push(mk(r.node_id, NODE_LABEL[r.node_type] ?? r.node_type, sub(r), (i + 1) * (W + 44), y, k, r));
      if (i) edges.push(edge(rs[i - 1].node_id, r.node_id));
    });
    const prevEval = k === 1 ? "evaluate" : `evaluate@e${k - 1}`;
    if (rs.length && nodes.some((n) => n.id === prevEval)) edges.push(edge(prevEval, rs[0].node_id, true));
  });
  void baseOf;
  return { nodes, edges, records: rec };
}

export function ExecutionGraph({ trace, selected, onSelect }: { trace: Trace; selected: string | null; onSelect: (id: string) => void }) {
  const g = useMemo(() => buildGraph(trace, selected), [trace, selected]);
  const hasRounds = g.nodes.some((n) => n.data.round > 0);
  return (
    <div>
      <div className="flow" role="figure" aria-label="Execution graph" style={{ height: Math.min(520, 190 + (Math.max(...g.nodes.map((n) => n.position.y)) / 1) * 0.9 + 40) }}>
        <ReactFlow nodes={g.nodes} edges={g.edges} nodeTypes={nodeTypes} fitView fitViewOptions={{ padding: 0.18 }} minZoom={0.3} maxZoom={1.4}
          nodesDraggable={false} nodesConnectable={false} elementsSelectable onNodeClick={(_, n) => onSelect(n.id)} proOptions={{ hideAttribution: false }}>
          <Background variant={BackgroundVariant.Dots} gap={22} size={1} color="#26272b" />
          <Controls showInteractive={false} position="top-right" />
        </ReactFlow>
      </div>
      <div className="row small muted" style={{ marginTop: 8, gap: 14 }}>
        {(["completed", "failed", "skipped", "escalated"] as const).map((s) => <span key={s} style={{ color: statusMeta(s).color }}>{statusMeta(s).icon} {statusMeta(s).label}</span>)}
        {hasRounds && <span>Amber dashed edge = escalation; rounds are drawn in execution order.</span>}
      </div>
    </div>
  );
}
