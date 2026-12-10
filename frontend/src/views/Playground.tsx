import { useEffect, useMemo, useRef, useState } from "react";
import { TraceDetail } from "../components/TraceDetail";
import { Empty, ErrorBox, PageHead, RouteChip, Spinner, StatusChip } from "../components/ui";
import { ApiError, api, authHeaders, fmtMs, fmtUsd, go, streamInfer, useFetch } from "../lib";
import { SCENARIOS, type Scenario } from "../scenarios";
import type { Health, InferResponse, Trace } from "../types";

interface Att { name: string; mime: string; data_b64: string }
interface LiveNode { id: string; type: string; component?: string | null; status: "running" | "completed" | "failed" | "skipped"; ms?: number | null; model?: string; cost?: number | null; round: number }
interface Live { est?: Record<string, unknown>; route?: string; reason?: string; nodes: LiveNode[]; conf?: { score: number; label: string }[]; esc: string[] }
const MAX_BYTES = 5 * 1024 * 1024;

const toB64 = (b: Blob) => new Promise<string>((res, rej) => {
  const f = new FileReader();
  f.onload = () => res(String(f.result).split(",")[1] ?? "");
  f.onerror = () => rej(new Error("Could not read the file"));
  f.readAsDataURL(b);
});

export default function Playground({ scenario }: { scenario: string | null }) {
  const { data: health } = useFetch<Health>("/health");
  const [message, setMessage] = useState("");
  const [context, setContext] = useState("");
  const [atts, setAtts] = useState<Att[]>([]);
  const [maxMs, setMaxMs] = useState("");
  const [maxUsd, setMaxUsd] = useState("");
  const [maxTok, setMaxTok] = useState("");
  const [risk, setRisk] = useState<"normal" | "high">("normal");
  const [live, setLive] = useState<Live | null>(null);
  const [cmp, setCmp] = useState<{ adaptive: InferResponse; fixed_full: InferResponse } | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<{ msg: string; kind: "provider" | "other" } | null>(null);
  const [trace, setTrace] = useState<Trace | null>(null);
  const [history, setHistory] = useState<InferResponse[]>([]);
  const [elapsed, setElapsed] = useState(0);
  const [quizAns, setQuizAns] = useState<string[]>([]);
  const fileRef = useRef<HTMLInputElement>(null);

  const applyScenario = async (s: Scenario) => {
    setMessage(s.message); setContext(s.context ?? ""); setAtts([]); setErr(null);
    if (s.fixture) {
      try {
        const r = await fetch(`/api/v1/demo/fixtures/${s.fixture.file}`, { headers: authHeaders() });
        if (!r.ok) throw new Error();
        setAtts([{ name: s.fixture.file, mime: s.fixture.mime, data_b64: await toB64(await r.blob()) }]);
      } catch { setErr({ msg: `Could not load the demo fixture ${s.fixture.file}.`, kind: "other" }); }
    }
  };
  useEffect(() => { const s = SCENARIOS.find((x) => x.id === scenario); if (s) void applyScenario(s); }, [scenario]);

  useEffect(() => {
    if (!busy) return;
    const t0 = performance.now();
    const t = setInterval(() => setElapsed(performance.now() - t0), 100);
    return () => clearInterval(t);
  }, [busy]);

  const quizId = useMemo(() => trace?.response.answer?.match(/quiz_[0-9a-f]+/)?.[0] ?? null, [trace]);
  const quizN = useMemo(() => trace?.response.answer?.split("\n").filter((l) => /^\d+\./.test(l)).length ?? 0, [trace]);

  const run = async (override?: { message: string; tool_input: unknown }) => {
    setBusy(true); setErr(null); setElapsed(0);
    try {
      const body: Record<string, unknown> = {
        message: override?.message ?? message, context_id: context || null, attachments: override ? [] : atts,
        preferences: { max_latency_ms: maxMs ? Number(maxMs) : null, max_estimated_cost_usd: maxUsd ? Number(maxUsd) : null,
          max_output_tokens: maxTok ? Number(maxTok) : null, risk_sensitivity: risk },
      };
      if (override) body.tool_input = override.tool_input;
      setLive({ nodes: [], esc: [] });
      const res: { v: InferResponse | null } = { v: null };
      await streamInfer(body, (e) => {
        if (e.type === "result") { res.v = e.response as InferResponse; return; }
        if (e.type === "error") throw new ApiError(Number(e.status), String(e.message));
        setLive((l) => {
          const s: Live = l ?? { nodes: [], esc: [] };
          if (e.type === "estimate") return { ...s, est: e };
          if (e.type === "plan") return { ...s, route: String(e.route), reason: String(e.reason) };
          if (e.type === "confidence") return { ...s, conf: [...(s.conf ?? []), { score: Number(e.score), label: String(e.label) }] };
          if (e.type === "escalate") return { ...s, esc: [...s.esc, `round ${e.round}: ${e.action}`] };
          if (e.type === "node_start") return { ...s, nodes: [...s.nodes, { id: String(e.node_id), type: String(e.node_type), component: e.component as string | null, status: "running", round: Number(e.round) }] };
          if (e.type === "node") return { ...s, nodes: s.nodes.map((n) => n.id === e.node_id && n.round === e.round && n.status === "running" ? { ...n, status: e.status as LiveNode["status"], ms: e.duration_ms as number, model: String(e.model), cost: e.cost as number | null } : n) };
          return s;
        });
      });
      if (!res.v) throw new ApiError(500, "The stream ended without a result.");
      const r = res.v;
      setHistory((h) => [r, ...h].slice(0, 12));
      setTrace(await api.get<Trace>(`/api/v1/traces/${r.request_id}`));
      setQuizAns([]);
    } catch (e) {
      const a = e as ApiError;
      setErr({ msg: a.message, kind: a.status === 503 || a.status === 0 ? "provider" : "other" });
    } finally { setBusy(false); setLive(null); }
  };

  const compare = async () => {
    setBusy(true); setErr(null); setElapsed(0); setCmp(null);
    try {
      const body = { message, context_id: context || null, attachments: [], preferences: { max_latency_ms: maxMs ? Number(maxMs) : null, max_estimated_cost_usd: maxUsd ? Number(maxUsd) : null, max_output_tokens: maxTok ? Number(maxTok) : null, risk_sensitivity: risk } };
      setCmp(await api.post("/api/v1/infer/compare", body));
    } catch (e) {
      const a = e as ApiError;
      setErr({ msg: a.message, kind: a.status === 503 || a.status === 0 ? "provider" : "other" });
    } finally { setBusy(false); }
  };

  const onFiles = async (files: FileList | null) => {
    if (!files) return;
    const next: Att[] = [];
    for (const f of Array.from(files)) {
      if (f.size > MAX_BYTES) { setErr({ msg: `${f.name} is larger than 5 MB.`, kind: "other" }); continue; }
      next.push({ name: f.name, mime: f.type || (/\.(md|markdown)$/i.test(f.name) ? "text/markdown" : /\.txt$/i.test(f.name) ? "text/plain" : f.type), data_b64: await toB64(f) });
    }
    setAtts((a) => [...a, ...next].slice(0, 4));
    if (fileRef.current) fileRef.current.value = "";
  };

  const unavailable = health && health.mode !== "real_provider";
  return (
    <>
      <PageHead title="Playground" sub="Send a request and inspect every routing decision: estimate, plan, execution graph, evidence and cost." />
      {unavailable && <div className="callout warn" style={{ marginBottom: 14 }}><b>Providers are not fully configured.</b> Requests will be refused until the fast, strong and embedding models have credentials. See Settings.</div>}
      <div className="split">
        <div className="stack">
          <section className="card">
            <header><h2>Request</h2></header>
            <div className="stack">
              <label className="f">Message
                <textarea value={message} onChange={(e) => setMessage(e.target.value)} placeholder="Ask about the lessons, do some arithmetic, or try a risky question…" maxLength={8000}
                  onKeyDown={(e) => { if ((e.metaKey || e.ctrlKey) && e.key === "Enter" && message.trim() && !busy) void run(); }} />
              </label>
              <div className="grid g2">
                <label className="f">Lesson context
                  <select value={context} onChange={(e) => setContext(e.target.value)}><option value="">None (route decides)</option><option value="lesson-demo">lesson-demo (force document Q&amp;A)</option></select>
                </label>
                <label className="f">Attachments
                  <button className="btn" type="button" onClick={() => fileRef.current?.click()}>＋ Image or audio</button>
                  <input ref={fileRef} type="file" hidden multiple accept="image/png,image/jpeg,image/webp,image/gif,audio/mpeg,audio/wav,audio/mp4,audio/ogg,audio/flac,audio/webm,text/plain,text/markdown,.txt,.md" onChange={(e) => void onFiles(e.target.files)} />
                </label>
              </div>
              {atts.length > 0 && <div className="row">{atts.map((a, i) => (
                <span key={i} className="chip">{a.mime.startsWith("image") ? "🖼" : a.mime.startsWith("text") ? "📄" : "🎧"} {a.name}
                  <button className="btn ghost sm" style={{ padding: "0 4px", border: 0 }} aria-label={`Remove ${a.name}`} onClick={() => setAtts(atts.filter((_, j) => j !== i))}>✕</button></span>))}</div>}
              <details>
                <summary>Budget limits <span className="faint small">(can only tighten the class budget)</span></summary>
                <div className="grid g2">
                  <label className="f">Max latency (ms)<input className="input" inputMode="numeric" value={maxMs} onChange={(e) => setMaxMs(e.target.value.replace(/\D/g, ""))} placeholder="e.g. 3000" /></label>
                  <label className="f">Max est. cost (USD)<input className="input" inputMode="decimal" value={maxUsd} onChange={(e) => setMaxUsd(e.target.value.replace(/[^\d.]/g, ""))} placeholder="e.g. 0.01" /></label>
                  <label className="f">Max output tokens (50–600)<input className="input" inputMode="numeric" value={maxTok} onChange={(e) => setMaxTok(e.target.value.replace(/\D/g, ""))} placeholder="default 600" /></label>
                  <label className="f">Risk sensitivity<select value={risk} onChange={(e) => setRisk(e.target.value as "normal" | "high")}><option value="normal">Normal (estimator decides)</option><option value="high">High (strong model + verifier)</option></select></label>
                </div>
              </details>
              <div className="row spread">
                <span className="small faint">⌘/Ctrl + Enter to run</span>
                <button className="btn" disabled={busy || !message.trim() || atts.length > 0 || health?.read_only} title={atts.length ? "Compare supports text requests only" : "Run adaptive and the fixed strong baseline on this request"} onClick={() => void compare()}>Compare with fixed baseline</button>
                <button className="btn primary" disabled={busy || !message.trim() || health?.read_only} title={health?.read_only ? "Read-only demo: running new requests is disabled" : undefined} onClick={() => void run()}>{busy ? <><Spinner /> Running {fmtMs(elapsed)}</> : "Run request"}</button>
              </div>
            </div>
          </section>

          <section className="card">
            <header><h2>Demo scenarios</h2><span className="faint small">each exercises a different route</span></header>
            <div className="stack" style={{ gap: 8 }}>{SCENARIOS.map((s) => (
              <button key={s.id} className="scn" onClick={() => void applyScenario(s)} title={`Expect: ${s.expect}`}>
                <b>{s.title}</b><span>{s.blurb}</span><span className="faint">Expect: {s.expect}</span>
              </button>))}</div>
          </section>

          {history.length > 0 && (
            <section className="card">
              <header><h2>This session</h2></header>
              <div className="stack" style={{ gap: 6 }}>{history.map((h) => (
                <button key={h.request_id} className="scn" onClick={async () => setTrace(await api.get<Trace>(`/api/v1/traces/${h.request_id}`))}>
                  <div className="row spread"><RouteChip route={h.route} /><StatusChip status={h.status} /></div>
                  <span>{fmtMs(h.execution.total_latency_ms)} · {fmtUsd(h.execution.estimated_cost_usd)}</span>
                </button>))}</div>
            </section>
          )}
        </div>

        <div className="stack" aria-live="polite">
          {err && (err.kind === "provider"
            ? <div className="callout bad" role="alert"><b>Provider unavailable.</b><div className="muted" style={{ margin: "4px 0" }}>{err.msg}</div><button className="btn sm" onClick={() => go("settings")}>Open Settings</button></div>
            : <ErrorBox error={err.msg} onRetry={() => void run()} />)}
          {busy && live && (
            <section className="card" aria-live="polite">
              <header><h2>Live execution</h2><span className="muted small tnum">{fmtMs(elapsed)}</span></header>
              <div className="stack" style={{ gap: 6 }}>
                {live.est && <div className="small muted">Estimate: {String(live.est.intent)} · {String(live.est.complexity)} · risk {String(live.est.risk)} · budget class {String(live.est.budget_class)}</div>}
                {live.route && <div className="small">Plan: <b>{live.route}</b> <span className="muted">{live.reason}</span></div>}
                {live.nodes.map((n, i) => (
                  <div key={i} className="row spread small" style={{ borderTop: "1px solid var(--line, #2b2c30)", paddingTop: 6 }}>
                    <span>{n.status === "running" ? <Spinner /> : n.status === "completed" ? "✓" : n.status === "failed" ? "✕" : "–"} <b>{n.id}</b>{n.round ? <span className="faint"> · escalation {n.round}</span> : null} <span className="faint">{n.model ?? n.component ?? ""}</span></span>
                    <span className="tnum muted">{n.status === "running" ? "running…" : `${fmtMs(n.ms)}${n.cost != null ? ` · ${fmtUsd(n.cost)}` : ""} · ${n.status}`}</span>
                  </div>))}
                {live.conf?.map((c, i) => <div key={i} className="small">Confidence {c.score.toFixed(2)} <span className="muted">({c.label})</span></div>)}
                {live.esc.map((x, i) => <div key={i} className="small" style={{ color: "var(--warning)" }}>▲ escalating: {x}</div>)}
              </div>
            </section>)}
          {busy && !live && !trace && <div className="card"><div className="skel" style={{ height: 120 }} /></div>}
          {!trace && !busy && !err && (
            <section className="card"><Empty icon="▷" title="No request yet">
              <span>Pick a demo scenario on the left or type your own request. The result appears here with its full trace.</span>
            </Empty></section>
          )}
          {cmp && (
            <section className="card">
              <header><h2>Adaptive vs fixed strong baseline</h2><button className="btn ghost sm" onClick={() => setCmp(null)}>Close</button></header>
              <div className="grid g2">{(["adaptive", "fixed_full"] as const).map((k) => { const r = cmp[k]; return (
                <div key={k} className="callout" style={{ minWidth: 0 }}>
                  <div className="row spread"><b>{k === "adaptive" ? "Adaptive" : "Fixed: strong + RAG + verifier"}</b><RouteChip route={r.route} /></div>
                  <div className="tnum small muted" style={{ margin: "6px 0" }}>{fmtMs(r.execution.total_latency_ms)} · {fmtUsd(r.execution.estimated_cost_usd)} · {r.execution.model_calls} model call{r.execution.model_calls === 1 ? "" : "s"}</div>
                  <div style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{r.answer ?? "(no answer)"}</div>
                  <button className="btn sm" style={{ marginTop: 8 }} onClick={() => go(`traces/${r.request_id}`)}>Open trace</button>
                </div>); })}</div>
              <div className="faint small" style={{ marginTop: 8 }}>One sample each; a single comparison shows behaviour, not a benchmark result.</div>
            </section>
          )}
          {trace && (
            <div style={{ opacity: busy ? 0.55 : 1, transition: "opacity .15s" }}>
              <TraceDetail trace={trace} compact />
              {quizId && quizN > 0 && (
                <section className="card" style={{ marginTop: 14 }}>
                  <header><h2>Score this quiz</h2><span className="mono small muted">{quizId}</span></header>
                  <div className="row">{Array.from({ length: quizN }, (_, i) => (
                    <label key={i} className="f" style={{ width: 70 }}>Q{i + 1}
                      <select value={quizAns[i] ?? ""} onChange={(e) => setQuizAns((a) => { const n = [...a]; n[i] = e.target.value; return n; })}>
                        <option value="">–</option>{["A", "B", "C", "D"].map((c) => <option key={c}>{c}</option>)}</select></label>))}
                  </div>
                  <button className="btn primary" style={{ marginTop: 12 }} disabled={busy || quizAns.filter(Boolean).length !== quizN}
                    onClick={() => void run({ message: "Score my quiz", tool_input: { quiz_id: quizId, answers: quizAns } })}>Score quiz</button>
                </section>
              )}
            </div>
          )}
        </div>
      </div>
    </>
  );
}
