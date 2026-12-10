import type { ReactNode } from "react";
import { Bar, BarChart, CartesianGrid, Cell, ComposedChart, Line, LineChart, ResponsiveContainer, Scatter, Tooltip, XAxis, YAxis } from "recharts";

export const Tip = ({ active, payload, label, fmt }: { active?: boolean; payload?: { name?: string; value?: number | string; color?: string; payload?: Record<string, unknown> }[]; label?: string; fmt?: (v: number) => string }) =>
  active && payload?.length ? (
    <div className="tip">
      <b>{label ?? (payload[0].payload?.name as string)}</b>
      {payload.map((p, i) => <div key={i} className="muted">{p.name}: <span style={{ color: "var(--text)" }}>{typeof p.value === "number" && fmt ? fmt(p.value) : p.value}</span></div>)}
    </div>
  ) : null;

const axis = { stroke: "#3a3b40", tickLine: false, axisLine: { stroke: "#2b2c30" } } as const;

/** Horizontal bars, one color per entity (color follows the entity, never the rank). Direct labels on the axis. */
export function HBars({ data, fmt, height, domain }: { data: { name: string; value: number; color: string }[]; fmt: (v: number) => string; height?: number; domain?: [number, number] }) {
  return (
    <ResponsiveContainer width="100%" height={height ?? Math.max(120, data.length * 34 + 20)}>
      <BarChart data={data} layout="vertical" margin={{ left: 4, right: 76, top: 4, bottom: 4 }} barCategoryGap={8}>
        <XAxis type="number" hide domain={domain ?? [0, "dataMax"]} />
        <YAxis type="category" dataKey="name" width={132} {...axis} axisLine={false} tick={{ fill: "#c9cacf", fontSize: 12 }} />
        <Tooltip cursor={{ fill: "rgba(255,255,255,.04)" }} content={<Tip fmt={fmt} />} />
        <Bar dataKey="value" name="value" barSize={14} radius={[0, 4, 4, 0]} isAnimationActive={false}
          label={{ position: "right", formatter: (v: unknown) => fmt(Number(v)), fill: "#efefef", fontSize: 12 }}>
          {data.map((d) => <Cell key={d.name} fill={d.color} />)}
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  );
}

export function Columns({ data, color = "var(--s1)", fmt = (v) => String(v), height = 190 }: { data: { name: string; value: number }[]; color?: string; fmt?: (v: number) => string; height?: number }) {
  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={data} margin={{ top: 18, right: 8, left: -18, bottom: 0 }} barCategoryGap={6}>
        <CartesianGrid vertical={false} stroke="#232427" />
        <XAxis dataKey="name" {...axis} interval={0} />
        <YAxis {...axis} axisLine={false} allowDecimals={false} />
        <Tooltip cursor={{ fill: "rgba(255,255,255,.04)" }} content={<Tip fmt={fmt} />} />
        <Bar dataKey="value" name="count" fill={color} radius={[4, 4, 0, 0]} isAnimationActive={false} maxBarSize={44}
          label={{ position: "top", fill: "#efefef", fontSize: 11.5, formatter: (v: unknown) => (Number(v) ? fmt(Number(v)) : "") }} />
      </BarChart>
    </ResponsiveContainer>
  );
}

export function Trend({ data, dataKey, color = "var(--s1)", fmt, height = 170 }: { data: Record<string, unknown>[]; dataKey: string; color?: string; fmt: (v: number) => string; height?: number }) {
  return (
    <ResponsiveContainer width="100%" height={height}>
      <LineChart data={data} margin={{ top: 8, right: 14, left: 4, bottom: 0 }}>
        <CartesianGrid vertical={false} stroke="#232427" />
        <XAxis dataKey="i" {...axis} hide />
        <YAxis {...axis} axisLine={false} tickFormatter={fmt} width={64} />
        <Tooltip content={<Tip fmt={fmt} />} labelFormatter={(i) => `request #${Number(i) + 1}`} />
        <Line type="linear" dataKey={dataKey} name={dataKey} stroke={color} strokeWidth={2} dot={{ r: 3, fill: color, stroke: "#161719", strokeWidth: 2 }} activeDot={{ r: 5 }} isAnimationActive={false} connectNulls={false} />
      </LineChart>
    </ResponsiveContainer>
  );
}

export const Legend = ({ items }: { items: { label: string; color: string }[] }) => (
  <div className="legend">{items.map((i) => <span key={i.label}><i style={{ background: i.color }} />{i.label}</span>)}</div>
);
export const ChartCard = ({ title, sub, children }: { title: string; sub?: string; children: ReactNode }) => (
  <section className="card"><header><div><h2>{title}</h2>{sub && <div className="muted small">{sub}</div>}</div></header>{children}</section>
);

/** Cost (x) against success (y). Points are policies (color follows the entity); the dashed line is the cost-matched
 *  random-router frontier built from the two fixed pipelines; the hollow marker is the per-case oracle. */
export function Frontier({ points, curve, oracle, fmtCost }: {
  points: { name: string; cost: number; success: number; color: string }[]; curve: { cost: number; success: number }[];
  oracle?: { cost: number; success: number }; fmtCost: (v: number) => string }) {
  const all = [...points, ...curve, ...(oracle ? [oracle] : [])];
  const lo = Math.max(0, Math.min(...all.map((p) => p.success)) - 0.05);
  return (
    <ResponsiveContainer width="100%" height={300}>
      <ComposedChart margin={{ top: 12, right: 24, left: 0, bottom: 18 }}>
        <CartesianGrid stroke="#232427" />
        <XAxis type="number" dataKey="cost" name="cost / request" {...axis} tickFormatter={(v: number) => fmtCost(v)} domain={[0, "dataMax"]}
          label={{ value: "mean cost per request (lower is better)", position: "insideBottom", offset: -8, fill: "#9a9ba1", fontSize: 11.5 }} />
        <YAxis type="number" dataKey="success" name="task success" {...axis} axisLine={false} domain={[lo, 1]} tickFormatter={(v: number) => `${Math.round(v * 100)}%`} width={44} />
        <Tooltip cursor={{ strokeDasharray: "3 3" }} content={({ active, payload }) => active && payload?.length ? (
          <div className="tip"><b>{String(payload[0].payload.name ?? "random router")}</b>
            <div className="muted">success: <span style={{ color: "var(--text)" }}>{(Number(payload[0].payload.success) * 100).toFixed(1)}%</span></div>
            <div className="muted">cost: <span style={{ color: "var(--text)" }}>{fmtCost(Number(payload[0].payload.cost))}</span></div></div>) : null} />
        <Line data={curve} dataKey="success" type="linear" stroke="#6b6c74" strokeDasharray="5 4" dot={false} isAnimationActive={false} legendType="none" />
        {points.map((p) => <Scatter key={p.name} name={p.name} data={[p]} fill={p.color} stroke="#16171a" strokeWidth={2} isAnimationActive={false} shape="circle" />)}
        {oracle && <Scatter name="oracle" data={[{ ...oracle, name: "Oracle (per-case best of the two fixed pipelines)" }]} fill="none" stroke="#efefef" strokeWidth={2} isAnimationActive={false} shape="diamond" />}
      </ComposedChart>
    </ResponsiveContainer>
  );
}
