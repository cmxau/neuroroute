import { Empty, ErrorBox, Loading, Meter, PageHead, RouteChip, Stat, StatusChip } from "../components/ui";
import { ChartCard, HBars, Trend } from "../components/charts";
import { SCENARIOS } from "../scenarios";
import { POLICY_META, fmtMs, fmtPct, fmtUsd, go, routeMeta, useFetch } from "../lib";
import type { Analytics, EvalReport, Health, MetricsSummary, TraceSummary } from "../types";

export default function Overview() {
  const m = useFetch<MetricsSummary>("/api/v1/metrics/summary", 10000);
  const a = useFetch<Analytics>("/api/v1/analytics", 10000);
  const h = useFetch<Health>("/health", 10000);
  const ev = useFetch<EvalReport>("/api/v1/evaluations/report");
  const recent = useFetch<TraceSummary[]>("/api/v1/traces?limit=6", 10000);

  if (m.loading && !m.data) return <><PageHead title="Overview" /><Loading rows={4} /></>;
  if (m.error && !m.data) return <><PageHead title="Overview" /><ErrorBox error={m.error} onRetry={m.reload} /></>;
  const s = m.data!, empty = s.total_requests === 0;
  const test = ev.data?.splits.test, ad = test?.adaptive, ff = test?.fixed_full, fs = test?.fixed_small;
  const done = s.by_status.completed ?? 0;

  return (
    <>
      <PageHead title="Overview" sub="Live system health from recorded requests, and the held-out benchmark result behind the adaptive design.">
        <button className="btn primary" onClick={() => go("playground")}>Open Playground</button>
      </PageHead>

      {ad && ff && fs && (
        <section className="card" style={{ marginBottom: 14, background: "linear-gradient(135deg, rgba(51,140,237,.10), transparent 60%), var(--surface)" }}>
          <header><div><h2>Benchmark headline · held-out test split</h2><div className="muted small">Dataset {ev.data!.config.dataset_version}, n={ad.n} per policy, real providers. Quality, latency and cost are shown together.</div></div>
            <button className="btn sm" onClick={() => go("evaluations")}>Full results →</button></header>
          <div className="grid g4">
            <Stat k="Task success" v={<>{fmtPct(ad.success_rate)} <span className="faint small" style={{ fontWeight: 400 }}>vs {fmtPct(ff.success_rate)} full</span></>} s={`fixed_small ${fmtPct(fs.success_rate)}`} />
            <Stat k="Cost per request" v={fmtUsd(ad.cost_mean_usd)} s={`${Math.round((1 - ad.cost_mean_usd! / ff.cost_mean_usd!) * 100)}% below fixed_full (${fmtUsd(ff.cost_mean_usd)})`} />
            <Stat k="Mean latency" v={fmtMs(ad.latency_mean_ms)} s={`${Math.round((1 - ad.latency_mean_ms! / ff.latency_mean_ms!) * 100)}% below fixed_full (${fmtMs(ff.latency_mean_ms)})`} />
            <Stat k="Pre-registered claim" v={ev.data!.claim.every((c) => c.ok) ? <span style={{ color: "var(--good)" }}>✓ holds</span> : <span style={{ color: "var(--warning)" }}>▲ partly</span>} s={`${ev.data!.claim.filter((c) => c.ok).length}/${ev.data!.claim.length} checks, tolerance ${ev.data!.config.tolerance}`} />
          </div>
          <div className="small faint" style={{ marginTop: 10 }}>Small sample (one case = {fmtPct(1 / ad.n)}); success is saturated for every policy, so this benchmark separates cost and latency rather than answer quality.</div>
        </section>
      )}

      <div className="grid g6" style={{ marginBottom: 14 }}>
        <Stat k="Live requests" v={s.total_requests} s={empty ? "none yet" : `${done} completed`} />
        <Stat k="Success rate" v={empty ? "n/a" : fmtPct(done / s.total_requests, 0)} s={empty ? undefined : `${s.by_status.stopped ?? 0} stopped · ${s.by_status.failed ?? 0} failed`} />
        <Stat k="Latency p50" v={fmtMs(s.latency_ms_p50)} s={s.latency_ms_p95 != null ? `p95 ${fmtMs(s.latency_ms_p95)}` : "p95 needs ≥20 requests"} />
        <Stat k="Est. spend" v={fmtUsd(s.estimated_cost_usd)} s={h.data ? `cap $${h.data.spend.cap_usd.toFixed(2)}` : undefined} />
        <Stat k="Escalation rate" v={fmtPct(s.escalation_rate, 0)} s="requests that took extra rounds" />
        <Stat k="Cache hits" v={a.data?.cache_hits ?? 0} s="semantic cache" />
      </div>

      {h.data && (
        <section className="card" style={{ marginBottom: 14 }}>
          <div className="row spread small"><span><b>Lifetime spend</b> (benchmarks + live) · cap enforced before every paid call</span><span className="tnum">${h.data.spend.spent_usd.toFixed(4)} / ${h.data.spend.cap_usd.toFixed(2)}</span></div>
          <div style={{ marginTop: 8 }}><Meter value={h.data.spend.spent_usd / h.data.spend.cap_usd} label="Spend against cap" color={h.data.spend.spent_usd / h.data.spend.cap_usd > 0.8 ? "var(--warning)" : "var(--accent)"} /></div>
        </section>
      )}

      {empty ? (
        <section className="card"><Empty icon="⚡" title="No live requests yet">
          <span>Run a demo scenario to populate route distribution, latency and cost.</span>
          <div className="row" style={{ justifyContent: "center" }}>{SCENARIOS.slice(0, 4).map((x) => <button key={x.id} className="btn" onClick={() => go(`playground?scenario=${x.id}`)}>{x.title}</button>)}</div>
        </Empty></section>
      ) : (
        <div className="grid g2">
          <ChartCard title="Route distribution" sub="requests per route">
            <HBars data={Object.entries(s.by_route).sort((x, y) => y[1] - x[1]).map(([r, n]) => ({ name: routeMeta(r).label, value: n, color: routeMeta(r).color }))} fmt={(v) => String(v)} />
          </ChartCard>
          <ChartCard title="Latency, last requests" sub="end-to-end ms per request">
            <Trend data={(a.data?.series ?? []).map((p, i) => ({ i, latency: p.latency_ms }))} dataKey="latency" fmt={(v) => fmtMs(v)} />
          </ChartCard>
        </div>
      )}

      {(recent.data?.length ?? 0) > 0 && (
        <section className="card" style={{ marginTop: 14 }}>
          <header><h2>Recent requests</h2><button className="btn sm" onClick={() => go("traces")}>All traces →</button></header>
          <div className="scroll-x"><table className="tbl"><tbody>{recent.data!.map((r) => (
            <tr key={r.request_id} className="click" onClick={() => go(`traces/${r.request_id}`)}>
              <td style={{ maxWidth: 360, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{r.message_preview ?? r.request_id}</td>
              <td><RouteChip route={r.route} /></td><td><StatusChip status={r.status} /></td>
              <td className="num">{fmtMs(r.latency_ms)}</td><td className="num">{fmtUsd(r.cost_usd)}</td></tr>))}</tbody></table></div>
        </section>
      )}
      {ev.data && !ad && <div className="small faint" style={{ marginTop: 12 }}>Policies available: {Object.keys(POLICY_META).join(", ")}. Run the benchmark to populate results.</div>}
    </>
  );
}
