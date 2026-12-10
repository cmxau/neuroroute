import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from neuroroute import config
from neuroroute.main import JsonFormatter, app
from neuroroute.schemas import (BudgetClass, Candidate, Confidence, InferRequest, NodeType, Policy,
                                PlanNode, Route, Termination)

S = config.Settings


def test_request_rejects_empty_and_unknown_fields():
    with pytest.raises(ValidationError):
        InferRequest(message="")
    with pytest.raises(ValidationError):
        InferRequest(message="hi", bogus=1)


def test_planner_allow_list_rejects_unknown_node_type():
    PlanNode(id="a", type=NodeType.GENERATE_FAST, purpose="x")
    with pytest.raises(ValidationError):
        PlanNode(id="a", type="shell_exec", purpose="x")


def test_confidence_bounds_and_uncalibrated_default():
    assert Confidence(score=0.5, label="ok", signals={}).calibrated is False
    with pytest.raises(ValidationError):
        Confidence(score=1.5, label="ok", signals={})


def test_termination_enum_matches_brief():
    assert {t.value for t in Termination} == {
        "threshold_met", "budget_exhausted", "max_steps", "max_escalations", "diminishing_returns",
        "spend_cap", "provider_unavailable", "safe_stop", "needs_clarification", "unsupported"}


def test_default_is_unconfigured():
    assert config.exec_mode(S(_env_file=None)) == "unconfigured"


def test_real_mode_needs_all_roles_configured():
    kw = dict(_env_file=None, fast_model="openai:a", strong_model="openai:b", embed_model="ollama:c",
              openai_api_key="sk-secret", ollama_base_url="http://localhost:11434")
    assert config.exec_mode(S(**kw)) == "real_provider"
    assert config.exec_mode(S(**{**kw, "openai_api_key": None})) == "unconfigured"


def test_bad_model_ref_rejected():
    with pytest.raises(ValueError):
        config.parse_ref("nope:x")
    with pytest.raises(ValueError):
        config.parse_ref("openai:")


def test_cost_unknown_is_none_not_zero():
    spec = config.ModelSpec(role="fast", provider="openai", model_id="m", configured=True)
    assert config.cost_usd(spec, 100, 50) is None
    spec.price_in_per_m, spec.price_out_per_m = 1.0, 2.0
    assert config.cost_usd(spec, 1_000_000, 500_000) == 2.0
    assert config.cost_usd(spec, None, 5) is None


def test_spend_guard_blocks_at_cap():
    g = config.SpendGuard(1.0)
    g.record(0.9)
    assert g.allow(0.1) and not g.allow(0.2)
    g.record(None)
    assert g.unknown_calls == 1


def test_health_exposes_no_secrets(monkeypatch):
    monkeypatch.setenv("NEUROROUTE_OPENAI_API_KEY", "sk-topsecret")
    config.get_settings.cache_clear()
    r = TestClient(app).get("/health")
    assert r.status_code == 200 and r.json()["mode"] == "unconfigured"
    assert "sk-topsecret" not in r.text
    config.get_settings.cache_clear()


def test_log_redacts_secret(monkeypatch):
    import logging
    monkeypatch.setenv("NEUROROUTE_GEMINI_API_KEY", "g-topsecret")
    config.get_settings.cache_clear()
    rec = logging.LogRecord("n", logging.INFO, "", 0, "key is g-topsecret", None, None)
    assert "g-topsecret" not in JsonFormatter().format(rec)
    config.get_settings.cache_clear()


def test_candidate_success_bounded_and_policy_roundtrip():
    with pytest.raises(ValidationError):
        Candidate(route=Route.DIRECT_FAST, node_types=[], expected_cost_usd=0, expected_latency_ms=1,
                  expected_success=1.2)
    p = Policy(version=1, source="hand_set", confidence_threshold={b: 0.7 for b in BudgetClass})
    assert Policy.model_validate_json(p.model_dump_json()) == p
    assert p.calibration is None
