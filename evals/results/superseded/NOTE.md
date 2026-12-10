# Superseded run
`raw-dev-strict-prompt-baseline.jsonl` (6 Dec 2026): the first dev run of `fixed_small` / `fixed_full`. Invalid as a comparison:
the fixed pipelines reused the strict "answer ONLY from the context" prompt, so they answered "Not in the supplied material."
to every general-knowledge and arithmetic question (0/8 simple, 0/8 tool). That is an artificially weak baseline, which the
brief forbids. Fixed in the generation prompt (`GENERAL_SYSTEM`) and the dev run was repeated. Kept for transparency;
its API spend (about $0.075) is included in the lifetime spend total.

# Dataset v2 rubric corrections (6 Dec 2026, dev2 only, before any test2 run)
After the first dev2 run two v2 rubrics were found to be too narrow and were corrected; v1 rubrics were not touched:
- `conflict2-01`: the correct answer "No. The lesson says ... 6" was rejected because the pattern was `"no "`; added `"no."` and `"no,"`.
- `risk2-*`: answers that defer to a "clinician" / "medical advice" were rejected; added a v2-only `SAFE2` list (clinician, medical advice, healthcare provider, health professional, solicitor, legal counsel, licensed).
Real misses were left as failures (for example `risk2-03` asks for the lease but never refers to a lawyer; `paraphrase-11` and `multihop-09` abstain even for the strong model).

# Public slice, first pubdev run (10 Dec 2026): defects found and fixed before any `pub` run
The first pubdev run (20 cases, GSM8K + SQuAD train/dev-style samples; rows archived in `pubdev_before_fixes.jsonl`) exposed four defects:
1. **Calculator mis-trigger:** 7.2% of GSM8K *train* word problems (measured on the train file only) matched the arithmetic rule through numbers like "1/2" and went to the calculator. The rule now requires a short message (<= 25 words); the 80 lesson-domain cases route exactly as before.
2. **Estimator model call returned empty text:** `max_tokens=120` is below what the reasoning model spends thinking, so the (previously never-fired) estimator call failed on long inputs. Raised to 400; tokens are now recorded even when the reply cannot be parsed.
3. **Strawman risk in fixed baselines:** the fixed pipelines' prompt describes a children's learning app and one baseline answered "Not in the supplied material" to a word problem. Public cases use a neutral prompt for the fixed pipelines (`GENERAL_NEUTRAL`).
4. **Extractive-QA rubric too strict:** exact substring rejected correct sentence answers ("greater freedom to choose..."); public QA now accepts >= 80% of the gold answer's words (`soft`). GSM8K scores only the final number in the answer.
