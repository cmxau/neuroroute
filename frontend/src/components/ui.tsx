import type { ReactNode } from "react";
import { routeMeta, statusMeta } from "../lib";

export const RouteChip = ({ route }: { route: string }) => {
  const m = routeMeta(route);
  return <span className="chip" title={m.blurb}><i style={{ background: m.color }} />{m.label}</span>;
};
export const StatusChip = ({ status, label }: { status: string; label?: string }) => {
  const m = statusMeta(status);
  return <span className="chip status" style={{ color: m.color, borderColor: m.color }}><span aria-hidden>{m.icon}</span>{label ?? m.label}</span>;
};
export const ModeBadge = ({ mode, readOnly }: { mode: string; readOnly?: boolean }) =>
  readOnly ? <span className="badge real">recorded runs</span>
    : mode === "real_provider" ? <span className="badge real">real providers</span> : <span className="badge warn">not configured</span>;

export const Stat = ({ k, v, s }: { k: string; v: ReactNode; s?: ReactNode }) => (
  <div className="stat"><div className="k">{k}</div><div className="v">{v}</div>{s && <div className="s">{s}</div>}</div>
);
export const Meter = ({ value, color, label }: { value: number; color?: string; label?: string }) => (
  <div className="meter" role="meter" aria-valuenow={Math.round(value * 100)} aria-valuemin={0} aria-valuemax={100} aria-label={label}>
    <i style={{ width: `${Math.max(0, Math.min(1, value)) * 100}%`, background: color }} />
  </div>
);
export const Spinner = () => <span className="spin" role="status" aria-label="Loading" />;
export const Empty = ({ icon = "∅", title, children }: { icon?: string; title: string; children?: ReactNode }) => (
  <div className="empty"><div className="art" aria-hidden>{icon}</div><b style={{ color: "var(--text)" }}>{title}</b>{children}</div>
);
export const ErrorBox = ({ error, onRetry }: { error: string; onRetry?: () => void }) => (
  <div className="callout bad" role="alert">
    <b>Something went wrong.</b>
    <div className="muted" style={{ margin: "4px 0 8px" }}>{error}</div>
    {onRetry && <button className="btn sm" onClick={onRetry}>Retry</button>}
  </div>
);
export const Loading = ({ rows = 3 }: { rows?: number }) => (
  <div className="stack" aria-busy>{Array.from({ length: rows }, (_, i) => <div key={i} className="skel" style={{ height: 54 }} />)}</div>
);
export const PageHead = ({ title, sub, children }: { title: string; sub?: string; children?: ReactNode }) => (
  <div className="page-head"><div><h1>{title}</h1>{sub && <p>{sub}</p>}</div><div className="row">{children}</div></div>
);

const I = (d: string) => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden><path d={d} /></svg>
);
export const Icons = {
  overview: I("M3 12l9-8 9 8M5 10v10h14V10"),
  playground: I("M5 3l14 9-14 9V3z"),
  traces: I("M4 6h16M4 12h10M4 18h13"),
  analytics: I("M4 20V10M10 20V4M16 20v-7M22 20H2"),
  evals: I("M9 11l3 3 8-8M20 12v7a2 2 0 01-2 2H6a2 2 0 01-2-2V7a2 2 0 012-2h9"),
  settings: I("M12 15a3 3 0 100-6 3 3 0 000 6zM19.4 15a1.7 1.7 0 00.3 1.8l.1.1a2 2 0 11-2.8 2.8l-.1-.1a1.7 1.7 0 00-1.8-.3 1.7 1.7 0 00-1 1.5V21a2 2 0 11-4 0v-.1a1.7 1.7 0 00-1.1-1.5 1.7 1.7 0 00-1.8.3l-.1.1a2 2 0 11-2.8-2.8l.1-.1a1.7 1.7 0 00.3-1.8 1.7 1.7 0 00-1.5-1H3a2 2 0 110-4h.1a1.7 1.7 0 001.5-1.1 1.7 1.7 0 00-.3-1.8l-.1-.1a2 2 0 112.8-2.8l.1.1a1.7 1.7 0 001.8.3H9a1.7 1.7 0 001-1.5V3a2 2 0 114 0v.1a1.7 1.7 0 001 1.5 1.7 1.7 0 001.8-.3l.1-.1a2 2 0 112.8 2.8l-.1.1a1.7 1.7 0 00-.3 1.8V9a1.7 1.7 0 001.5 1H21a2 2 0 110 4h-.1a1.7 1.7 0 00-1.5 1z"),
};
