import { Component, type ReactNode } from "react";
import { Icons, Meter, ModeBadge } from "./components/ui";
import { go, useFetch, useHash } from "./lib";
import type { Health } from "./types";
import Analytics from "./views/Analytics";
import Evaluations from "./views/Evaluations";
import Overview from "./views/Overview";
import Playground from "./views/Playground";
import Settings from "./views/Settings";
import Traces from "./views/Traces";

const NAV = [
  { id: "overview", label: "Overview", icon: Icons.overview }, { id: "playground", label: "Playground", icon: Icons.playground },
  { id: "traces", label: "Execution traces", icon: Icons.traces }, { id: "analytics", label: "Routing analytics", icon: Icons.analytics },
  { id: "evaluations", label: "Evaluations", icon: Icons.evals }, { id: "settings", label: "Settings / Providers", icon: Icons.settings },
];

class Boundary extends Component<{ children: ReactNode }, { err: Error | null }> {
  state = { err: null as Error | null };
  static getDerivedStateFromError(err: Error) { return { err }; }
  render() {
    return this.state.err ? (
      <div className="callout bad" role="alert"><b>This view crashed.</b><div className="muted" style={{ margin: "4px 0 8px" }}>{this.state.err.message}</div>
        <button className="btn sm" onClick={() => { this.setState({ err: null }); go("overview"); }}>Back to Overview</button></div>
    ) : this.props.children;
  }
}

export default function App() {
  const [view, id, q] = useHash();
  const { data: h, error } = useFetch<Health>("/health", 15000);
  const ratio = h ? h.spend.spent_usd / h.spend.cap_usd : 0;
  return (
    <div className="app">
      <aside className="side">
        <div className="brand">
          <div className="brand-mark"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#fff" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round"><path d="M5 20V5l14 15V5" /></svg></div>
          <div><b>NeuroRoute</b><small>adaptive inference</small></div>
        </div>
        <nav className="nav" aria-label="Main">
          {NAV.map((n) => <a key={n.id} href={`#/${n.id}`} className={view === n.id ? "on" : ""} aria-current={view === n.id ? "page" : undefined}>{n.icon}{n.label}</a>)}
        </nav>
        <div className="side-foot">
          {error ? <span style={{ color: "var(--critical)" }}>✕ API unreachable</span> : h ? (<>
            <div className="row spread"><span>Mode</span><ModeBadge mode={h.mode} readOnly={h.read_only} /></div>
            {!h.read_only && <div><div className="row spread"><span>Spend</span><span className="tnum">${h.spend.spent_usd.toFixed(3)} / ${h.spend.cap_usd.toFixed(2)}</span></div>
              <div style={{ marginTop: 6 }}><Meter value={ratio} label="Spend against cap" color={ratio > 0.8 ? "var(--warning)" : "var(--accent)"} /></div></div>}
          </>) : <span className="faint">connecting…</span>}
        </div>
      </aside>
      <main className="main">
        {h?.read_only && <div className="callout" role="status" style={{ marginBottom: 12 }}>Read-only demo: traces, analytics and benchmark results are real recorded runs. New requests, tuning and benchmark runs are disabled on this deployment.</div>}
        <Boundary key={view}>
          {view === "playground" ? <Playground scenario={q.get("scenario")} /> :
            view === "traces" ? <Traces id={id} /> : view === "analytics" ? <Analytics /> :
            view === "evaluations" ? <Evaluations /> : view === "settings" ? <Settings /> : <Overview />}
        </Boundary>
      </main>
    </div>
  );
}
