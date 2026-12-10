# NeuroRoute

**Adaptive AI inference: estimate each request, plan a model/tool graph, execute it, check confidence, then escalate or stop.**
Built for the SpectoV SNH'26 hackathon, AI track, problem SNH-AI-02.

**Live read-only demo: https://neuroroute-t5n8.onrender.com** (recorded runs and benchmark results; free hosting, so the first load after idle can take up to a minute).

Most AI pipelines run the same expensive chain for every request. NeuroRoute decides per request how much machinery it needs: a cheap model call for an easy question, retrieval for a lesson question, a calculator for arithmetic, and a stronger model plus a verifier only when the request is risky or confidence is low. Every decision is recorded and visible.

![Overview](docs/screenshots/overview.png)

## Results (real providers, deterministic scoring, intervals are 95 % bootstrap)

The default policy, **NeuroRoute** (`adaptive_x`), is the adaptive router plus an independent-family verifier. Three held-out sets, from easiest to hardest to game:

| Set | NeuroRoute | fixed_full (always strong + verifier) | fixed_small (always fast) | Cost vs fixed_full | Latency vs fixed_full |
|---|---:|---:|---:|---:|---:|
| v1 lesson test (40) | 97.5 % | 97.5 % | 92.5 % | -85 % | -41 % |
| v2 lesson test (40 x 2 runs) | 93.8 % | 97.5 % | 87.5 % | -90 % | -42 % |
| Public GSM8K + SQuAD (100) | 92.0 % | 91.0 % | 91.0 % | -95 % | -51 % |

**What this does and does not show.**
- It is far cheaper and faster than the always-strong pipeline, and within the pre-registered 10-point non-inferiority margin of it on all three sets (the margin was registered for `adaptive`, and the same check is applied to the verifier policy). On v2 the interval is -10.0 to 0.0, exactly at the margin.
- It does **not** beat the cheap fixed model on accuracy: on the public slice every policy is within noise (92 / 91 / 91 %), and every interval against a cost-matched random router includes zero. This is a cost and latency result.
- The ablation without the verifier (`adaptive`) was *worse* than a cost-matched random router on the public slice (86 % vs 91 %, interval -10.8 to -0.1). It had no way to tell when its fast answer was wrong. That finding is why the verifier is now the default.
- The verifier policy was first run on the lesson sets after the public run, and was not tuned on them. The public run predates one calculator-routing fix that affected a single case and was not repeated.
- Confidence is not calibrated (held-out AUC about 0.5-0.6), so it is reported as a ranking signal only.

Every figure, with its source and the discarded runs, is in [`docs/NUMBERS.md`](docs/NUMBERS.md) and the Evaluations view. Methodology and limits: [`docs/ai-technical-manifest.md`](docs/ai-technical-manifest.md).

## What it does

- **Estimator + budget classes** (easy / moderate / high-risk): deterministic rules decide tool need, document need, risk and modality.
- **Planner**: scores candidate graphs by expected cost, latency and success and picks the cheapest that meets the class target; rejected candidates and reasons are kept in the trace.
- **LangGraph execution** with one wrapper around every node for timing, retries, token/cost accounting and a hard spend cap.
- **Hybrid retrieval** (dense Gemini embeddings + BM25, reciprocal-rank fusion) with citations and an evidence check.
- **Allow-listed tools**: calculator, UTC date/time (server clock, never model-guessed) and a quiz create/score flow with a server-side answer key.
- **Confidence-gated escalation**: more context, stronger model, verifier, or a safe stop, bounded by rounds, deadline, cost and diminishing returns.
- **Multimodal**: image (vision model) and audio (transcribe, then answer). Missing attachments stop safely instead of guessing.
- **Policy Tuner**: offline replay of recorded benchmark rows tunes confidence thresholds and fits a calibrator on the dev split only; the test split is never tuned on.
- **Compare mode**: run one request through the default policy and the fixed strong+RAG+verifier baseline side by side. Per-request controls (latency, cost, output tokens, risk sensitivity) can only tighten the budget.
- **Live execution stream** (`POST /api/v1/infer/stream`, server-sent events): estimate, plan, each node starting and finishing, confidence and escalation appear in the Playground as they happen.
- **Independent verifier** (default policy `adaptive_x`): a Gemini model checks every non-tool answer produced by an OpenAI model; if it is unavailable the request still completes with "no verdict". The unverified variant stays selectable as the `adaptive` ablation.
- **Controls**: a cost-matched random router and a per-case oracle, computed offline from recorded rows, show whether routing beats chance.
- **Document upload**: attach `.txt`/`.md` files; they become a per-request retriever and are the only evidence for that request.
- **Benchmarks in the UI**: estimate, confirm, then run in the background with live progress; v1 and v2 splits with bootstrap intervals.
- **Semantic cache** (off by default, refused in benchmarks).
- **Web UI**: Overview, Playground, Execution traces (React Flow graph), Routing analytics, Evaluations, Settings / Providers.

| | |
|---|---|
| ![Execution graph](docs/screenshots/execution-graph.png) | ![Evaluations](docs/screenshots/evaluations.png) |
| ![Playground](docs/screenshots/playground-result.png) | ![Analytics](docs/screenshots/analytics.png) |

## Architecture

```mermaid
flowchart LR
  U[Request] --> E[Estimator rules] --> B[Budget class] --> P[Planner: score candidate graphs]
  P --> V[Validate] --> G[LangGraph execution]
  G --> N[Retrieve / Tool / Vision / Transcribe -> Fast or strong model -> Verifier]
  N --> C[Evidence check + confidence]
  C -->|low confidence, budget left| X[Escalate] --> G
  C -->|threshold met or stop rule| R[Response + trace in SQLite]
  R --> T[Policy Tuner offline replay -> policy.json -> Planner]
```

Backend: FastAPI, Pydantic v2, LangGraph, httpx, numpy, SQLite. Frontend: React 19, TypeScript, Vite, React Flow, Recharts.

## Run it

Requires Python 3.14 (3.12+ should work), Node 20+, and your own OpenAI and Gemini API keys. There is no mock provider: with the required models unconfigured the API refuses inference requests (503).

```bash
# backend
cd backend
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
cp .env.example .env        # fill in model refs, keys, prices (names only are committed)
PYTHONPATH=. .venv/bin/uvicorn neuroroute.main:app --port 8000

# frontend (served by the backend at / once built)
cd ../frontend && npm install && npm run build
# or for development: npm run dev  (http://localhost:5173, proxies /api to :8000)
```

Or with Docker (keys via environment, never baked in): `docker build -t neuroroute . && docker run --env-file backend/.env -p 8000:8000 neuroroute`.

**Hosted read-only demo** (`render.yaml`; no API keys, spends nothing): serves the real recorded traces and benchmark results and refuses every write.
`docker run -p 8000:8000 -e NEUROROUTE_READ_ONLY=true -e NEUROROUTE_DB_PATH=/app/data/demo/traces.sqlite3 neuroroute`
(`scripts/make_demo_db.py` rebuilds that trace file from `evals/results/raw.jsonl`).

Open http://127.0.0.1:8000.

## Tests and verification

```bash
scripts/check.sh     # backend tests (91), frontend typecheck + unit tests, production build; all offline
```

Tests use in-process stand-in adapters for the providers; no test result is reported as a benchmark number. Benchmark commands (real providers, spend-capped, always print an estimate first):

```bash
cd backend
PYTHONPATH=. .venv/bin/python -m neuroroute.bench run --split dev --policies adaptive,fixed_full          # dry run
PYTHONPATH=. .venv/bin/python -m neuroroute.bench run --split dev --policies adaptive,fixed_full --yes    # spends
PYTHONPATH=. .venv/bin/python ../evals/measure_scenarios.py 5      # token + latency measurements
```

## Security

- Optional bearer token (`NEUROROUTE_API_TOKEN`) on every `/api/` route, compared in constant time; the UI keeps it in the tab's session storage only.
- `NEUROROUTE_READ_ONLY=true` refuses every write (inference, tuning, cache, benchmarks) and serves recorded traces and results. Use this for any public deployment.
- Per-client rate limit weighted by the model calls an endpoint can start, request-size limits (body and total attachments) enforced before parsing, strict `extra=forbid` request schemas, an allow-listed AST-based calculator (no `eval`), parameterised SQL, path-traversal-safe fixtures.
- A hard spend cap in the model wrapper; provider errors and logs are scrubbed of key material.
- Content-Security-Policy, `X-Frame-Options`, `nosniff`, no-referrer on every response; the container runs as a non-root user.
- Dependency audits (`pip-audit`, `npm audit`) report no known vulnerabilities at the time of writing. Not covered: user accounts, multi-instance rate limiting, TLS (terminate it at a proxy).

## API

Interactive docs at `/docs`.

| Method | Path | Purpose |
|---|---|---|
| POST | `/api/v1/infer` | Run one request through the default policy |
| POST | `/api/v1/infer/stream` | Same, as server-sent events (estimate, plan, nodes, confidence, result) |
| POST | `/api/v1/infer/compare` | Default policy and the fixed strong baseline side by side |
| GET | `/api/v1/traces`, `/api/v1/traces/{id}` | Trace list and one full trace |
| GET | `/api/v1/metrics/summary`, `/api/v1/analytics` | Aggregates over recorded requests |
| GET, POST | `/api/v1/policy`, `/api/v1/policy/tune` | Active policy; offline tuning on the dev split |
| POST | `/api/v1/evaluations/run` | Estimate, then start a benchmark run |
| GET | `/api/v1/evaluations/report`, `/summary`, `/runs/{id}` | Results, per-split summary, run progress |
| GET, POST, DELETE | `/api/v1/cache` | Semantic cache status, toggle, clear |
| GET | `/api/v1/demo/fixtures/{name}` | Image and audio samples for the playground |
| GET | `/health` | Mode, models, spend, read-only flag |

## Repository layout

```
backend/neuroroute/   engine, estimator, planner, orchestrator (LangGraph), rag, tools, confidence, escalation, tuner, bench, cache, store
backend/tests/        91 offline tests
frontend/src/         views, components (ExecutionGraph, TraceDetail, charts)
data/                 synthetic lessons, fixtures, tuned policy.json, embedding cache
evals/                dataset.jsonl, config.json (pre-registered tolerance), results/ (raw rows, summaries, scenarios)
docs/                 AI technical manifest, generated NUMBERS.md, screenshots
```

## Limitations

Synthetic data and a tiny corpus; v1 is saturated, v2 (harder, 2 repeats, bootstrap intervals) has only 40 test cases; confidence does not discriminate (AUC 0.48 on test2) so it is not labelled calibrated; a crude lexical evidence check; OpenAI prices verified, Gemini costs assume the free tier; single-process rate limiter and optional shared bearer token rather than user accounts; uploaded documents limited to text/markdown; distributed execution out of scope. Details: `docs/ai-technical-manifest.md` section L.

No claim is made of an existing integration with SpectoV or any other company.
