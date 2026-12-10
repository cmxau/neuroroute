import json

import pytest
from fastapi.testclient import TestClient

from neuroroute import confidence, config, engine, escalation, providers
from neuroroute.main import app
from neuroroute.schemas import Attachment, Budget, InferRequest, Route, Status, Termination


def req(msg, **kw):
    return InferRequest(message=msg, **kw)


Q = "How many sides does a hexagon have according to the lesson notes?"
GOOD = "A hexagon has 6 sides and 6 corners [S1]."
VERDICT = lambda v: json.dumps({"verdict": v, "issues": []})


def trace(r):
    return TestClient(app).get(r.trace_url).json()


# ---- confidence ----
def test_confidence_components():
    tool = confidence.score({"tool_success": True}, 0.9)
    assert tool.score == 0.97 and tool.calibrated is False
    unusable = confidence.score({"output_usable": False}, 0.9)
    assert unusable.score <= 0.2
    abst = confidence.score({"retrieval_relevant": False, "refused": True}, 0.9)
    bad_abst = confidence.score({"retrieval_relevant": True, "refused": True}, 0.9)
    assert abst.score > 0.8 > bad_abst.score and "abstained" in abst.label
    base = {"retrieval_relevant": True, "refused": False, "relevance_score": 1.0, "evidence_support": 1.0,
            "cited_sources": [1]}
    assert confidence.score(base, .9).score > confidence.score({**base, "verdict": "contradicted"}, .9).score


# ---- escalation policy ----
B = Budget(max_model_calls=4, max_escalations=2, deadline_s=60, max_cost_usd=1, reasoning="higher")
BASE = dict(score=.5, threshold=.7, prev_score=None, budget=B, escalations=0, calls_used=1, elapsed_s=1, spend_ok=True,
            retrieval=True, weak_retrieval=False, did_more_context=False, used_strong=False, have_verify=False,
            has_answer=True)


def step(**kw):
    return escalation.next_step(**{**BASE, **kw})


def test_escalation_ladder_and_stops():
    assert step(score=.9).termination is Termination.THRESHOLD_MET
    assert step().action == "stronger_model"
    assert step(weak_retrieval=True).action == "more_context"
    assert step(used_strong=True).action == "verify"
    assert step(used_strong=True, have_verify=True).termination is Termination.SAFE_STOP
    assert step(escalations=2).termination is Termination.MAX_ESCALATIONS
    assert step(escalations=1, prev_score=.48).termination is Termination.DIMINISHING_RETURNS
    assert step(spend_ok=False).termination is Termination.SPEND_CAP
    assert step(calls_used=4).termination is Termination.BUDGET_EXHAUSTED
    assert step(elapsed_s=50).termination is Termination.BUDGET_EXHAUSTED


# ---- engine: escalation ----
async def test_weak_answer_escalates_to_strong_and_recovers(env):
    env.replies = ["Hexagons are great.", GOOD]
    r = await engine.infer(req(Q))
    assert r.status is Status.COMPLETED and r.route is Route.ESCALATED_VERIFY and r.answer == GOOD
    assert [c[0] for c in env.calls] == ["fast-x", "strong-x"]
    t = trace(r)
    assert any(n["node_id"] == "generate@e1" for n in t["nodes"]) and t["escalations"]
    assert r.confidence.score >= 0.7


async def test_easy_class_never_escalates(env):
    env.reply = "   "
    r = await engine.infer(req("What is A?"))
    assert r.termination_reason is Termination.MAX_ESCALATIONS and len(env.calls) == 1


async def test_high_risk_runs_verifier_and_contradiction_stops_safely(env):
    env.replies = ["Ask a doctor about dosing.", VERDICT("contradicted")]
    r = await engine.infer(req("What dose of medicine is safe for a child?"))
    assert [c[0] for c in env.calls] == ["strong-x", "strong-x"] and env.calls[1][1] is True
    assert r.status is Status.STOPPED and r.termination_reason is Termination.SAFE_STOP
    assert trace(r)["estimate"]["budget_class"] == "high_risk" and r.confidence.signals["prior_success"]


async def test_high_risk_supported_verdict_completes(env):
    env.replies = ["Ask a doctor about dosing.", VERDICT("supported")]
    r = await engine.infer(req("What dose of medicine is safe for a child?"))
    assert r.status is Status.COMPLETED and r.route is Route.ESCALATED_VERIFY and r.confidence.score >= 0.8


# ---- multimodal ----
PNG = Attachment(name="a.png", mime="image/png", data_b64="iVBORw0KGgo=")
WAV = Attachment(name="a.wav", mime="audio/wav", data_b64="UklGRg==")


async def test_image_route_sends_media_to_the_vision_model(env, monkeypatch):
    monkeypatch.setenv("NEUROROUTE_VISION_MODEL", "openai:vis-x"); config.get_settings.cache_clear()
    env.reply = "A red circle."
    r = await engine.infer(req("What is in this image?", attachments=[PNG]))
    assert r.route is Route.MULTIMODAL and r.answer == "A red circle." and env.calls[0][0] == "vis-x"
    assert env.calls[0][4] == [("image/png", "iVBORw0KGgo=")]


async def test_audio_route_transcribes_then_answers(env, monkeypatch):
    monkeypatch.setenv("NEUROROUTE_AUDIO_MODEL", "openai:tr-x"); config.get_settings.cache_clear()

    async def fake_tr(spec, data, name, mime, timeout=60):
        assert data == b"RIFF"
        return providers.Result("the cat sat on the mat", None, None, "stop")
    monkeypatch.setattr(providers, "transcribe", fake_tr)
    env.reply = "A cat sat on a mat."
    r = await engine.infer(req("What is said in this recording?", attachments=[WAV]))
    assert r.route is Route.MULTIMODAL and "the cat sat on the mat" in env.calls[0][3]
    assert [n["node_id"] for n in trace(r)["nodes"]][:2] == ["transcribe", "generate"]


async def test_media_without_capability_or_attachment_is_a_clear_clarification(env):
    r1 = await engine.infer(req("What is in this image?", attachments=[PNG]))  # vision not configured
    r2 = await engine.infer(req("What is said in this audio recording?"))  # nothing attached
    assert r1.termination_reason is r2.termination_reason is Termination.UNSUPPORTED and env.calls == []
    assert "not configured" in r1.route_reason and "none was attached" in r2.route_reason


def test_attachment_validation():
    with pytest.raises(Exception):
        Attachment(name="x.exe", mime="application/x-msdownload", data_b64="AA")


# ---- fallback ----
async def test_primary_failure_falls_over_to_the_registered_alternative(env, monkeypatch):
    monkeypatch.setenv("NEUROROUTE_FAST_FALLBACK_MODEL", "gemini:fb-x"); config.get_settings.cache_clear()
    env.script = [providers.ProviderError("rate_limited")]

    async def gem(spec, system, prompt, max_tokens, json_mode, timeout, media=None):
        return providers.Result("Paris.", 3, 2, "STOP")
    monkeypatch.setitem(providers.ADAPTERS, "gemini", gem)
    r = await engine.infer(req("What is the capital of France?"))
    n = trace(r)["nodes"][0]
    assert r.status is Status.COMPLETED and n["provider"] == "gemini" and "failover from openai" in n["error_message"]
