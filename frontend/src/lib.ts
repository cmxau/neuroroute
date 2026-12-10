import { useCallback, useEffect, useState } from "react";
import type { NodeStatus, Route, Status } from "./types";

// ---------- api ----------
export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}
/** Optional bearer token for deployments that set NEUROROUTE_API_TOKEN. Kept for the tab's lifetime only. */
export const authHeaders = (): Record<string, string> => {
  const t = sessionStorage.getItem("nr_token");
  return t ? { Authorization: `Bearer ${t}` } : {};
};
async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  let r: Response;
  try {
    r = await fetch(path, { method, headers: { ...(body ? { "Content-Type": "application/json" } : {}), ...authHeaders() }, body: body ? JSON.stringify(body) : undefined });
  } catch {
    throw new ApiError(0, "Cannot reach the NeuroRoute API. Is the backend running on port 8000?");
  }
  if (!r.ok) {
    let msg = `${r.status} ${r.statusText}`;
    try { const j = await r.json(); msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail ?? j); } catch { /* keep default */ }
    throw new ApiError(r.status, msg);
  }
  return r.json() as Promise<T>;
}
export const api = {
  get: <T,>(p: string) => call<T>("GET", p),
  post: <T,>(p: string, b?: unknown) => call<T>("POST", p, b ?? {}),
  del: <T,>(p: string) => call<T>("DELETE", p),
};

export function useFetch<T>(path: string | null, refreshMs = 0) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(!!path);
  const load = useCallback(async () => {
    if (!path) return;
    try { setData(await api.get<T>(path)); setError(null); } catch (e) { setError((e as Error).message); } finally { setLoading(false); }
  }, [path]);
  useEffect(() => { setLoading(!!path); void load(); if (!refreshMs) return; const t = setInterval(load, refreshMs); return () => clearInterval(t); }, [load, path, refreshMs]);
  return { data, error, loading, reload: load };
}

// ---------- hash router ----------
export function useHash(): [string, string, URLSearchParams] {
  const read = () => window.location.hash.replace(/^#\/?/, "");
  const [h, setH] = useState(read());
  useEffect(() => { const f = () => setH(read()); window.addEventListener("hashchange", f); return () => window.removeEventListener("hashchange", f); }, []);
  const [path, q = ""] = h.split("?");
  const [view = "overview", id = ""] = path.split("/");
  return [view, id, new URLSearchParams(q)];
}
export const go = (to: string) => { window.location.hash = `/${to}`; };

// ---------- formatting (unknown is shown as unknown, never as zero) ----------
export const fmtMs = (v: number | null | undefined) => v == null ? "n/a" : v >= 1000 ? `${(v / 1000).toFixed(2)} s` : `${Math.round(v)} ms`;
export const fmtUsd = (v: number | null | undefined) => v == null ? "unknown" : v === 0 ? "$0" : v < 0.01 ? `$${v.toFixed(5)}` : `$${v.toFixed(3)}`;
export const fmtPct = (v: number | null | undefined, d = 1) => v == null ? "n/a" : `${(v * 100).toFixed(d)}%`;
export const fmtNum = (v: number | null | undefined) => v == null ? "n/a" : v.toLocaleString();
export const fmtTime = (t: number) => new Date(t * 1000).toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit" });
export const short = (id: string) => id.replace(/^req_/, "").slice(0, 8);

// ---------- visual vocabulary (colors are categorical slots, fixed per entity; validated dark palette) ----------
export const ROUTES: Record<Route, { label: string; color: string; blurb: string }> = {
  RAG_ANSWER: { label: "RAG answer", color: "var(--s1)", blurb: "Grounded in retrieved lesson content with citations" },
  DIRECT_FAST: { label: "Direct fast", color: "var(--s2)", blurb: "One cheap model call, no retrieval" },
  TOOL_ASSISTED: { label: "Tool assisted", color: "var(--s3)", blurb: "Deterministic tool: calculator or quiz" },
  COMPLEX_SYNTHESIS: { label: "Complex synthesis", color: "var(--s4)", blurb: "Multi-source reasoning with the stronger model" },
  ESCALATED_VERIFY: { label: "Escalated + verify", color: "var(--s5)", blurb: "Low confidence or high risk: retried with a verifier" },
  MULTIMODAL: { label: "Multimodal", color: "var(--s6)", blurb: "Image or audio handled by a dedicated model" },
  SEMANTIC_CACHE: { label: "Semantic cache", color: "var(--s7)", blurb: "Served from an earlier verified answer, no model call" },
  UNSUPPORTED_OR_CLARIFY: { label: "Clarify / unsupported", color: "var(--neutral)", blurb: "Stopped safely: asks for what is missing" },
};
export const routeMeta = (r: string) => ROUTES[r as Route] ?? { label: r, color: "var(--neutral)", blurb: "" };

export const STATUS: Record<NodeStatus | Status, { label: string; icon: string; color: string }> = {
  completed: { label: "Completed", icon: "✓", color: "var(--good)" },
  failed: { label: "Failed", icon: "✕", color: "var(--critical)" },
  skipped: { label: "Skipped", icon: "–", color: "var(--neutral)" },
  planned: { label: "Planned", icon: "○", color: "var(--muted)" },
  running: { label: "Running", icon: "◐", color: "var(--s1)" },
  escalated: { label: "Escalated", icon: "▲", color: "var(--warning)" },
  stopped: { label: "Stopped safely", icon: "■", color: "var(--serious)" },
};
export const statusMeta = (s: string) => STATUS[s as NodeStatus] ?? { label: s, icon: "•", color: "var(--muted)" };

export const NODE_LABEL: Record<string, string> = {
  estimate: "Estimator", retrieve: "Retrieval", rerank: "Rerank", generate_fast: "Fast model", generate_strong: "Strong model",
  tool: "Tool", verify: "Verifier", evaluate: "Evidence check", clarify: "Clarify", transcribe: "Transcribe audio", vision: "Vision", profile: "Profile", cache: "Cache lookup",
};
export const TERMINATION: Record<string, string> = {
  threshold_met: "Confidence threshold met", max_escalations: "Escalation limit reached", diminishing_returns: "Stopped: another round would not help",
  budget_exhausted: "Budget exhausted", spend_cap: "Spend cap reached", safe_stop: "Safe stop", needs_clarification: "Needs clarification",
  unsupported: "Unsupported request", provider_unavailable: "Provider unavailable", max_steps: "Step limit reached",
};
export const termLabel = (t: string) => TERMINATION[t] ?? t;

export const POLICY_META: Record<string, { color: string; label: string; blurb: string }> = {
  adaptive_x: { color: "var(--s1)", label: "NeuroRoute", blurb: "The default policy (adaptive_x): estimator, planner, escalation, tuned policy and an independent-family verifier" },
  adaptive: { color: "var(--s7)", label: "adaptive (no verifier)", blurb: "Ablation: the same policy without the independent verifier" },
  fixed_full: { color: "var(--s2)", label: "fixed_full", blurb: "Always retrieve, strong model, verifier" },
  fixed_small: { color: "var(--s3)", label: "fixed_small", blurb: "Always retrieve, fast model" },
  cascade_only: { color: "var(--s4)", label: "cascade_only", blurb: "Fast model first, escalate to strong on low confidence" },
  adaptive_untuned: { color: "var(--s5)", label: "adaptive_untuned", blurb: "Adaptive with hand-set thresholds (tuner ablation)" },
  adaptive_no_escalation: { color: "var(--s6)", label: "no_escalation", blurb: "Adaptive without escalation (escalation ablation)" },
  adaptive_no_estimator: { color: "var(--neutral)", label: "no_estimator", blurb: "Neutral estimate instead of the estimator (estimator ablation)" },
};
export const POLICY_ORDER = Object.keys(POLICY_META);

// ---------- server-sent events over POST ----------
/** Splits an SSE text buffer into complete `data:` JSON events and the unfinished remainder. */
export function parseSse(buf: string): { events: Record<string, unknown>[]; rest: string } {
  const parts = buf.split("\n\n");
  const rest = parts.pop() ?? "";
  const events = parts.flatMap((p) => p.split("\n").filter((l) => l.startsWith("data: ")).map((l) => JSON.parse(l.slice(6)) as Record<string, unknown>));
  return { events, rest };
}

export async function streamInfer(body: unknown, onEvent: (e: Record<string, unknown>) => void, signal?: AbortSignal): Promise<void> {
  let r: Response;
  try {
    r = await fetch("/api/v1/infer/stream", { method: "POST", headers: { "Content-Type": "application/json", ...authHeaders() }, body: JSON.stringify(body), signal });
  } catch (e) {
    if ((e as Error).name === "AbortError") throw e;
    throw new ApiError(0, "Cannot reach the NeuroRoute API. Is the backend running on port 8000?");
  }
  if (!r.ok || !r.body) {
    let msg = `${r.status} ${r.statusText}`;
    try { const j = await r.json(); msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail ?? j); } catch { /* keep default */ }
    throw new ApiError(r.status, msg);
  }
  const reader = r.body.getReader(), dec = new TextDecoder();
  let buf = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    const p = parseSse(buf + dec.decode(value, { stream: true }));
    buf = p.rest;
    p.events.forEach(onEvent);
  }
}
