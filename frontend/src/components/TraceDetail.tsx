import { useMemo, useState } from "react";
import { ExecutionGraph } from "./ExecutionGraph";
import { Meter, ModeBadge, RouteChip, StatusChip } from "./ui";
import { NODE_LABEL, fmtMs, fmtNum, fmtPct, fmtTime, fmtUsd, routeMeta, termLabel } from "../lib";
import type { NodeRecord, Trace } from "../types";

const SIGNAL_LABEL: Record<string, string> = {
  relevance_score: "Retrieval relevance", evidence_support: "Evidence support", cited_sources: "Cites its sources", retrieval_relevant: "Relevant evidence found",
  refused: "Answer abstained", prior_success: "Route prior", tool_success: "Tool succeeded", verdict: "Verifier verdict", dense_top: "Best dense similarity", bm25_top: "Best BM25 score",
  retrieval_mode: "Retrieval mode", general: "General-purpose prompt", top_dense: "Best dense similarity", top_bm25: "Best BM25 score (÷10)",
  non_empty: "Non-empty answer", not_truncated: "Not truncated", output_usable: "Output usable",
};
const HIDDEN = new Set(["general"]);

export function ConfidencePanel({ trace }: { trace: Trace }) {
  const c = trace.response.confidence;
  if (!c) return <div className="muted">No confidence score for this request (it stopped before evidence was checked).</div>;
  const entries = Object.entries(c.signals).filter(([k, v]) => !HIDDEN.has(k) && v != null);
  return (
    <div>
      <div className="row spread" style={{ marginBottom: 6 }}>
        <div className="row"><b style={{ fontSize: 26 }} className="tnum">{c.score.toFixed(2)}</b><span className="chip">{c.label}</span></div>
        <span className="small muted">{trace.estimate.budget_class.replace("_", " ")} budget class</span>
      </div>
      <Meter value={c.score} label="Confidence score" />
      <div className="small muted" style={{ margin: "8px 0 10px" }}>
        {c.calibrated && c.calibrated_probability != null
          ? <>Calibrated estimate: {fmtPct(c.calibrated_probability, 0)} probability correct. Calibration evidence is weak (see Settings).</>
          : <>Heuristic score from the signals below. Not a calibrated probability.</>}
      </div>
      {entries.map(([k, v]) => typeof v === "number" ? (
        <div key={k} className="sig"><span className="muted">{SIGNAL_LABEL[k] ?? k}</span><Meter value={v > 1 ? Math.min(1, v / 10) : v} label={k} /><span className="tnum small">{v.toFixed(2)}</span></div>
      ) : (
        <div key={k} className="sig"><span className="muted">{SIGNAL_LABEL[k] ?? k}</span><span className="small" style={{ gridColumn: "2 / 4" }}>{typeof v === "boolean" ? (v ? "✓ yes" : "✕ no") : String(v)}</span></div>
      ))}
    </div>
  );
}

function NodeDetail({ r }: { r: NodeRecord }) {
  return (
    <dl className="kv small">
      <dt>Step</dt><dd className="mono">{r.node_id}</dd>
      <dt>Type</dt><dd>{NODE_LABEL[r.node_type] ?? r.node_type}</dd>
      <dt>Status</dt><dd><StatusChip status={r.status} /></dd>
      <dt>Component</dt><dd>{r.model_id ? `${r.provider}:${r.model_id}` : r.component ?? "n/a"}</dd>
      <dt>Duration</dt><dd>{fmtMs(r.duration_ms)}</dd>
      <dt>Tokens</dt><dd>{r.input_tokens != null ? `${fmtNum(r.input_tokens)} in / ${fmtNum(r.output_tokens)} out (${r.tokens_source})` : "n/a"}</dd>
      <dt>Est. cost</dt><dd>{r.model_id ? fmtUsd(r.estimated_cost_usd) : "no paid call"}</dd>
      <dt>Attempt</dt><dd>{r.attempt}</dd>
      {r.error_code && <><dt>Error</dt><dd style={{ color: "#ff8a8b" }}>{r.error_code}: {r.error_message}</dd></>}
    </dl>
  );
}

export function TraceDetail({ trace, compact = false }: { trace: Trace; compact?: boolean }) {
  const [sel, setSel] = useState<string | null>(null);
  const r = trace.response, rm = routeMeta(r.route);
  const rec = useMemo(() => new Map(trace.nodes.map((n) => [n.node_id, n])), [trace]);
  const providers = useMemo(() => [...new Set(trace.nodes.filter((n) => n.model_id).map((n) => `${n.provider}:${n.model_id}`))], [trace]);
  const used = trace.sources.filter((s) => s.used_in_answer).length;
  const chosen = trace.plan.candidates.find((c) => c.chosen);

  return (
    <div className="stack">
      <section className="card answer-card" style={{ borderLeftColor: rm.color }}>
        <header>
          <div className="row"><RouteChip route={r.route} /><StatusChip status={r.status} /><span className="muted small">{termLabel(r.termination_reason)}</span></div>
          <div className="row small muted"><ModeBadge mode={r.execution.mode} /><span className="mono">{trace.request_id}</span></div>
        </header>
        {trace.message_preview && <div className="muted small" style={{ marginBottom: 8 }}>“{trace.message_preview}”</div>}
        {r.answer ? <div className="answer">{r.answer}</div> : <div className="muted">No answer was produced for this request.</div>}
        <div className="row small muted" style={{ marginTop: 14, gap: 18 }}>
          <span>⏱ <b className="tnum" style={{ color: "var(--text)" }}>{fmtMs(r.execution.total_latency_ms)}</b></span>
          <span>tokens <b className="tnum" style={{ color: "var(--text)" }}>{fmtNum(r.execution.total_tokens)}</b></span>
          <span>est. cost <b className="tnum" style={{ color: "var(--text)" }}>{fmtUsd(r.execution.estimated_cost_usd)}</b></span>
          <span>model calls <b className="tnum" style={{ color: "var(--text)" }}>{r.execution.model_calls}</b></span>
          <span>{fmtTime(trace.created_at)}</span>
        </div>
        {providers.length > 0 && <div className="row small" style={{ marginTop: 8 }}><span className="muted">Served by</span>{providers.map((p) => <span key={p} className="chip mono">{p}</span>)}</div>}
      </section>

      <div className={`grid ${compact ? "" : "g2"}`}>
        <section className="card">
          <header><h2>Why this route</h2></header>
          <p style={{ marginBottom: 12 }}>{trace.plan.route_reason}</p>
          <dl className="kv small">
            <dt>Intent</dt><dd>{trace.estimate.intent}</dd>
            <dt>Complexity / risk</dt><dd>{trace.estimate.complexity} / {trace.estimate.risk}</dd>
            <dt>Budget class</dt><dd><span className="chip">{trace.estimate.budget_class.replace("_", " ")}</span> ≤{trace.budget.max_model_calls} model calls, ≤{trace.budget.max_escalations} escalations, {trace.budget.deadline_s}s, ${trace.budget.max_cost_usd}</dd>
            <dt>Needs</dt><dd>{[trace.estimate.needs_retrieval && "retrieval", trace.estimate.needs_tool && `tool (${trace.estimate.tool})`, trace.estimate.has_media && "media"].filter(Boolean).join(", ") || "nothing extra"}</dd>
            <dt>Modality</dt><dd>{trace.estimate.modality_decision.replace(/_/g, " ")}: {trace.estimate.modality_reason}</dd>
            <dt>Estimator</dt><dd>{trace.estimate.rationale}</dd>
          </dl>
        </section>
        <section className="card">
          <header><h2>Confidence &amp; evidence</h2></header>
          <ConfidencePanel trace={trace} />
        </section>
      </div>

      <section className="card">
        <header><h2>Execution graph</h2><span className="muted small">{trace.nodes.length} steps recorded. Click a step for details</span></header>
        <ExecutionGraph trace={trace} selected={sel} onSelect={setSel} />
        {sel && rec.get(sel) && <div className="callout" style={{ marginTop: 12 }}><NodeDetail r={rec.get(sel)!} /></div>}
        {trace.escalations.length > 0 && (
          <div style={{ marginTop: 14 }}>
            <h3 style={{ marginBottom: 8 }}>Escalation decisions</h3>
            <ul className="timeline">{trace.escalations.map((e, i) => <li key={i}>{e}</li>)}</ul>
          </div>
        )}
      </section>

      {trace.plan.candidates.length > 0 && (
        <section className="card">
          <header><h2>Planner candidates</h2><span className="muted small">expected values come from the active policy</span></header>
          <div className="scroll-x"><table className="tbl">
            <thead><tr><th>Candidate graph</th><th className="num">Exp. success</th><th className="num">Exp. cost</th><th className="num">Exp. latency</th><th>Outcome</th></tr></thead>
            <tbody>{trace.plan.candidates.map((c, i) => (
              <tr key={i} className={c.chosen ? "sel" : ""}>
                <td>{c.node_types.map((t) => NODE_LABEL[t] ?? t).join(" → ")}</td>
                <td className="num">{fmtPct(c.expected_success, 0)}</td><td className="num">{fmtUsd(c.expected_cost_usd)}</td><td className="num">{fmtMs(c.expected_latency_ms)}</td>
                <td>{c.chosen ? <span style={{ color: "var(--good)" }}>✓ chosen</span> : <span className="muted">{c.rejection_reason ?? "not chosen"}</span>}</td>
              </tr>))}</tbody>
          </table></div>
          {chosen && <div className="small muted" style={{ marginTop: 8 }}>The cheapest candidate meeting the {trace.estimate.budget_class.replace("_", " ")} success target is selected; the rest are kept so the decision can be audited.</div>}
        </section>
      )}

      <section className="card">
        <header><h2>Steps</h2></header>
        <div className="scroll-x"><table className="tbl">
          <thead><tr><th>Step</th><th>Component</th><th>Status</th><th className="num">Duration</th><th className="num">Tokens in/out</th><th className="num">Est. cost</th></tr></thead>
          <tbody>{trace.nodes.map((n) => (
            <tr key={n.node_id} className="click" onClick={() => setSel(n.node_id)}>
              <td><b>{NODE_LABEL[n.node_type] ?? n.node_type}</b> <span className="faint mono">{n.node_id}</span></td>
              <td className="muted">{n.model_id ? `${n.provider}:${n.model_id}` : n.component ?? "n/a"}</td>
              <td><StatusChip status={n.status} /></td><td className="num">{fmtMs(n.duration_ms)}</td>
              <td className="num">{n.input_tokens != null ? `${fmtNum(n.input_tokens)} / ${fmtNum(n.output_tokens)}` : "n/a"}</td>
              <td className="num">{n.model_id ? fmtUsd(n.estimated_cost_usd) : "n/a"}</td>
            </tr>))}</tbody>
        </table></div>
      </section>

      {trace.sources.length > 0 && (
        <section className="card">
          <header><h2>Retrieved sources</h2><span className="muted small">{used} of {trace.sources.length} cited in the answer</span></header>
          <div className="stack">{trace.sources.map((s) => (
            <div key={s.chunk_id} className="callout" style={{ borderLeftColor: s.used_in_answer ? "var(--good)" : "var(--border-strong)" }}>
              <div className="row spread small"><b>{s.source_id} · {s.source_name}</b><span className="muted">{s.used_in_answer ? "✓ cited" : "not cited"} · score {s.retrieval_score.toFixed(3)}</span></div>
              <div className="muted small" style={{ marginTop: 4 }}>{s.excerpt}</div>
            </div>))}</div>
        </section>
      )}
    </div>
  );
}
