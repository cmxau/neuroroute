import { useEffect, useState } from "react";
import { ChartCard, Frontier, HBars } from "../components/charts";
import { Empty, ErrorBox, Loading, Meter, PageHead, Spinner } from "../components/ui";
import { POLICY_META, POLICY_ORDER, api, fmtMs, fmtPct, fmtUsd, useFetch } from "../lib";
import type { EvalReport, EvalRun, Paired, PairedMetric, PolicyAgg, Split } from "../types";

const SPLITS: { id: Split; label: string }[] = [
  { id: "pub", label: "Public slice" }, { id: "test2", label: "Held-out test v2" }, { id: "test", label: "Held-out test v1" },
  { id: "dev2", label: "Dev v2 (tuning)" }, { id: "dev", label: "Dev v1 (tuning)" },
];
const METRICS: { label: string; f: (a: PolicyAgg) => string }[] = [
  { label: "Task success", f: (a) => fmtPct(a.success_rate) },
  { label: "Success, 95% interval", f: (a) => (a.success_ci ? `${fmtPct(a.success_ci[1], 0)} – ${fmtPct(a.success_ci[2], 0)}` : "n/a") },
  { label: "Groundedness (rag + synthesis)", f: (a) => fmtPct(a.groundedness) },
  { label: "Route accuracy", f: (a) => fmtPct(a.route_accuracy) },
  { label: "Mean latency", f: (a) => fmtMs(a.latency_mean_ms) },
  { label: "Latency, 95% interval", f: (a) => (a.latency_ci ? `${fmtMs(a.latency_ci[1])} – ${fmtMs(a.latency_ci[2])}` : "n/a") },
  { label: "P95 latency", f: (a) => (a.latency_p95_ms == null ? "n/a" : fmtMs(a.latency_p95_ms)) },
  { label: "Mean cost / request", f: (a) => fmtUsd(a.cost_mean_usd) },
  { label: "Mean tokens", f: (a) => Math.round(a.tokens_mean).toString() },
  { label: "Model calls", f: (a) => a.model_calls_mean.toFixed(2) },
  { label: "Escalation rate", f: (a) => fmtPct(a.escalation_rate, 0) },
  { label: "Confidence AUC (0.5 = none)", f: (a) => (a.conf_auc == null ? "n/a" : a.conf_auc.toFixed(2)) },
  { label: "Error rate", f: (a) => fmtPct(a.error_rate, 0) },
];
const pm = (m: PairedMetric | undefined, f: (v: number) => string) => (m ? `${f(m.diff)}  [${f(m.lo)}, ${f(m.hi)}]` : "n/a");
const sgn = (f: (v: number) => string) => (v: number) => (v > 0 ? "+" : v < 0 ? "−" : "") + f(Math.abs(v));

export default function Evaluations() {
  const { data: r, error, loading, reload } = useFetch<EvalReport>("/api/v1/evaluations/report");
  const [split, setSplit] = useState<Split>("pub");
  const [failPolicy, setFailPolicy] = useState("adaptive");
  const [est, setEst] = useState<Record<string, number> | null>(null);
  const [busy, setBusy] = useState(false);
  const [runErr, setRunErr] = useState<string | null>(null);
  const [pols, setPols] = useState<string[]>(["adaptive"]);
  const [repeats, setRepeats] = useState(1);
  const [run, setRun] = useState<EvalRun | null>(null);

  useEffect(() => {  // poll an in-flight background run
    if (!run || run.status !== "running") return;
    const t = setInterval(async () => {
      try { const s = await api.get<EvalRun>(`/api/v1/evaluations/runs/${run.run_id}`); setRun(s); if (s.status !== "running") reload(); }
      catch (e) { setRunErr((e as Error).message); setRun(null); }
    }, 2000);
    return () => clearInterval(t);
  }, [run, reload]);

  if (loading && !r) return <><PageHead title="Evaluations" /><Loading rows={4} /></>;
  if (error && !r) return <><PageHead title="Evaluations" /><ErrorBox error={error} onRetry={reload} /></>;
  if (!r) return null;
  const data = r.splits[split], present = POLICY_ORDER.filter((p) => data[p]);
  const cats = Object.keys(r.categories).filter((c) => r.categories[c][split] > 0);
  const claim = split === "test" ? r.claim : split === "test2" ? r.claim_v2 : split === "pub" ? r.claim_v3 : [];
  const reg = split === "pub" ? { on: r.config.v3.registered_on, text: r.config.v3.success_claim, tol: `non-inferiority margin ${r.config.v3.noninferiority_margin}` } : split === "test2" ? { on: r.config.v2.registered_on, text: r.config.v2.success_claim, tol: `non-inferiority margin ${r.config.v2.noninferiority_margin}` } : { on: r.config.registered_on, text: r.config.success_claim, tol: `tolerance ${r.config.tolerance}` };
  const pairs = r.paired[split] ?? {};
  const first = data[present[0]];

  const bars = (key: "success_rate" | "latency_mean_ms" | "cost_mean_usd") =>
    present.map((p) => ({ name: POLICY_META[p].label, value: (data[p][key] as number) ?? 0, color: POLICY_META[p].color }));

  const call = async (confirm: boolean) => {
    setBusy(true); setRunErr(null);
    try {
      const res = await api.post<Record<string, number | boolean | string>>("/api/v1/evaluations/run", { split, policies: pols, runs: repeats, confirm });
      setEst(res as Record<string, number>);
      if (confirm && res.run_id) setRun({ run_id: String(res.run_id), status: "running", done: 0, total: Number(res.pending_runs), split, error: null });
    } catch (e) { setRunErr((e as Error).message); } finally { setBusy(false); }
  };

  return (
    <>
      <PageHead title="Evaluations" sub="Fixed baselines and ablations against the adaptive system. Quality is always shown next to latency and cost, with uncertainty.">
        <div className="seg" role="tablist" aria-label="Dataset split">
          {SPLITS.map((s) => <button key={s.id} role="tab" aria-selected={split === s.id} className={split === s.id ? "on" : ""} onClick={() => setSplit(s.id)}>{s.label}</button>)}
        </div>
      </PageHead>

      {!present.length ? <section className="card"><Empty icon="✓" title={`No ${split} results yet`}>Run the benchmark below or with <code>python -m neuroroute.bench</code>.</Empty></section> : (
        <>
          {claim.length > 0 && (
            <section className="card" style={{ marginBottom: 14 }}>
              <header><div><h2>Pre-registered success claim</h2><div className="muted small">Registered {reg.on}, before the first run of this split. {reg.tol}.</div></div>
                <span className="chip" style={{ color: claim.every((c) => c.ok) ? "var(--good)" : "var(--warning)", borderColor: "currentColor" }}>{claim.every((c) => c.ok) ? "✓ holds" : `▲ ${claim.filter((c) => c.ok).length}/${claim.length} hold`}</span></header>
              <div className="stack" style={{ gap: 6 }}>{claim.map((c) => (
                <div key={c.text} className="row spread"><span><b style={{ color: c.ok ? "var(--good)" : "var(--critical)" }}>{c.ok ? "✓" : "✕"}</b> {c.text}</span><span className="muted tnum small">{c.detail}</span></div>))}</div>
              <div className="small faint" style={{ marginTop: 10 }}>{reg.text}</div>
            </section>
          )}

          <section className="card" style={{ marginBottom: 14 }}>
            <header><h2>Policy comparison · {SPLITS.find((s) => s.id === split)!.label}</h2><span className="muted small">{first.n} requests per policy ({first.repeats > 1 ? `${first.n / first.repeats} cases × ${first.repeats} repeats` : "1 run per case"})</span></header>
            <div className="scroll-x"><table className="tbl">
              <thead><tr><th>Metric</th>{present.map((p) => <th key={p} className="num"><span className="chip" title={POLICY_META[p].blurb}><i style={{ background: POLICY_META[p].color }} />{POLICY_META[p].label}</span></th>)}</tr></thead>
              <tbody>{METRICS.map((m) => <tr key={m.label}><td className="muted">{m.label}</td>{present.map((p) => <td key={p} className="num">{m.f(data[p])}</td>)}</tr>)}</tbody>
            </table></div>
          </section>

          {([["adaptive_x", r.paired_x?.[split] ?? {}], ["adaptive", pairs]] as [string, Paired][]).filter(([pol, ps]) => data[pol] && Object.keys(ps).length > 0).map(([pol, ps]) => (
            <section key={pol} className="card" style={{ marginBottom: 14 }}>
              <header><div><h2>{POLICY_META[pol].label} vs each baseline (paired)</h2><div className="muted small">difference per case, {pol} minus baseline, 95% bootstrap interval over cases. An interval that spans 0 is not a measured difference.</div></div></header>
              <div className="scroll-x"><table className="tbl">
                <thead><tr><th>Baseline</th><th className="num">Success</th><th className="num">Cost / request</th><th className="num">Latency</th></tr></thead>
                <tbody>{Object.entries(ps).map(([b, p]) => (
                  <tr key={b}><td><span className="chip"><i style={{ background: POLICY_META[b].color }} />{POLICY_META[b].label}</span></td>
                    <td className="num">{pm(p?.success, sgn((v) => (v * 100).toFixed(1) + " pt"))}</td>
                    <td className="num">{pm(p?.cost, sgn((v) => "$" + v.toFixed(5)))}</td>
                    <td className="num">{pm(p?.latency, sgn((v) => fmtMs(v)))}</td></tr>))}</tbody>
              </table></div>
              <div className="small faint" style={{ marginTop: 8 }}>Negative cost and latency differences favour {pol}; positive success differences favour {pol}.</div>
            </section>))}

          <div className="grid g3">
            <ChartCard title="Task success" sub="higher is better"><HBars data={bars("success_rate")} fmt={(v) => fmtPct(v)} domain={[0, 1]} /></ChartCard>
            <ChartCard title="Mean latency" sub="lower is better"><HBars data={bars("latency_mean_ms")} fmt={(v) => fmtMs(v)} /></ChartCard>
            <ChartCard title="Mean cost / request" sub="lower is better"><HBars data={bars("cost_mean_usd")} fmt={(v) => fmtUsd(v)} /></ChartCard>
          </div>

          {r.controls?.[split]?.adaptive && (() => { const c = r.controls[split].adaptive, d = c.adaptive_minus_random; return (
            <section className="card" style={{ marginTop: 14 }}>
              <header><div><h2>Is routing better than chance?</h2><div className="muted small">Offline controls from the recorded fixed-pipeline outcomes: no extra API calls.</div></div></header>
              <div className="grid g2">
                <Frontier points={present.filter((p) => ["adaptive", "adaptive_x", "fixed_small", "fixed_full", "cascade_only"].includes(p)).filter((p) => data[p].cost_mean_usd != null).map((p) => ({ name: POLICY_META[p].label, cost: data[p].cost_mean_usd as number, success: data[p].success_rate, color: POLICY_META[p].color }))}
                  curve={c.curve} oracle={{ cost: c.oracle_cost, success: c.oracle_success }} fmtCost={(v) => fmtUsd(v)} />
                <div className="stack" style={{ gap: 8 }}>
                  <div><b>Cost-matched random router</b><div className="muted small">Sends {fmtPct(c.strong_share, 0)} of requests to the strong pipeline at random, so it costs the same as adaptive ({fmtUsd(c.random_cost)}).</div>
                    <div className="tnum">success {fmtPct(c.random_success)} vs adaptive {fmtPct(data.adaptive.success_rate)}</div></div>
                  {d && <div className="tnum">adaptive − random: {(d.diff * 100 >= 0 ? "+" : "−") + Math.abs(d.diff * 100).toFixed(1)} pt <span className="muted">[{(d.lo * 100).toFixed(1)}, {(d.hi * 100).toFixed(1)}]</span>
                    <div className="small muted">{d.lo > 0 ? "interval excludes 0: routing beats chance" : "interval includes 0: better than chance in this sample, not distinguishable from it"}</div></div>}
                  <div><b>Oracle</b><div className="muted small">Picks the cheaper correct fixed pipeline per case; an upper bound, not achievable.</div>
                    <div className="tnum">success {fmtPct(c.oracle_success)} at {fmtUsd(c.oracle_cost)}</div></div>
                  <div className="small faint">Dashed line: random routing between fixed_small and fixed_full. Diamond: oracle.</div>
                </div>
              </div>
            </section>); })()}

          <section className="card" style={{ marginTop: 14 }}>
            <header><h2>Success by category</h2><span className="muted small">cases per category: {cats.map((c) => `${c} ${r.categories[c][split]}`).join(" · ")}</span></header>
            <div className="scroll-x"><div className="heat" style={{ gridTemplateColumns: `130px repeat(${present.length}, minmax(70px, 1fr))`, minWidth: 640 }}>
              <div />{present.map((p) => <div key={p} className="small muted" style={{ textAlign: "center" }}>{POLICY_META[p].label}</div>)}
              {cats.map((c) => (<div key={c} style={{ display: "contents" }}>
                <div className="small" style={{ alignSelf: "center" }}>{c}</div>
                {present.map((p) => { const v = data[p].by_category[c]?.success; return (
                  <div key={p + c} className="c" style={{ background: v == null ? "transparent" : `rgba(51,140,237,${0.1 + 0.8 * v})`, color: "#fff" }} title={`${p} · ${c}`}>{v == null ? "–" : fmtPct(v, 0)}</div>); })}
              </div>))}
            </div></div>
          </section>
        </>
      )}

      <section className="card" style={{ marginTop: 14 }}>
        <header><h2>Methodology and honest limits</h2></header>
        <ul className="muted" style={{ margin: 0, paddingLeft: 18, display: "grid", gap: 5 }}>
          <li>Synthetic, hand-authored cases; deterministic rubrics (keyword groups, exact numbers), no LLM judge. No message appears in more than one split.</li>
          <li><b>v1</b> (80 cases) is easy and saturated: one case is 2.5 points. <b>v2</b> (80 harder cases: paraphrase, multi-hop, conflicting or injected sources, false premises, long irrelevant context, ambiguity, safety) was written after v1 was run; its test split has 2 repeats per case and intervals are bootstrapped over cases.</li>
          <li><b>Public slice</b> (50 GSM8K test problems and 50 SQuAD v1.1 dev questions): a sanity check outside the lesson domain, not a leaderboard comparison. GSM8K scores the final number; SQuAD accepts answers containing at least 80% of the gold answer's words. A 20-case dev sample from the train files exposed four defects (calculator mis-trigger on word problems, an estimator token limit, a strawman-prone baseline prompt, a too-strict QA rubric), all fixed before the public split ran once.</li>
          <li>Tuning (thresholds, learned route priors, calibrator) used the dev splits only and was frozen before each test split ran; each test split was run once.</li>
          <li>Discarded or corrected before any test run: an early fixed-baseline run whose prompt refused general questions; a subscript-formula rubric (v1) and two over-narrow rubrics (v2). All logged under <code>evals/results/superseded/</code>.</li>
          <li>Semantic cache is disabled in every benchmark run. Lifetime spend so far: <b>{fmtUsd(r.spend_usd)}</b>.</li>
        </ul>
      </section>

      <section className="card" style={{ marginTop: 14 }}>
        <header><h2>Failed cases</h2>
          <select style={{ width: "auto" }} value={failPolicy} onChange={(e) => setFailPolicy(e.target.value)} aria-label="Policy">{POLICY_ORDER.map((p) => <option key={p}>{p}</option>)}</select></header>
        {(() => { const f = r.failures.filter((x) => x.policy === failPolicy && x.split === split);
          return !f.length ? <div className="muted">No failed cases for {failPolicy} on this split.</div> :
            <div className="stack" style={{ gap: 8 }}>{f.map((x) => (
              <details key={x.case_id + x.answer} className="callout"><summary>{x.case_id} <span className="faint">· {x.message.slice(0, 90)}</span></summary>
                <div className="small"><div className="muted">Question</div>{x.message.slice(-400)}<div className="muted" style={{ marginTop: 6 }}>Answer ({x.term})</div>{x.answer || "(no answer)"}</div></details>))}</div>; })()}
      </section>

      <section className="card" style={{ marginTop: 14 }}>
        <header><h2>Run benchmark</h2><span className="muted small">Real providers; estimate first. Completed runs are skipped. Runs in the background.</span></header>
        <div className="row">{POLICY_ORDER.map((p) => (
          <label key={p} className="chip" style={{ cursor: "pointer" }}><input type="checkbox" checked={pols.includes(p)} onChange={(e) => setPols(e.target.checked ? [...pols, p] : pols.filter((x) => x !== p))} />{POLICY_META[p].label}</label>))}
          <label className="chip">repeats <select style={{ width: "auto", padding: "0 4px" }} value={repeats} onChange={(e) => setRepeats(Number(e.target.value))} aria-label="Repeats">{[1, 2, 3].map((n) => <option key={n}>{n}</option>)}</select></label></div>
        <div className="row" style={{ marginTop: 12 }}>
          <button className="btn" disabled={busy || !pols.length || run?.status === "running"} onClick={() => void call(false)}>{busy ? <Spinner /> : null} Estimate cost ({split})</button>
          <button className="btn primary" disabled={busy || !est || !est.pending_runs || run?.status === "running"} onClick={() => { if (window.confirm(`Run ${est?.pending_runs} requests against real providers (about $${est?.estimated_cost_usd})?`)) void call(true); }}>Run {est?.pending_runs ?? ""} requests</button>
        </div>
        {est && <div className="callout" style={{ marginTop: 12 }}><b>{est.pending_runs}</b> pending runs · estimated <b>${est.estimated_cost_usd}</b> · spent ${est.spent_usd} of ${est.cap_usd} cap{est.pending_runs === 0 ? ". Everything selected is already complete." : ""}</div>}
        {run && (
          <div style={{ marginTop: 12 }} role="status" aria-live="polite">
            <div className="row spread small"><span>{run.status === "running" ? <><Spinner /> Running {run.split}…</> : run.status === "finished" ? "✓ Finished" : "✕ Failed"} {run.done} / {run.total}</span>{run.spent_usd != null && <span className="tnum muted">lifetime spend ${run.spent_usd.toFixed(4)}</span>}</div>
            <div style={{ marginTop: 6 }}><Meter value={run.total ? run.done / run.total : 0} label="Benchmark progress" color={run.status === "failed" ? "var(--critical)" : undefined} /></div>
            {run.error && <div style={{ marginTop: 8 }}><ErrorBox error={run.error} /></div>}
          </div>
        )}
        {runErr && <div style={{ marginTop: 12 }}><ErrorBox error={runErr} /></div>}
      </section>
    </>
  );
}
