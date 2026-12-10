import { useState } from "react";
import { ErrorBox, Loading, Meter, ModeBadge, PageHead } from "../components/ui";
import { api, fmtUsd, useFetch } from "../lib";
import type { CacheStatus, Health, PolicyDoc } from "../types";

const HAND = { easy: 0.6, moderate: 0.7, high_risk: 0.8 } as const;

export default function Settings() {
  const h = useFetch<Health>("/health", 15000);
  const p = useFetch<PolicyDoc>("/api/v1/policy");
  const c = useFetch<CacheStatus>("/api/v1/cache");
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const act = async (fn: () => Promise<unknown>, ok: string) => {
    setBusy(true); setErr(null); setMsg(null);
    try { await fn(); setMsg(ok); p.reload(); c.reload(); } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };
  if (h.loading && !h.data) return <><PageHead title="Settings & providers" /><Loading rows={3} /></>;
  if (h.error && !h.data) return <><PageHead title="Settings & providers" /><ErrorBox error={h.error} onRetry={h.reload} /></>;
  const s = h.data!, pol = p.data, cal = pol?.calibration;

  return (
    <>
      <PageHead title="Settings & providers" sub="Which models serve requests, what the active routing policy is, and the guardrails around spend." />
      {msg && <div className="callout" style={{ marginBottom: 12 }} role="status">{msg}</div>}
      {err && <div style={{ marginBottom: 12 }}><ErrorBox error={err} /></div>}

      <section className="card" style={{ marginBottom: 14 }}>
        <header><h2>Access token</h2><span className="muted small">only needed when the server sets NEUROROUTE_API_TOKEN</span></header>
        <div className="row"><input className="input" type="password" autoComplete="off" placeholder="Bearer token (kept in this tab only)" defaultValue={sessionStorage.getItem("nr_token") ?? ""}
          onChange={(e) => { if (e.target.value) sessionStorage.setItem("nr_token", e.target.value); else sessionStorage.removeItem("nr_token"); }} aria-label="API access token" /></div>
      </section>

      <section className="card" style={{ marginBottom: 14 }}>
        <header><h2>Models</h2><ModeBadge mode={s.mode} readOnly={s.read_only} /></header>
        <div className="scroll-x"><table className="tbl">
          <thead><tr><th>Role</th><th>Provider</th><th>Model</th><th>Credentials</th><th className="num">In / 1M tok</th><th className="num">Out / 1M tok</th></tr></thead>
          <tbody>{s.models.map((m) => (
            <tr key={m.role}><td><b>{m.role}</b></td><td>{m.provider}</td><td className="mono">{m.model_id}</td>
              <td>{m.configured ? <span style={{ color: "var(--good)" }}>✓ configured</span> : <span style={{ color: "var(--critical)" }}>✕ missing</span>}</td>
              <td className="num">{m.price_in_per_m != null ? `$${m.price_in_per_m}` : "unknown"}</td><td className="num">{m.price_out_per_m != null ? `$${m.price_out_per_m}` : "unknown"}</td></tr>))}</tbody>
        </table></div>
        <div className="small faint" style={{ marginTop: 8 }}>{s.note}. Prices are operator-entered, not fetched; a model with no price reports cost as unknown, never as $0. Provider failures fail over to the configured fallback models.</div>
      </section>

      <div className="grid g2">
        <section className="card">
          <header><h2>Spend guard</h2></header>
          <div className="row spread small"><span>Lifetime estimated spend</span><span className="tnum"><b>{fmtUsd(s.spend.spent_usd)}</b> / ${s.spend.cap_usd.toFixed(2)}</span></div>
          <div style={{ margin: "8px 0" }}><Meter value={s.spend.spent_usd / s.spend.cap_usd} label="Spend" color={s.spend.spent_usd / s.spend.cap_usd > 0.8 ? "var(--warning)" : "var(--accent)"} /></div>
          <div className="small muted">The cap is checked before every paid call and persists across restarts. When it is reached, requests stop with <code>spend_cap</code> instead of calling a model.</div>
        </section>

        <section className="card">
          <header><h2>Semantic cache</h2>{c.data && <div className="seg" role="group" aria-label="Semantic cache"><button className={c.data.enabled ? "on" : ""} disabled={busy} onClick={() => void act(() => api.post("/api/v1/cache", { enabled: true }), "Semantic cache enabled.")}>On</button><button className={!c.data.enabled ? "on" : ""} disabled={busy} onClick={() => void act(() => api.post("/api/v1/cache", { enabled: false }), "Semantic cache disabled.")}>Off</button></div>}</header>
          {c.data && <dl className="kv small"><dt>State</dt><dd>{c.data.enabled ? "enabled" : "disabled (default)"}</dd><dt>Similarity threshold</dt><dd>{c.data.threshold}</dd><dt>Entries / hits</dt><dd>{c.data.entries} / {c.data.hits}</dd></dl>}
          <div className="small muted" style={{ margin: "10px 0" }}>Serves an earlier completed answer for an identical or near-identical question, with zero model calls. Stateless answers only (no tools, media or conversations); invalidated when the lessons change. <b>Always off in benchmarks.</b></div>
          <button className="btn sm danger" disabled={busy || !c.data?.entries} onClick={() => void act(() => api.del("/api/v1/cache"), "Cache cleared.")}>Clear cache</button>
        </section>
      </div>

      <section className="card" style={{ marginTop: 14 }}>
        <header><h2>Routing policy</h2>{pol && <span className="chip">v{pol.version} · {pol.source.replace("_", " ")}</span>}</header>
        {p.error ? <ErrorBox error={p.error} onRetry={p.reload} /> : !pol ? <Loading rows={2} /> : (
          <div className="grid g2">
            <div>
              <h3 style={{ marginBottom: 8 }}>Confidence thresholds</h3>
              <table className="tbl"><thead><tr><th>Budget class</th><th className="num">Hand-set</th><th className="num">Active</th></tr></thead>
                <tbody>{(["easy", "moderate", "high_risk"] as const).map((k) => (
                  <tr key={k}><td>{k.replace("_", " ")}</td><td className="num muted">{HAND[k].toFixed(2)}</td><td className="num"><b>{pol.confidence_threshold[k].toFixed(2)}</b>{pol.confidence_threshold[k] !== HAND[k] ? <span className="faint"> (tuned)</span> : null}</td></tr>))}</tbody></table>
              <div className="small muted" style={{ marginTop: 8 }}>Escalation minimum improvement: {pol.escalation_min_delta}. {pol.fitted_on ? `Fitted on ${pol.fitted_on}; the test split is never used for tuning.` : "Hand-set; no tuning has run."}</div>
            </div>
            <div>
              <h3 style={{ marginBottom: 8 }}>Calibration</h3>
              {cal ? <dl className="kv small"><dt>Method</dt><dd>{cal.method} scaling</dd><dt>Held-out error (ECE)</dt><dd>{cal.heldout_error != null ? cal.heldout_error.toFixed(3) : "not evaluated"}</dd><dt>Held-out AUC</dt><dd>{cal.heldout_auc != null ? cal.heldout_auc.toFixed(2) : "not evaluated"}</dd><dt>Cross-validated ECE (fit rows)</dt><dd>{cal.cv_error != null ? cal.cv_error.toFixed(3) : "n/a"}</dd><dt>Status</dt><dd>{cal.heldout_error != null ? "calibrated flag set" : "not calibrated"}</dd></dl> : <div className="muted small">No calibrator fitted.</div>}
              <div className="callout warn small" style={{ marginTop: 10 }}>Weak evidence: nearly every test request lands in the top confidence band (about 96% correct), so the score separates good answers from bad ones very little. Treat it as a heuristic, not a probability.</div>
            </div>
          </div>
        )}
        <div className="row" style={{ marginTop: 14 }}>
          <button className="btn" disabled={busy} onClick={() => { if (window.confirm("Refit thresholds and the calibrator from recorded DEV benchmark rows? This overwrites the active policy. No API calls are made.")) void act(() => api.post("/api/v1/policy/tune", { source: "benchmark_dev" }), "Policy refit from dev rows."); }}>Re-tune from dev benchmark</button>
          <button className="btn" disabled={busy} onClick={() => void act(() => api.post("/api/v1/policy/tune", { source: "live_traces" }), "Route priors updated from live traces.")}>Update priors from live traces</button>
        </div>
      </section>

      <section className="card" style={{ marginTop: 14 }}>
        <header><h2>API</h2></header>
        <div className="row small"><a href="/docs" target="_blank" rel="noreferrer">OpenAPI docs</a><span className="faint">·</span><a href="/api/v1/metrics/summary" target="_blank" rel="noreferrer">metrics summary</a><span className="faint">·</span><a href="/health" target="_blank" rel="noreferrer">health</a></div>
        <div className="small faint" style={{ marginTop: 8 }}>Credentials come from environment variables on the server and are never sent to the browser or logged.</div>
      </section>
    </>
  );
}
