import { describe, expect, it } from "vitest";
import { buildGraph } from "../components/ExecutionGraph";
import { fmtMs, fmtPct, fmtUsd, short, termLabel } from "../lib";
import type { Trace } from "../types";

describe("formatters", () => {
  it("never invents unknown values", () => {
    expect(fmtUsd(null)).toBe("unknown");
    expect(fmtMs(undefined)).toBe("n/a");
    expect(fmtPct(null)).toBe("n/a");
  });
  it("formats magnitudes", () => {
    expect(fmtUsd(0)).toBe("$0");
    expect(fmtUsd(0.00038)).toBe("$0.00038");
    expect(fmtUsd(0.5)).toBe("$0.500");
    expect(fmtMs(850)).toBe("850 ms");
    expect(fmtMs(1500)).toBe("1.50 s");
    expect(fmtPct(0.975)).toBe("97.5%");
    expect(short("req_abcdef1234")).toBe("abcdef12");
    expect(termLabel("something_new")).toBe("something_new");
  });
});

describe("buildGraph", () => {
  const rec = (node_id: string, status = "succeeded") => ({ node_id, status, duration_ms: 5, estimated_cost_usd: 0, model_id: null, component: node_id });
  const trace = {
    plan: { nodes: [
      { id: "retrieve", depends_on: [], purpose: "r" }, { id: "generate", depends_on: ["retrieve"], purpose: "g" },
      { id: "evaluate", depends_on: ["generate"], purpose: "e" }] },
    nodes: [rec("estimate"), rec("retrieve"), rec("generate"), rec("evaluate")],
  } as unknown as Trace;

  it("draws planned nodes and dependency edges from recorded data", () => {
    const g = buildGraph(trace, null);
    expect(g.nodes.map((n) => n.id)).toEqual(expect.arrayContaining(["estimate", "retrieve", "generate", "evaluate"]));
    expect(g.edges.map((e) => e.id)).toContain("retrieve->generate");
  });
  it("shows planned nodes without a record as skipped, never as succeeded", () => {
    const t = { ...trace, nodes: [rec("estimate")] } as unknown as Trace;
    expect(buildGraph(t, null).nodes.find((n) => n.id === "generate")?.data.status).toBe("skipped");
  });
  it("marks the selected node", () => {
    expect(buildGraph(trace, "generate").nodes.find((n) => n.id === "generate")?.data.selected).toBe(true);
  });
});

import { parseSse } from "../lib";
describe("parseSse", () => {
  it("returns complete events and keeps the unfinished tail", () => {
    const a = parseSse('data: {"type":"plan"}\n\ndata: {"type":"no');
    expect(a.events).toEqual([{ type: "plan" }]);
    const b = parseSse(a.rest + 'de"}\n\n');
    expect(b.events).toEqual([{ type: "node" }]);
    expect(b.rest).toBe("");
  });
});
