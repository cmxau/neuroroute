import base64

import pytest
from fastapi.testclient import TestClient

from neuroroute import config, security
from neuroroute.main import app
from neuroroute.schemas import Attachment, InferRequest


@pytest.fixture
def client(env, monkeypatch):
    security._hits.clear()
    return lambda **e: (
        [monkeypatch.setenv(f"NEUROROUTE_{k.upper()}", str(v)) for k, v in e.items()], config.get_settings.cache_clear(), TestClient(app))[-1]


def test_security_headers_on_every_response(client):
    r = client().get("/health")
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"] and r.headers["x-content-type-options"] == "nosniff"
    assert client().post("/api/v1/infer", json={"message": ""}).headers["x-frame-options"] == "DENY"  # also on errors


def test_read_only_refuses_every_write_but_serves_reads(client):
    c = client(read_only="true")
    for method, path in (("post", "/api/v1/infer"), ("post", "/api/v1/policy/tune"), ("delete", "/api/v1/cache"), ("post", "/api/v1/cache")):
        assert c.request(method.upper(), path, json={"message": "x"}).status_code == 403
    assert c.get("/api/v1/policy").status_code == 200


def test_bearer_token_guards_the_api_but_not_the_health_probe(client):
    c = client(api_token="s3cret-token")
    assert c.get("/health").status_code == 200
    assert c.get("/api/v1/traces").status_code == 401
    assert c.get("/api/v1/traces", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert c.get("/api/v1/traces", headers={"Authorization": "Bearer s3cret-token"}).status_code == 200


def test_rate_limit_counts_model_calls_and_returns_retry_after(client):
    c = client(rate_limit_per_min=3)
    body = {"message": "What is the capital of Japan?"}
    assert [c.post("/api/v1/infer", json=body).status_code for _ in range(3)] == [200, 200, 200]
    r = c.post("/api/v1/infer", json=body)
    assert r.status_code == 429 and int(r.headers["retry-after"]) >= 1
    security._hits.clear()
    assert c.post("/api/v1/infer/compare", json=body).status_code == 200  # weight 2
    assert c.post("/api/v1/infer/compare", json=body).status_code == 429


def test_oversized_and_chunked_bodies_are_rejected_before_parsing(client):
    c = client(max_body_bytes=1000)
    assert c.post("/api/v1/infer", content=b"x" * 2000, headers={"Content-Type": "application/json"}).status_code == 413
    assert c.post("/api/v1/infer", content=iter([b'{"message": "hi"}']), headers={"Content-Type": "application/json"}).status_code == 411


def test_attachments_have_a_total_size_cap():
    big = base64.b64encode(b"a" * 3_000_000).decode()
    atts = [Attachment(name=f"i{i}.png", mime="image/png", data_b64=big) for i in range(4)]
    with pytest.raises(ValueError):
        InferRequest(message="x", attachments=atts)


def test_provider_errors_never_carry_key_material(env, monkeypatch):
    monkeypatch.setenv("NEUROROUTE_OPENAI_API_KEY", "sk-live-ABCDEFGHIJKLMNOP")
    config.get_settings.cache_clear()
    assert "ABCDEFGH" not in security.scrub("Incorrect API key provided: sk-live-ABCDEFGHIJKLMNOP.")
    assert "***" in security.scrub("bad key AIzaSyA1B2C3D4E5F6G7H8 rejected")


def test_calculator_cannot_be_used_for_denial_of_service():
    from neuroroute import tools
    for bad in ("9**9**9**9 + 1", "99999999999999999999 * 99999999999999999999 * 99999999999999999999 * 99999999999999999999 * 99999999999999999999 + 1"):
        with pytest.raises(tools.ToolError):
            tools.calculator(bad)


def test_fixture_route_blocks_path_traversal(client):
    c = client()
    assert c.get("/api/v1/demo/fixtures/..%2F..%2Fbackend%2F.env").status_code == 404
    assert c.get("/api/v1/demo/fixtures/red-circle.png").status_code == 200
