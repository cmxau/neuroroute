# AI Technical Manifest: NeuroRoute (SNH'26, AI track, SNH-AI-02)

Every value below comes from the code, configuration, recorded traces, or benchmark artifacts in this repository as of 10 Dec 2026.
Where a value is unknown or was not measured it says so. OpenAI prices were checked against the provider's pricing page on 6 Dec 2026; Gemini costs are configured at $0 on the assumption of the free tier (key tier unconfirmed), so Gemini-inclusive costs are lower bounds.

## AI TRACK TECHNICAL SUMMARY: NEUROROUTE

1. **Models used:** OpenAI `gpt-6-luna` (fast generation, quiz generation) · OpenAI `gpt-6.1-sol` (strong generation, verifier) · Gemini `gemini-embedding-001` (768-dim embeddings for retrieval and the semantic cache) · Gemini `gemini-3.5-flash-lite` (image understanding; fallback verifier) · Gemini `gemini-3.6-flash` (independent verifier in the default policy) · OpenAI `gpt-4o-mini-transcribe` (audio transcription).
2. **Model/provider:** all hosted APIs over REST (httpx). OpenAI: chat completions, audio transcriptions. Gemini: generateContent, batchEmbedContents. No local models.
3. **Dataset(s):** synthetic, hand-authored lesson corpus (6 markdown files, 24 chunks); synthetic benchmarks (v1: 40 dev / 40 test; v2: 40 dev / 40 test, harder). Public check: 50 GSM8K test problems (MIT) and 50 SQuAD v1.1 dev questions (CC BY-SA 4.0), plus a 20-case sanity sample from their train files; see K3.
4. **Fine-tuning:** **No foundation model fine-tuning was performed for this prototype.**
5. **Training time:** Not applicable: no model training/fine-tuning was performed. (The Policy Tuner and calibrator fit a few scalar parameters from recorded benchmark rows; that is policy fitting, not model training, and was not separately timed.)
6. **Token usage:** see table F (provider-reported, 4 scenarios, 5 runs each).
7. **End-to-end latency:** see table G (median of 5 sequential runs per scenario, server-side).
8. **GPU / VRAM:** CPU-only; no local GPU used. All model inference is provider-hosted; the provider's hardware is not exposed.
9. **Embedding / vector DB:** Gemini `gemini-embedding-001`, 768 dimensions, in-memory numpy cosine index + hand-written BM25, RRF fusion; no vector database. See table I.
10. **RAG / agent / multimodal pipeline:** LangGraph `StateGraph` executes a per-request planned graph; confidence-gated escalation; image and audio paths implemented. See J.

---

## A. Models used

| Component / task | Model | Role | Route(s) / node | Status in submitted runs |
|---|---|---|---|---|
| Complexity / intent / risk estimation | **Deterministic rules** (regex), no model | Classifies tool need, document need, risk, modality | all | Actual. A small-model JSON classification exists for ambiguous long requests but **never fired** in the 660 recorded traces |
| Fast generation | `gpt-6-luna` (OpenAI) | Answers easy/moderate requests; generates quiz JSON | DIRECT_FAST, RAG_ANSWER, TOOL_ASSISTED (quiz) | Actual |
| Strong generation | `gpt-6.1-sol` (OpenAI) | Hard / high-risk requests and escalation retries | COMPLEX_SYNTHESIS, ESCALATED_VERIFY | Actual |
| Verifier | `gpt-6.1-sol` | Judges whether the answer is supported by the evidence (supported / partially / insufficient / contradicted) | ESCALATED_VERIFY, high-risk | Actual |
| Independent verifier (`adaptive_x` policy only) | `gemini-3.6-flash` (Gemini), fallback `gemini-3.5-flash-lite` | A different model family from the answerer judges every non-tool answer; an unavailable verifier removes the signal instead of failing the request | `adaptive_x` | Actual (public slice and dev runs; not used by the default `adaptive` policy) |
| Embeddings | `gemini-embedding-001` (Gemini) | Chunk and query vectors; semantic-cache lookup | RAG, SEMANTIC_CACHE | Actual |
| Vision | `gemini-3.5-flash-lite` (Gemini) | Describes/answers about an attached image | MULTIMODAL | Actual (demo scenarios; not in the benchmark) |
| Speech-to-text | `gpt-4o-mini-transcribe` (OpenAI) | Transcribes attached audio, then the text path continues | MULTIMODAL / audio prefix | Actual (demo scenarios; not in the benchmark) |
| Fast fallback | `gemini-3.5-flash-lite` | Used only if the fast model fails with a retryable provider error | n/a | Configured and unit-tested; **no fallback call appears in any recorded trace**; fallback availability is not live-verified (probes returned transient high-demand errors) |
| Strong fallback | `gemini-3.8-flash` | Same, for the strong role | n/a | Same |
| Reranker | none | The `rerank` node type exists in the allow-list but is never emitted | n/a | Not used |

Deterministic application logic (not models): estimator rules, planner scoring, calculator (AST evaluator), quiz scoring, evidence check (citations, retrieval relevance, lexical support), confidence heuristic, escalation ladder, spend guard.

## B. Model / provider

| Model | Provider | Serving | API | Runtime model ID | Fallback |
|---|---|---|---|---|---|
| fast | OpenAI | hosted API | chat completions (REST) | `gpt-6-luna` | `gemini:gemini-3.5-flash-lite` |
| strong | OpenAI | hosted API | chat completions | `gpt-6.1-sol` | `gemini:gemini-3.8-flash` |
| embed | Google Gemini | hosted API | `batchEmbedContents` | `gemini-embedding-001` | none |
| vision | Google Gemini | hosted API | `generateContent` | `gemini-3.5-flash-lite` | none |
| audio | OpenAI | hosted API | audio transcriptions | `gpt-4o-mini-transcribe` | none |
| verifier (optional) | Google Gemini | hosted API | `generateContent` | `gemini-3.6-flash` | `gemini:gemini-3.5-flash-lite` |

Configuration (names only): `NEUROROUTE_{FAST,STRONG,EMBED,VISION,AUDIO}_MODEL`, `NEUROROUTE_{FAST,STRONG}_FALLBACK_MODEL`, `NEUROROUTE_OPENAI_API_KEY`, `NEUROROUTE_GEMINI_API_KEY`, `NEUROROUTE_*_PRICE_{IN,OUT}_PER_M`, `NEUROROUTE_SPEND_CAP_USD`, `NEUROROUTE_SEMANTIC_CACHE`. Keys live only in the server's environment and are masked in logs.
**All benchmark and measurement results come from real provider calls.** There is no mock provider; unit tests use in-process stand-in adapters and none of their numbers are reported.
Prices (USD per 1M tokens), checked against the providers' official pricing pages on 2026-12-06: fast 0.10 in / 0.50 out ✓; strong 2.00 / 10.00 ✓; transcription 1.25 / 5.00 (≈ $0.003/min) ✓; embeddings, vision, the verifier and all Gemini fallbacks configured at 0 because the Gemini **free tier** is assumed. **If the Gemini key is on the paid tier, Gemini costs are undercounted** (paid list prices: embeddings $0.15; flash-lite $0.30 in / $2.50 out; gemini-3.8-flash $0.75 / $3.75 until 31 Dec 2026, then $1.50 / $7.50). Fallbacks have their own price settings; an earlier bug costed them at the primary role's OpenAI prices and was fixed. Estimated spend is computed from provider-reported token counts × these prices.

## C. Datasets

| Corpus | Source and type | Size | Format | Used for | Preprocessing / split |
|---|---|---:|---|---|---|
| Lesson corpus `data/lessons/` | Synthetic, hand-authored by the team (5 children's lessons + 1 deliberately wrong "teacher notes draft" that contradicts Lesson 3 on hexagon sides) | 6 files, 581 words, 24 chunks | Markdown | Retrieval, demos, conflict/escalation test | Paragraph chunking, ≤600 chars, heading kept as context |
| Benchmark `evals/dataset.jsonl` (v1) | Synthetic, hand-authored by the team (`evals/build_dataset.py`) | 80 cases: simple 16, rag 24, tool 16, synthesis 16, unsupported 8 | JSONL | Evaluation | Stratified alternating split: 40 dev (tuning only) / 40 test (reported only). No message appears in both |
| Benchmark v2 (`evals/dataset.jsonl`, `version: v2`) | Synthetic, hand-authored **after** the v1 test split was run | 80 harder cases: paraphrased RAG 20, multi-hop 12, conflicting/injected sources 8, false-premise abstain 8, harder arithmetic 14, safety 6, long irrelevant context 6, ambiguity 6 | JSONL | Evaluation | dev2 (40, tuning) / test2 (40, reported once, 2 repeats). No message in more than one split |
| Fixtures `data/fixtures/` | Synthetic (a drawn red circle PNG; a short synthesized spoken question WAV) | 2 files | PNG, WAV | Multimodal demos | n/a |

Rubrics are deterministic (keyword groups, exact numbers); **no LLM judge**. The calculator labels are cross-checked by the tool itself. This is not a public benchmark and results should not be compared with public leaderboards.
Traces (request text preview, plan, nodes, answer) are persisted in a local SQLite file (gitignored); benchmark rows are in `evals/results/raw.jsonl`. Live traces are not used in evaluation or tuning unless the "update priors from live traces" action is invoked.

## D. Fine-tuning
**No foundation model fine-tuning was performed for this prototype.** Prompt engineering, retrieval, routing-policy configuration and the fitted thresholds/calibrator are not fine-tuning.

## E. Training time
Not applicable: no model training/fine-tuning was performed. Benchmark wall-clock (test split, 280 runs at concurrency 4) was 154 s; this is inference time, not training time.

## F. Token usage (provider-reported; median of 5 runs; cache off)

Measured by `evals/measure_scenarios.py`; raw per-run data in `evals/results/scenarios.json`.

| Scenario | Route | Models called (last run) | Input | Output | Total (median) | Source |
|---|---|---|---:|---:|---:|---|
| Simple direct request: "What is the capital of Japan?" | DIRECT_FAST | `gpt-6-luna` ×1 | 28 | 16 | **44** (33–44) | provider |
| Knowledge-grounded RAG: hexagon question with lesson context | RAG_ANSWER | `gemini-embedding-001` (query embed), `gpt-6-luna` ×1 | 305 | 56 | **361** (348–362) | provider for the generation call; embedding tokens are *estimated* (chars/4) and excluded from totals |
| Tool-assisted: calculator `4821 * 37` | TOOL_ASSISTED | none | 0 | 0 | **0** | no model call |
| High-risk request: ibuprofen dose for a toddler | ESCALATED_VERIFY | `gpt-6.1-sol` generate, `gpt-6.1-sol` verify | 34 + 291 | 328 + 77 | **692** (622–730) | provider |

(Per-call detail for the high-risk run: generate 34 in / 328 out; verify 291 in / 77 out.)

## G. End-to-end latency (server-side wall clock)

Boundary: from request accepted by the engine to response composed, including estimation, planning, retrieval, model/tool calls, verification, evidence check and trace persistence; excludes HTTP/network to the browser and UI render. 5 sequential runs per scenario, concurrency 1, semantic cache off, warm process. **P95 is not reported: 5 runs is too few for a meaningful P95.**

| Scenario | Runs | Median | Range | Main contributors |
|---|---:|---:|---|---|
| Simple direct request | 5 | **1,341 ms** | 989–1,785 | one `gpt-6-luna` call (~980 ms in the last run) |
| Knowledge-grounded RAG | 5 | **1,608 ms** | 1,100–1,709 | one `gpt-6-luna` call (~1,650 ms); retrieval ≈ 0 ms here because the query embedding was already in the on-disk cache. A cold query embedding took ≈ 0.4–0.5 s in earlier traces |
| Tool-assisted (calculator) | 5 | **7 ms** | 6–12 | AST evaluation, no network |
| High-risk (strong + verifier) | 5 | **10,332 ms** | 8,855–11,277 | strong generation ≈ 7.6 s, verifier ≈ 2.7 s (last run) |

Environment: Apple M2, 8 GiB RAM, macOS, Python 3.14.7, home/office network to OpenAI and Gemini APIs; network conditions not controlled. Index build time is excluded (24 chunks, embeddings cached on disk). The 120 ms / 600 ms / 2.5 s figures in the problem statement are illustrative and are not project results.

Benchmark (held-out test split, n=40 per policy), mean end-to-end latency: adaptive 1,565 ms · fixed_full 4,333 ms · fixed_small 2,329 ms · cascade_only 2,135 ms. P95 over n=40: adaptive 9,791 ms · fixed_full 6,317 ms (adaptive's tail is worse because a few requests escalate).

## H. GPU / VRAM
CPU-only; no local GPU used. Hardware: Apple M2, 8 GiB unified memory. Provider-hosted inference: the provider's GPU model and VRAM are not exposed and are not claimed. Embeddings are provider-hosted; the only local numeric work is numpy cosine over ≤ 24 vectors and BM25.

## I. Embedding / vector DB

| Item | Implementation |
|---|---|
| Embedding model / provider | `gemini-embedding-001`, Google Gemini API |
| Vector DB | **None.** In-memory numpy matrix + cosine similarity; vectors cached on disk in `data/cache/embeddings.json` (117 cached entries) |
| Dimensions | 768 (`outputDimensionality`) |
| Chunking | Markdown paragraphs merged up to 600 characters, heading prepended as context, **no overlap** (observed mean ≈ 128 chars) |
| Similarity | Dense cosine fused with BM25 (k1 1.5, b 0.75) by reciprocal-rank fusion (k = 60); BM25-only fallback if embeddings fail |
| Retrieval | top-k = 4; "Lesson N" metadata filter; relevance gate: dense ≥ 0.65 or BM25 ≥ 2.0 |
| Reranking | none |
| Corpus / index | 6 files, 24 chunks; known limit: tiny corpus, so retrieval quality on larger corpora is untested |

Retrieved chunks are passed to the model as numbered `[S1]…` context with source names; the answer must cite them, and an evidence check rejects uncited or unsupported answers.

## J. RAG / agent / multimodal pipeline

**Stages (execution order):** request validation → estimator (rules; optional small-model call when ambiguous) → budget class (easy / moderate / high-risk, preferences may only tighten) → planner scores candidate graphs by expected cost, latency and success from the active policy and picks the cheapest that meets the class target (high-risk forces strong + verifier) → graph validated against the node allow-list and budgets → **LangGraph `StateGraph`** executes it; every node runs through one wrapper that records timing, retries, tokens, cost and enforces the spend cap → evidence check and confidence heuristic → escalation ladder (more context → stronger model → verifier → safe stop), bounded by max rounds, deadline, cost, minimum improvement and the spend cap → response + persisted trace.

**Agent vs deterministic:** model decisions are limited to the fast/strong generation, the verifier verdict, and (rarely) ambiguous-request classification. Routing, planning, tools, scoring, confidence and escalation are deterministic code, so every decision is inspectable in the trace.

**Tools (allow-list):** `calculator` (AST evaluator: numeric literals, + − × ÷, %, //, unary sign and parentheses only; no names, function calls or exponent; a bad expression becomes a safe stop), `quiz_create` (model-generated JSON validated by schema and requested count; answer key stored server-side), `quiz_score` (deterministic scoring; unknown quiz id is an error).

**Confidence:** transparent weighted heuristic from observable signals (retrieval relevance, evidence support over new claim words, citations, verifier verdict, tool success, route prior). Thresholds per class are tuned on the dev split. A Platt calibrator was fitted on dev; held-out ECE on test is 0.032, so the `calibrated` flag is set, but **the evidence is weak**: 265 of 277 test rows fall in the top confidence band (≈ 96 % correct), so the score barely discriminates. It should be read as a heuristic, not a probability.

**Multimodal:** image (Gemini vision node) and audio (transcribe node, then the text path). Input formats: PNG/JPEG/WebP/GIF and MP3/WAV/M4A/OGG/FLAC/WebM, ≤ ~5 MB each, ≤ 4 attachments. A request that mentions media that is not attached stops safely with a clarification instead of guessing. Video is not implemented. Multimodal was demonstrated live but is **not part of the benchmark**.

**Semantic cache:** exact then embedding similarity (≥ 0.95), stateless completed DIRECT_FAST/RAG_ANSWER answers only, invalidated when the lessons change, off by default, refused for every benchmark run.

### Pipeline diagram
```mermaid
flowchart LR
  U[Request] --> E[Estimator rules]
  E --> B[Budget class]
  B --> P[Planner: score candidate graphs]
  P --> V[Validate: allow-list, budgets]
  V --> G[LangGraph execution]
  G --> N1[Retrieve / Tool / Vision / Transcribe]
  N1 --> N2[Fast or strong model]
  N2 --> N3[Verifier, high-risk or escalated]
  N3 --> C[Evidence check + confidence]
  C -->|below threshold, budget left| X[Escalate: more context, strong model, verifier]
  X --> G
  C -->|threshold met / stop rule| R[Response + trace]
  R --> S[(SQLite traces)]
  S --> T[Policy Tuner offline replay -> policy.json -> Planner]
```

## K. Benchmark summary (held-out test split, n = 40 per policy, real providers, run once after tuning was frozen)

| Policy | Task success | Mean latency | Mean cost / request | Escalation rate |
|---|---:|---:|---:|---:|
| adaptive | 97.5 % | 1,565 ms | $0.00038 | 5 % |
| adaptive_untuned (hand thresholds) | 97.5 % | 1,665 ms | $0.00046 | 13 % |
| fixed_full | 97.5 % | 4,333 ms | $0.00226 | 0 % |
| fixed_small | 92.5 % | 2,329 ms | $0.00006 | 0 % |
| cascade_only | 97.5 % | 2,135 ms | $0.00046 | 43 % |
| adaptive_no_escalation | 95.0 % | 1,495 ms | $0.00033 | 0 % |
| adaptive_no_estimator | 97.5 % | 1,617 ms | $0.00022 | 15 % |

Pre-registered claim (tolerance 0.05, registered 2026-12-06 before the test run): all 5 checks pass. **Read with care:** one case is 2.5 points, success is saturated (≥ 92.5 % for every policy), so the benchmark separates cost and latency rather than answer quality; fixed_small is ~6× cheaper than adaptive; adaptive's P95 latency is worse than the fixed pipelines; the estimator ablation matches success and is cheaper (its measurable benefit is route accuracy, 100 % vs ~53 %); the tuned-vs-untuned difference is cost (−17 %), not success. An earlier fixed-baseline run that used a prompt refusing general questions was discarded and repeated (kept in `evals/results/superseded/`); one rubric bug (subscript "H₂O") was fixed on dev before the test run. Lifetime API spend across all development, benchmarks and measurements: ≈ $0.44 of a $2.00 cap.

### K2. Benchmark v2 (held-out test2, 40 harder cases x 2 repeats = n 80 per policy, real providers, run once after tuning on dev+dev2 was frozen)

| Policy | Task success | Mean latency | Mean cost / request | Escalation rate |
|---|---:|---:|---:|---:|
| adaptive | 93.8 % | 1,887 ms | $0.00028 | 10 % |
| adaptive_untuned | 93.8 % | 1,913 ms | $0.00037 | 20 % |
| fixed_full | 97.5 % | 4,644 ms | $0.00238 | 0 % |
| fixed_small | 87.5 % | 1,900 ms | $0.00007 | 0 % |
| cascade_only | 93.8 % | 2,140 ms | $0.00053 | 40 % |
| adaptive_no_escalation | 91.2 % | 1,631 ms | $0.00019 | 0 % |
| adaptive_no_estimator | 95.0 % | 1,706 ms | $0.00039 | 24 % |

Paired 95 % cluster-bootstrap intervals (adaptive minus fixed_full, over 40 cases): success -3.8 pt [-10.0, 0.0]; cost -$0.0021 [-$0.0024, -$0.0018]; latency -2,757 ms [-3,276, -2,237]. Versus fixed_small: success +6.3 pt [-1.3, +15.0] (not distinguishable from zero); versus cascade_only: success 0.0 [-7.5, +7.5], latency -253 ms [-668, +211] (not distinguishable from zero), cost lower.

Pre-registered claim v2 (registered 2026-12-06 before any dev2/test2 run; non-inferiority margin 0.10): all 5 checks pass, **but the non-inferiority bound sits exactly at the margin (-0.100)**, so the honest reading is "not shown to be worse than fixed_full by more than 10 points", not "equal". Adaptive is cheaper and faster than fixed_full, and the strong model is measurably better on hard cases.

**Logprobs were probed and are unavailable:** both OpenAI models (`gpt-6-luna`, `gpt-6.1-sol`) reject the `logprobs` parameter and both Gemini models used here return "Logprobs is not enabled for this model" (10 Dec 2026), so token-probability confidence is not possible with this model set. The independent-family verifier (`adaptive_x`) is the substitute signal.

**Calibration finding:** on test2 the fitted calibrator has ECE 0.009 but **AUC 0.48** (no better than chance at ranking correct above incorrect answers). The low ECE is a base-rate artefact of ~94 % accuracy. The confidence score is therefore **not** called calibrated: the `calibrated` flag now also requires held-out AUC >= 0.6. The score is still used as a gate, but its discrimination is weak.

Learned planner priors (5 buckets, from dev+dev2 rows) now replace hand priors where a bucket has >= 3 observations. Two v2 rubrics were found too narrow after the first dev2 run and were corrected on dev2 before any test2 run (logged in `evals/results/superseded/NOTE.md`); real misses were left as failures. Lifetime spend at this point: about $0.87 of the $2.00 cap (see K3 for the final figure).

### K3. Public slice (GSM8K + SQuAD) and the independent verifier (held-out `pub`, 50 + 50 cases, 1 run, real providers, run once under a claim registered 10 Dec 2026 before the run)

A sanity check outside the lesson domain (GSM8K test: final number; SQuAD v1.1 dev: answer contains >= 80 % of the gold words), not a leaderboard comparison. Sources and licences: GSM8K (MIT), SQuAD v1.1 (CC BY-SA 4.0).

| Policy | Task success (95 % CI) | Mean latency | Mean cost / request | Confidence AUC |
|---|---:|---:|---:|---:|
| adaptive | 86.0 % (79-93) | 3,454 ms | $0.00015 | 0.45 |
| **adaptive_x** (adds the Gemini verifier) | **92.0 %** (86-97) | 3,664 ms | $0.00013 | 0.49 |
| fixed_full | 91.0 % (85-96) | 7,520 ms | $0.00261 | 0.69 |
| fixed_small | 91.0 % (85-96) | 2,217 ms | $0.00007 | 0.73 |

**Pre-registered claim: 4 of 5 checks hold; the one that fails is a loss.** Adaptive is cheaper (94 %) and faster (54 %) than fixed_full and non-inferior within the 10-point margin (difference -5.0 pt, interval -10.0 to 0.0, again exactly at the bound). **Adaptive's success (86.0 %) is below fixed_small's (91.0 %)**, so check 4 fails, and against a cost-matched random router adaptive is *worse*: -5.0 pt, interval [-10.8, -0.1]. On out-of-domain data the default `adaptive` policy routes by prior confidence alone for no-retrieval answers (every GSM8K miss had confidence 0.99), so it cannot tell when the fast model is wrong. The pre-registered hypothesis that an independent verifier improves confidence discrimination held on the point estimate (AUC 0.49 vs 0.45), but both are near chance on this slice.

`adaptive_x` (now the default policy) was not part of the registered success claim; it was added because of exactly this weakness and is reported separately. It matches the best baseline (92.0 % vs 91.0 %) at 5 % of fixed_full's cost and 49 % of its latency, and versus the cost-matched random router it is +1.0 pt [-4.0, +6.0] (not distinguishable). It was also run once on the lesson-domain test splits (first exposure, never tuned on them): v1 test 97.5 % at $0.00033 / 2,552 ms (AUC 0.76 vs adaptive's 0.46); v2 test2 93.8 % at $0.00024 / 2,707 ms (AUC 0.62 vs 0.48). It costs about 0.8-1.0 s more latency than `adaptive` because the verifier runs on every answer. Intervals for these small samples all include zero against the random-router control, so this is evidence of a direction, not a measured win.

Defects found by the public data and fixed (log: `evals/results/superseded/NOTE.md`): 7.2 % of GSM8K word problems matched the arithmetic rule and went to the calculator (fixed with a message-length rule); the estimator's model call returned empty text because 120 output tokens is below what the reasoning model spends thinking (raised to 400); a fixed-baseline prompt could refuse general questions; the QA rubric was too strict. One more defect was found *after* the `pub` run: a short question about an attached document ("... 9/11 ...") matched the arithmetic rule (fixed: no calculator when a document is attached). The `pub` numbers above were produced before that last fix and were not re-run; it affected one case.

Offline controls on recorded rows ($0): oracle success is 97.5 % on v1 and v2 and 94.0 % on the public slice, so the ceiling for any router over these two pipelines is close to what the best policies already achieve.

## L. Known limitations
Synthetic, small dataset and corpus; v1 is saturated and single-run (v2 adds repeats and bootstrap intervals, with 40 test cases); confidence has no measured discrimination (AUC 0.48 on test2) so it is not labelled calibrated; lexical evidence check wrongly rejects some well-paraphrased answers and conflicting-source questions can end as a safe stop; hand-set planner priors remain for buckets with < 3 observations; OpenAI prices verified, Gemini costs assume the free tier (key tier unconfirmed); Gemini fallbacks never exercised live; uploaded documents are plain text/markdown only (200k chars); distributed/queue-based execution is out of scope; access control is a single shared bearer token and an in-process rate limiter (no user accounts, not multi-instance safe); see section N.

## N. Security controls (tested in `backend/tests/test_security.py`)
Optional bearer token on `/api/` (constant-time compare); `NEUROROUTE_READ_ONLY` refuses all writes for public deployments; per-client rate limit weighted by model calls; body and total-attachment size caps and a refusal of chunked bodies; Content-Security-Policy and related headers on every response; provider error text scrubbed of key material; calculator is an AST allow-list with length and magnitude limits (no `eval`, no exponent); fixture route is path-traversal-safe; non-root container with a health check; spend cap enforced in the model wrapper. `pip-audit` and `npm audit` found no known vulnerabilities on 10 Dec 2026. Out of scope: user accounts, TLS termination, distributed rate limiting.

## M. Sign-off status
Remaining before submission: demo video, slides and the submission form.
