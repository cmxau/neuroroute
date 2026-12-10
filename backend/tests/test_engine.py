"""Engine tests use a stand-in adapter (test double). Real providers are exercised only with real keys."""
import pytest
from fastapi.testclient import TestClient

from neuroroute import config, engine, planner, providers
from neuroroute.estimator import rules
from neuroroute.main import app
from neuroroute.schemas import (Attachment, BudgetClass, Complexity, InferRequest, ModalityDecision, NodeType, Plan,
                                PlanNode, Route, Status, Termination)


def req(msg, **kw):
    return InferRequest(message=msg, **kw)


# ---- estimator rules ----
def test_rules_simple_doc_tool_risk_modality():
    assert rules(req("What is the letter A?"))[0].budget_class is BudgetClass.EASY
    d = rules(req("Explain the concept from Lesson 3 using the uploaded lesson notes."))[0]
    assert d.needs_retrieval and d.complexity is Complexity.MODERATE
    assert rules(req("Calculate 12 * 7"))[0].needs_tool
    assert rules(req("What dose of medicine is safe?"))[0].budget_class is BudgetClass.HIGH_RISK
    a = rules(req("Tell me what is happening in this audio recording."))[0]
    assert a.modality_decision is ModalityDecision.NEEDS_AUDIO
    img = Attachment(name="x.png", mime="image/png", data_b64="AAAA")
    e = rules(req("what is this?", attachments=[img]))[0]
    assert e.modality_decision is ModalityDecision.NEEDS_IMAGE and e.has_media
    assert not rules(req("describe this image"))[0].has_media


# ---- planner ----
def test_planner_picks_cheapest_meeting_target_else_strongest():
    easy = rules(req("What is the letter A?"))[0]
    p = planner.plan(easy, planner.make_budget(easy, req("x")))
    assert p.nodes[0].type is NodeType.GENERATE_FAST and p.route is Route.DIRECT_FAST
    assert sum(c.chosen for c in p.candidates) == 1 and p.candidates[1].rejection_reason
    hard = rules(req("Compare and contrast two conflicting statements, step by step."))[0]
    assert planner.plan(hard, planner.make_budget(hard, req("x"))).nodes[0].type is NodeType.GENERATE_STRONG


def test_unsupported_modality_routes_to_clarify():
    e = rules(req("describe this image"))[0]
    p = planner.plan(e, planner.make_budget(e, req("x")))
    assert p.route is Route.UNSUPPORTED_OR_CLARIFY and p.nodes[0].type is NodeType.CLARIFY


def test_preferences_only_tighten():
    e = rules(req("What is A?"))[0]
    from neuroroute.schemas import Preferences
    tight = planner.make_budget(e, req("x", preferences=Preferences(max_estimated_cost_usd=0.001)))
    loose = planner.make_budget(e, req("x", preferences=Preferences(max_estimated_cost_usd=99)))
    assert tight.max_cost_usd == 0.001 and loose.max_cost_usd == 0.02


def test_validator_rejects_bad_plans():
    e = rules(req("What is A?"))[0]
    b = planner.make_budget(e, req("x"))
    n = lambda i, d=(), t=NodeType.EVALUATE: PlanNode(id=i, type=t, purpose="x", depends_on=list(d))
    for bad in ([n("a", ["b"]), n("b", ["a"])], [n("a", ["zzz"])], [n("a"), n("a")],
                [n("a", t=NodeType.GENERATE_FAST), n("b", t=NodeType.GENERATE_FAST)]):
        with pytest.raises(planner.PlanError):
            planner.validate(Plan(route=Route.DIRECT_FAST, route_reason="x", nodes=bad), b)


# ---- engine end to end ----
async def test_direct_route_trace_and_metrics(env):
    r = await engine.infer(req("What is the capital of France?"))
    assert r.status is Status.COMPLETED and r.route is Route.DIRECT_FAST and r.answer == "Paris."
    assert r.termination_reason is Termination.THRESHOLD_MET and r.execution.mode == "real_provider"
    assert r.execution.total_tokens == 15 and r.execution.estimated_cost_usd is None  # no prices set
    assert [c[0] for c in env.calls] == ["fast-x"]
    c = TestClient(app)
    t = c.get(r.trace_url).json()
    assert [n["node_id"] for n in t["nodes"]] == ["generate", "evaluate"] and t["plan"]["candidates"]
    m = c.get("/api/v1/metrics/summary").json()
    assert m["total_requests"] == 1 and m["by_route"] == {"DIRECT_FAST": 1} and m["total_tokens"] == 15
    assert c.get("/api/v1/traces/nope").status_code == 404


async def test_ambiguous_request_uses_model_estimator(env):
    env.reply = '{"intent":"factual","complexity":"simple","risk":"low","needs_retrieval":false,"needs_tool":false}'
    r = await engine.infer(req("so " + "tell me about the thing " * 6))
    assert env.calls[0][1] is True  # json_mode estimator call first
    t = TestClient(app).get(r.trace_url).json()
    assert t["nodes"][0]["node_id"] == "estimate" and r.execution.model_calls == 2


async def test_provider_failure_recorded_and_downstream_skipped(env):
    env.script = [providers.ProviderError("auth", "bad key")]
    r = await engine.infer(req("What is A?"))
    assert r.status is Status.FAILED and r.termination_reason is Termination.PROVIDER_UNAVAILABLE
    t = TestClient(app).get(r.trace_url).json()
    assert [n["status"] for n in t["nodes"]] == ["failed", "skipped"] and r.answer is None


async def test_retryable_error_is_retried(env):
    env.script = [providers.ProviderError("rate_limited")]
    r = await engine.infer(req("What is A?"))
    assert r.status is Status.COMPLETED
    assert TestClient(app).get(r.trace_url).json()["nodes"][0]["attempt"] == 2


async def test_spend_cap_blocks_calls(env):
    config.get_guard().record(5.0)  # cap is $1
    r = await engine.infer(req("What is A?"))
    assert r.termination_reason is Termination.SPEND_CAP and env.calls == []


async def test_unsupported_modality_makes_no_model_call(env):
    r = await engine.infer(req("Tell me what is happening in this audio recording."))
    assert r.status is Status.STOPPED and r.termination_reason is Termination.UNSUPPORTED and env.calls == []
    assert r.execution.model_calls == 0


def test_infer_503_when_unconfigured(monkeypatch, tmp_path):
    monkeypatch.delenv("NEUROROUTE_FAST_MODEL", raising=False)
    monkeypatch.delenv("NEUROROUTE_STRONG_MODEL", raising=False)
    monkeypatch.setenv("NEUROROUTE_DB_PATH", str(tmp_path / "x.sqlite3"))
    config.get_settings.cache_clear()
    r = TestClient(app).post("/api/v1/infer", json={"message": "hi"})
    assert r.status_code == 503 and "not configured" in r.json()["detail"]
    config.get_settings.cache_clear()
