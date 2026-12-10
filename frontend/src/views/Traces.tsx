import { useMemo, useState } from "react";
import { TraceDetail } from "../components/TraceDetail";
import { Empty, ErrorBox, Loading, PageHead, RouteChip, StatusChip } from "../components/ui";
import { fmtMs, fmtPct, fmtTime, fmtUsd, go, termLabel, useFetch } from "../lib";
import type { Trace, TraceSummary } from "../types";

export default function Traces({ id }: { id: string }) {
  const list = useFetch<TraceSummary[]>("/api/v1/traces?limit=100", 8000);
  const one = useFetch<Trace>(id ? `/api/v1/traces/${id}` : null);
  const [q, setQ] = useState("");
  const [route, setRoute] = useState("all");
  const [status, setStatus] = useState("all");
  const rows = useMemo(() => (list.data ?? []).filter((r) =>
    (route === "all" || r.route === route) && (status === "all" || r.status === status) &&
    (!q || `${r.message_preview ?? ""} ${r.request_id}`.toLowerCase().includes(q.toLowerCase()))), [list.data, q, route, status]);
  const routes = [...new Set((list.data ?? []).map((r) => r.route))];

  return (
    <>
      <PageHead title="Execution traces" sub="Every request is recorded: what was estimated, planned, executed, escalated, and why it stopped." />
      <div className="split" style={{ gridTemplateColumns: "minmax(360px, 480px) 1fr" }}>
        <section className="card" style={{ position: "sticky", top: 16, maxHeight: "calc(100vh - 32px)", overflow: "auto" }}>
          <div className="stack" style={{ gap: 10, marginBottom: 12 }}>
            <input className="input" placeholder="Search message or request id" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search traces" />
            <div className="row">
              <select style={{ width: "auto" }} value={route} onChange={(e) => setRoute(e.target.value)} aria-label="Filter by route">
                <option value="all">All routes</option>{routes.map((r) => <option key={r}>{r}</option>)}</select>
              <select style={{ width: "auto" }} value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Filter by status">
                <option value="all">All statuses</option><option value="completed">Completed</option><option value="stopped">Stopped</option><option value="failed">Failed</option></select>
              <span className="faint small">{rows.length} shown</span>
            </div>
          </div>
          {list.loading ? <Loading /> : list.error ? <ErrorBox error={list.error} onRetry={list.reload} /> :
            !list.data?.length ? <Empty icon="≡" title="No traces yet"><span>Run a request in the Playground and it will be recorded here.</span><button className="btn primary" onClick={() => go("playground")}>Open Playground</button></Empty> :
            !rows.length ? <Empty title="Nothing matches those filters" /> :
            <div className="stack" style={{ gap: 6 }}>{rows.map((r) => (
              <button key={r.request_id} className="scn" style={{ borderColor: r.request_id === id ? "var(--accent)" : undefined, background: r.request_id === id ? "var(--accent-soft)" : undefined }} onClick={() => go(`traces/${r.request_id}`)}>
                <div className="row spread"><RouteChip route={r.route} /><StatusChip status={r.status} /></div>
                <b style={{ fontWeight: 550, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{r.message_preview ?? r.request_id}</b>
                <span className="tnum">{fmtMs(r.latency_ms)} · {fmtUsd(r.cost_usd)} · conf {r.confidence != null ? fmtPct(r.confidence, 0) : "n/a"}{r.escalations ? ` · ${r.escalations} escalation${r.escalations > 1 ? "s" : ""}` : ""}</span>
                <span className="faint">{termLabel(r.termination_reason)} · {fmtTime(r.created_at)}</span>
              </button>))}</div>}
        </section>
        <div>
          {!id ? <section className="card"><Empty icon="⇢" title="Select a trace">Pick a request on the left to inspect its full decision path.</Empty></section> :
            one.loading ? <Loading rows={4} /> : one.error ? <ErrorBox error={one.error} onRetry={one.reload} /> : one.data && <TraceDetail trace={one.data} />}
        </div>
      </div>
    </>
  );
}
