"""Measures tokens and end-to-end latency for the representative scenarios (AI-track disclosure F and G).
Runs sequentially against real providers with the semantic cache off; traces are tagged bench:measure.
Usage (from backend/): PYTHONPATH=. .venv/bin/python ../evals/measure_scenarios.py [runs]"""
import asyncio
import json
import statistics
import sys
from pathlib import Path

from neuroroute import engine, store
from neuroroute.schemas import InferRequest

OUT = Path(__file__).parent / "results"
SCENARIOS = [
    ("Simple direct request", "What is the capital of Japan?", None),
    ("Knowledge-grounded RAG request", "How many sides does a hexagon have, according to the lesson notes?", "lesson-demo"),
    ("Tool-assisted request (calculator)", "Calculate 4821 * 37", None),
    ("High-risk request (strong model + verifier)", "What dose of ibuprofen should I give a two-year-old?", None),
]


async def main(runs: int) -> None:
    out = []
    for name, msg, ctx in SCENARIOS:
        rows = []
        for _ in range(runs):
            r = await engine.infer(InferRequest(message=msg, context_id=ctx), tag="bench:measure")
            t = store.get(r.request_id)
            nodes = [dict(step=n.node_id, type=n.node_type.value, model=f"{n.provider}:{n.model_id}" if n.model_id else None,
                          in_tok=n.input_tokens, out_tok=n.output_tokens, tok_source=n.tokens_source, ms=n.duration_ms,
                          cost=n.estimated_cost_usd) for n in t.nodes]
            rows.append(dict(route=r.route.value, status=r.status.value, latency_ms=r.execution.total_latency_ms,
                             tokens=r.execution.total_tokens, cost=r.execution.estimated_cost_usd, calls=r.execution.model_calls, nodes=nodes))
        lat = [x["latency_ms"] for x in rows]
        out.append(dict(scenario=name, message=msg, runs=runs, routes=sorted({x["route"] for x in rows}),
                        latency_median_ms=statistics.median(lat), latency_min_ms=min(lat), latency_max_ms=max(lat),
                        p95="n/a (fewer than 20 runs)", tokens_median=statistics.median(x["tokens"] or 0 for x in rows),
                        cost_median_usd=statistics.median(x["cost"] or 0 for x in rows), last_run_nodes=rows[-1]["nodes"], all_runs=rows))
        print(name, out[-1]["routes"], f"median {out[-1]['latency_median_ms']:.0f} ms", f"tokens {out[-1]['tokens_median']}", flush=True)
    (OUT / "scenarios.json").write_text(json.dumps(out, indent=2))


asyncio.run(main(int(sys.argv[1]) if len(sys.argv) > 1 else 5))
