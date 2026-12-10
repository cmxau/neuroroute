import { ChartCard, Columns, HBars, Trend } from "../components/charts";
import { Empty, ErrorBox, Loading, PageHead, Stat } from "../components/ui";
import { NODE_LABEL, fmtMs, fmtNum, fmtPct, fmtUsd, go, routeMeta, termLabel, useFetch } from "../lib";
import type { Analytics as A } from "../types";

export default function Analytics() {
  const { data: a, error, loading, reload } = useFetch<A>("/api/v1/analytics", 10000);
  if (loading && !a) return <><PageHead title="Routing analytics" /><Loading rows={4} /></>;
  if (error && !a) return <><PageHead title="Routing analytics" /><ErrorBox error={error} onRetry={reload} /></>;
  if (!a || a.total === 0) return (
    <><PageHead title="Routing analytics" sub="How requests were routed, how long each step took, and where money went." />
      <section className="card"><Empty icon="▤" title="No routed requests yet"><span>Analytics are computed only from recorded traces. Run a few requests first.</span>
        <button className="btn primary" onClick={() => go("playground")}>Open Playground</button></Empty></section></>
  );
  const unknownCost = a.by_model.reduce((n, m) => n + m.unknown_cost_calls, 0);
  return (
    <>
      <PageHead title="Routing analytics" sub={`Derived from ${a.total} recorded requests. Nothing here is simulated.`} />
      <div className="grid g4" style={{ marginBottom: 14 }}>
        <Stat k="Used retrieval" v={a.retrieval_requests} s={`${fmtPct(a.retrieval_requests / a.total, 0)} of requests`} />
        <Stat k="Used a tool" v={a.tool_requests} s={`${fmtPct(a.tool_requests / a.total, 0)} of requests`} />
        <Stat k="Cache hits" v={a.cache_hits} s={`${fmtPct(a.cache_hits / a.total, 0)} of requests`} />
        <Stat k="Calls with unknown cost" v={unknownCost} s="shown as unknown, never as $0" />
      </div>

      <section className="card" style={{ marginBottom: 14 }}>
        <header><h2>By route</h2><span className="muted small">which pathway the planner chose, and what it cost</span></header>
        <div className="scroll-x"><table className="tbl">
          <thead><tr><th>Route</th><th className="num">Requests</th><th className="num">Completed</th><th className="num">Mean latency</th><th className="num">P50</th><th className="num">Mean cost</th><th className="num">Mean confidence</th><th className="num">Escalated</th></tr></thead>
          <tbody>{a.by_route.map((r) => (
            <tr key={r.route}><td><span className="chip"><i style={{ background: routeMeta(r.route).color }} />{routeMeta(r.route).label}</span></td>
              <td className="num">{r.count}</td><td className="num">{fmtPct(r.success_rate, 0)}</td><td className="num">{fmtMs(r.latency_mean_ms)}</td><td className="num">{fmtMs(r.latency_p50_ms)}</td>
              <td className="num">{fmtUsd(r.cost_mean_usd)}</td><td className="num">{r.confidence_mean != null ? r.confidence_mean.toFixed(2) : "n/a"}</td><td className="num">{fmtPct(r.escalation_rate, 0)}</td></tr>))}</tbody>
        </table></div>
      </section>

      <div className="grid g2">
        <ChartCard title="Route distribution" sub="requests per route"><HBars data={a.by_route.map((r) => ({ name: routeMeta(r.route).label, value: r.count, color: routeMeta(r.route).color }))} fmt={String} /></ChartCard>
        <ChartCard title="Confidence distribution" sub="requests per confidence band"><Columns data={a.confidence_bins.map((b) => ({ name: `${b.lo.toFixed(1)}–${b.hi.toFixed(1)}`, value: b.count }))} /></ChartCard>
        <ChartCard title="Mean step duration" sub="by node type (ms): where latency goes"><HBars data={a.by_node_type.filter((n) => n.duration_mean_ms != null).sort((x, y) => y.duration_mean_ms! - x.duration_mean_ms!).map((n) => ({ name: NODE_LABEL[n.node_type] ?? n.node_type, value: Math.round(n.duration_mean_ms!), color: "var(--s1)" }))} fmt={(v) => fmtMs(v)} /></ChartCard>
        <ChartCard title="Why requests stopped" sub="termination reasons"><HBars data={Object.entries(a.terminations).sort((x, y) => y[1] - x[1]).map(([k, v]) => ({ name: termLabel(k), value: v, color: k === "threshold_met" ? "var(--s6)" : "var(--serious)" }))} fmt={String} /></ChartCard>
        <ChartCard title="Latency over requests" sub="end-to-end, oldest to newest"><Trend data={a.series.map((p, i) => ({ i, latency: p.latency_ms }))} dataKey="latency" fmt={(v) => fmtMs(v)} /></ChartCard>
        <ChartCard title="Estimated cost over requests" sub="USD per request; gaps are unknown cost"><Trend data={a.series.map((p, i) => ({ i, cost: p.cost_usd }))} dataKey="cost" color="var(--s4)" fmt={(v) => fmtUsd(v)} /></ChartCard>
      </div>

      <section className="card" style={{ marginTop: 14 }}>
        <header><h2>Model usage</h2><span className="muted small">provider-reported tokens only</span></header>
        <div className="scroll-x"><table className="tbl">
          <thead><tr><th>Model</th><th className="num">Calls</th><th className="num">Tokens</th><th className="num">Est. cost</th><th className="num">Mean duration</th></tr></thead>
          <tbody>{a.by_model.map((m) => (
            <tr key={m.model}><td className="mono">{m.model}</td><td className="num">{m.calls}</td><td className="num">{fmtNum(m.tokens)}</td>
              <td className="num">{fmtUsd(m.cost_usd)}{m.unknown_cost_calls ? <span className="faint"> (+{m.unknown_cost_calls} unknown)</span> : null}</td><td className="num">{fmtMs(m.duration_mean_ms)}</td></tr>))}</tbody>
        </table></div>
      </section>
    </>
  );
}
