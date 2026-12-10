import json

import pytest
from fastapi.testclient import TestClient

from neuroroute import bench, config, engine, policy, providers, tuner
from neuroroute.main import app
from neuroroute.schemas import BudgetClass, InferRequest
from datetime import UTC


def test_rubrics_are_deterministic():
    assert bench.is_correct({"check": [["tokyo"]], "numeric": None}, "It is Tokyo.")
    assert not bench.is_correct({"check": [["tokyo"], ["japan"]], "numeric": None}, "Tokyo")
    assert bench.is_correct({"numeric": 178377}, "The result is 178,377")
    assert not bench.is_correct({"numeric": 5}, None)


def test_dataset_has_no_split_leakage():
    cs = bench.load_cases()
    assert len(cs) >= 80 and len({c["id"] for c in cs}) == len(cs)
    assert len({c["message"] for c in bench.load_cases("dev")} & {c["message"] for c in bench.load_cases("test")}) == 0


def test_platt_and_ece_sane():
    a, b = tuner.fit_platt([.1, .2, .3, .7, .8, .9] * 5, [0, 0, 0, 1, 1, 1] * 5)
    assert a > 0
    assert tuner.ece([1.0, 0.0], [1, 0]) == 0


def test_threshold_fit_picks_lowest_meeting_target():
    rows = [dict(budget_class="easy", policy="adaptive", conf=c / 20, correct=c >= 13) for c in range(20)]
    t = tuner.fit_thresholds(rows, policy.HAND)
    assert t[BudgetClass.EASY] == .6 and t[BudgetClass.MODERATE] == .70  # untouched class keeps hand value


def test_calibrated_only_with_heldout_error(env):
    from neuroroute import confidence
    sig = {"tool_success": True}
    from neuroroute.schemas import Calibration
    cal = policy.HAND.model_copy(update={"calibration": Calibration(method="platt", params=[2, 0])})
    assert confidence.score(sig, .5, cal).calibrated is False
    cal = policy.HAND.model_copy(update={"calibration": Calibration(method="platt", params=[2, 0], heldout_error=.05, heldout_auc=.5)})
    assert confidence.score(sig, .5, cal).calibrated is False  # low ECE without discrimination is not calibration
    cal = policy.HAND.model_copy(update={"calibration": Calibration(method="platt", params=[2, 0], heldout_error=.05, heldout_auc=.7)})
    assert confidence.score(sig, .5, cal).calibrated is True


async def test_fixed_policies_shape_and_unknown_policy(env):
    r = await engine.infer(InferRequest(message="What is the capital of Japan?"), policy_name="fixed_small", tag="bench:t")
    assert r.execution.model_calls <= 2 and r.route.value == "RAG_ANSWER"
    with pytest.raises(ValueError):
        await engine.infer(InferRequest(message="x"), policy_name="nope")


def test_eval_endpoint_estimates_without_spending(env, monkeypatch, tmp_path):
    monkeypatch.setattr(bench, "RAW", tmp_path / "raw.jsonl")  # not the real benchmark log
    c = TestClient(app)
    r = c.post("/api/v1/evaluations/run", json={"split": "test", "policies": ["fixed_small"]}).json()
    assert r["started"] is False and r["estimated_cost_usd"] > 0
    assert c.post("/api/v1/evaluations/run", json={"split": "dev", "policies": ["bogus"]}).status_code == 422
    assert c.post("/api/v1/policy/tune", json={"source": "benchmark_test"}).status_code == 422  # test split is not tunable


async def test_semantic_cache_exact_hit_and_benchmark_refusal(env, monkeypatch):
    from neuroroute import cache, store
    monkeypatch.setattr(cache, "OVERRIDE", True)
    q = InferRequest(message="What is the capital of Japan?")
    first = await engine.infer(q)
    assert first.route.value != "SEMANTIC_CACHE" and first.status.value == "completed"
    again = await engine.infer(InferRequest(message="what is the capital of  japan"))
    assert again.route.value == "SEMANTIC_CACHE" and again.execution.model_calls == 0 and again.answer == first.answer
    assert store.get(again.request_id).plan.nodes[0].type.value == "cache"
    bench_run = await engine.infer(q, tag="bench:x")  # benchmark tags must never hit the cache
    assert bench_run.route.value != "SEMANTIC_CACHE"
    assert not cache.enabled("live", "fixed_small")


def test_new_read_endpoints(env):
    c = TestClient(app)
    assert c.get("/api/v1/traces").status_code == 200
    assert c.get("/api/v1/analytics").json()["total"] >= 0
    assert c.get("/api/v1/demo/fixtures/red-circle.png").status_code == 200
    assert c.get("/api/v1/demo/fixtures/..%2F.env").status_code == 404
    rep = c.get("/api/v1/evaluations/report").json()
    assert "splits" in rep and "config" in rep
    assert c.post("/api/v1/cache", json={"enabled": False}).json()["enabled"] is False


def test_fallback_models_never_inherit_primary_prices(monkeypatch):
    from neuroroute import config
    s = config.Settings(fast_model="openai:a", strong_model="openai:b", embed_model="gemini:e", fast_price_in_per_m=1, fast_price_out_per_m=2,
                        fast_fallback_model="gemini:f", strong_fallback_model="gemini:g", openai_api_key="k", gemini_api_key="k")
    fb = config.fallbacks(s, "fast")[0]
    assert fb.price_in_per_m is None and config.cost_usd(fb, 100, 100) is None  # unknown, not borrowed
    s2 = s.model_copy(update={"fast_fallback_price_in_per_m": 0.0, "fast_fallback_price_out_per_m": 0.0})
    assert config.cost_usd(config.fallbacks(s2, "fast")[0], 100, 100) == 0.0


async def test_uploaded_document_is_the_only_evidence(env):
    import base64
    from neuroroute import store
    from neuroroute.schemas import Attachment
    doc = "# Pets\n\nThe fictional zorb has seven legs and lives in the blue cave.\n\nZorbs eat only moss."
    a = Attachment(name="zorb.md", mime="text/markdown", data_b64=base64.b64encode(doc.encode()).decode())
    r = await engine.infer(InferRequest(message="How many legs does a zorb have?", attachments=[a]))
    t = store.get(r.request_id)
    assert t.estimate.needs_retrieval
    assert t.sources and all(s.source_id == "zorb" for s in t.sources)  # not the lesson corpus


def test_document_validation():
    import base64
    from pydantic import ValidationError
    from neuroroute.schemas import Attachment
    bad = Attachment(name="x.txt", mime="text/plain", data_b64=base64.b64encode(b"\xff\xfe\x00bad").decode())
    with pytest.raises(ValidationError):
        InferRequest(message="q", attachments=[bad])
    big = Attachment(name="big.txt", mime="text/plain", data_b64=base64.b64encode(b"a" * 200_001).decode())
    with pytest.raises(ValidationError):
        InferRequest(message="q", attachments=[big])


def test_async_run_reports_progress_and_refuses_overspend(env, monkeypatch, tmp_path):
    import time
    monkeypatch.setattr(bench, "RAW", tmp_path / "raw.jsonl")

    async def fake(jobs, concurrency, run_id, progress=None):
        progress.update(done=len(jobs))
    monkeypatch.setattr(bench, "run_jobs", fake)
    c = TestClient(app)
    body = {"split": "dev2", "policies": ["fixed_small"], "confirm": True}
    r = c.post("/api/v1/evaluations/run", json=body).json()
    assert r["started"] and r["run_id"]
    for _ in range(50):
        s = c.get(f"/api/v1/evaluations/runs/{r['run_id']}").json()
        if s["status"] != "running":
            break
        time.sleep(.05)
    assert s["status"] == "finished" and s["done"] == s["total"] == 40
    assert c.get("/api/v1/evaluations/runs/nope").status_code == 404
    monkeypatch.setattr(bench, "estimate", lambda jobs: 99.0)
    assert c.post("/api/v1/evaluations/run", json=body).status_code == 409  # over 60% of the remaining cap


def test_priors_learned_from_rows_and_tuning_refuses_test_splits():
    from neuroroute import tuner
    rows = [dict(policy="adaptive", tier="fast", route="RAG_ANSWER", est_complexity="moderate", correct=i < 4, cost=.001, latency_ms=1000) for i in range(5)]
    rows += [dict(policy="fixed_full", tier="strong", route="RAG_ANSWER", est_complexity="moderate", correct=True, cost=.01, latency_ms=3000)]
    (p,) = tuner.fit_priors(rows)  # fixed policies never ran the estimator, so their rows carry no routing information
    assert (p.tier, p.n, p.success_rate) == ("fast", 5, .8)
    with pytest.raises(ValueError):
        tuner.tune(("dev", "test2"))


def test_bootstrap_and_auc():
    assert bench.bootstrap([1.0] * 3) is None  # too few cases to claim an interval
    m, lo, hi = bench.bootstrap([0.0, 1.0] * 10)
    assert lo <= m <= hi and lo > 0.2 and hi < 0.8
    assert bench.auc([dict(conf=.9, correct=True), dict(conf=.2, correct=False)]) == 1.0
    assert bench.auc([dict(conf=.9, correct=True)]) is None


def test_datetime_tool_is_deterministic_and_detected():
    from datetime import datetime
    from neuroroute import estimator, tools
    now = datetime(2026, 12, 6, 14, 5, tzinfo=UTC)
    assert "Sunday, 06 December 2026" in tools.datetime_now("what is the date?", now)["text"]
    assert tools.datetime_now("what time is it", now)["text"] == "The current time is 14:05 UTC."
    assert estimator.rules(InferRequest(message="What's today's date?"))[0].tool == "datetime"
    assert estimator.rules(InferRequest(message="What time is it?"))[0].tool == "datetime"
    assert estimator.rules(InferRequest(message="How many sides does a hexagon have?"))[0].tool is None


async def test_datetime_route_costs_nothing_and_preferences_only_tighten(env):
    r = await engine.infer(InferRequest(message="What is the current date?"))
    assert r.route.value == "TOOL_ASSISTED" and r.execution.model_calls == 0 and "UTC" in r.answer
    from neuroroute import store
    hi = await engine.infer(InferRequest(message="What is the capital of Japan?", preferences={"risk_sensitivity": "high"}))
    assert store.get(hi.request_id).estimate.budget_class.value == "high_risk"
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        InferRequest(message="x", preferences={"max_output_tokens": 5000})  # cannot raise the default of 600


def test_compare_endpoint_runs_both_policies_tagged_compare(env):
    r = TestClient(app).post("/api/v1/infer/compare", json={"message": "What is the capital of Japan?"}).json()
    assert r["adaptive"]["request_id"] != r["fixed_full"]["request_id"]
    assert r["fixed_full"]["execution"]["model_calls"] >= 2 and r["adaptive"]["execution"]["model_calls"] <= r["fixed_full"]["execution"]["model_calls"]


async def test_adaptive_x_uses_independent_verifier_and_degrades_gracefully(env, monkeypatch):
    from neuroroute import store
    monkeypatch.setenv("NEUROROUTE_VERIFIER_MODEL", "gemini:judge-x")
    config.get_settings.cache_clear()
    seen = []

    async def gem(spec, system, prompt, max_tokens, json_mode, timeout, media=None):
        seen.append(spec.model_id)
        if gem.fail:
            raise providers.ProviderError("server", "high demand")
        return providers.Result('{"verdict": "supported", "issues": []}', 10, 5, "stop")
    gem.fail = False
    monkeypatch.setitem(providers.ADAPTERS, "gemini", gem)
    r = await engine.infer(InferRequest(message="What is the capital of Japan?"), "adaptive_x", "bench:t")
    assert r.status.value == "completed" and seen == ["judge-x"]  # verified by the other family, not the strong model
    assert store.get(r.request_id).response.execution.model_calls == 2
    gem.fail = True
    r = await engine.infer(InferRequest(message="What is the capital of France?"), "adaptive_x", "bench:t")
    assert r.status.value == "completed"  # an unavailable verifier removes a signal; it does not fail the request


def test_controls_random_router_matches_cost_and_oracle_bounds_it():
    rows = []
    for i in range(10):  # small is right on even cases, full is always right
        rows += [dict(policy="fixed_small", case_id=f"c{i}", correct=i % 2 == 0, cost=.001, latency_ms=1),
                 dict(policy="fixed_full", case_id=f"c{i}", correct=True, cost=.011, latency_ms=1),
                 dict(policy="adaptive", case_id=f"c{i}", correct=True, cost=.006, latency_ms=1)]
    c = bench.controls(rows)
    assert abs(c["strong_share"] - .5) < 1e-9 and abs(c["random_cost"] - .006) < 1e-9  # cost-matched
    assert abs(c["random_success"] - .75) < 1e-9 and c["oracle_success"] == 1.0 and c["oracle_cost"] <= c["random_cost"] + 1e-12
    assert bench.controls(rows[:3]) is None


def test_stream_emits_ordered_events_then_result(env):
    r = TestClient(app).post("/api/v1/infer/stream", json={"message": "What is the capital of Japan?"})
    ev = [json.loads(l[6:]) for l in r.text.splitlines() if l.startswith("data: ")]
    kinds = [e["type"] for e in ev]
    assert kinds[0] == "estimate" and kinds[1] == "plan" and kinds[-1] == "result"
    assert "node_start" in kinds and "node" in kinds and "confidence" in kinds
    assert kinds.index("node_start") < kinds.index("node") < kinds.index("confidence")
    assert ev[-1]["response"]["status"] == "completed"
    bad = TestClient(app).post("/api/v1/infer/stream", json={"message": "x" * 9000})
    assert bad.status_code == 422  # validation errors still use normal HTTP, not the stream


def test_long_word_problems_do_not_trigger_the_calculator():
    from neuroroute import estimator
    problem = ("Tina makes $18.00 an hour. If she works more than 8 hours per shift, she is eligible for overtime, which is "
               "paid by your hourly wage + 1/2 your hourly wage. If she works 10 hours every day for 5 days, how much money "
               "does she make?")
    assert estimator.rules(InferRequest(message=problem))[0].tool is None
    assert estimator.rules(InferRequest(message="Compute 17 * 23 + 19 * 31"))[0].tool == "calculator"


def test_public_cases_score_final_number_and_substring():
    gsm = dict(numeric=18.0, final=True)
    assert bench.is_correct(gsm, "She has 3 + 4 = 7 left, then 16 - 7 = 9, 9 * 2 = 18 dollars.") is True
    assert bench.is_correct(gsm, "The answer is 18, not 20") is False  # only the last number counts
    assert bench.is_correct(dict(check=[["denver broncos"]]), "The Denver Broncos won.") is True


def test_attached_document_questions_are_not_arithmetic():
    import base64
    from neuroroute import estimator
    from neuroroute.schemas import Attachment
    a = Attachment(name="x.txt", mime="text/plain", data_b64=base64.b64encode(b"The attacks of 9/11 happened in 2001.").decode())
    assert estimator.rules(InferRequest(message="What happened on 9/11?", attachments=[a]))[0].tool is None
