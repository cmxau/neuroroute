import hashlib

import pytest

from neuroroute import config, orchestrator, providers, rag


@pytest.fixture(autouse=True)
def isolate_from_dotenv(monkeypatch, tmp_path):
    """Tests must never read the developer's real .env (keys, models, prices)."""
    monkeypatch.setitem(config.Settings.model_config, "env_file", None)
    from neuroroute import policy
    monkeypatch.setattr(policy, "PATH", tmp_path / "policy.json")  # never read or write the real tuned policy
    policy.reset()
    config.get_settings.cache_clear(); config.get_guard.cache_clear()
    yield
    config.get_settings.cache_clear(); config.get_guard.cache_clear(); policy.reset()


async def _noop():
    return None


async def _fake_embed(spec, texts, task, timeout):
    """Deterministic bag-of-words hashing embedder (test double)."""
    out = []
    for t in texts:
        v = [0.0] * 64
        for w in rag.tokens(t):
            v[int(hashlib.md5(w.encode()).hexdigest(), 16) % 64] += 1.0
        out.append(v)
    return out, None


@pytest.fixture
def env(monkeypatch, tmp_path):
    """Configured providers with stand-in adapters. Nothing here touches the network."""
    for k, v in {"FAST_MODEL": "openai:fast-x", "STRONG_MODEL": "openai:strong-x", "EMBED_MODEL": "gemini:embed-x",
                 "OPENAI_API_KEY": "sk-test", "GEMINI_API_KEY": "g-test", "DB_PATH": str(tmp_path / "t.sqlite3"),
                 "CACHE_DIR": str(tmp_path / "cache"), "SPEND_CAP_USD": "1"}.items():
        monkeypatch.setenv(f"NEUROROUTE_{k}", v)
    monkeypatch.setattr(orchestrator.asyncio, "sleep", lambda *_: _noop())
    monkeypatch.setattr(rag, "_retriever", None)
    config.get_settings.cache_clear(); config.get_guard.cache_clear()
    calls = []

    async def fake(spec, system, prompt, max_tokens, json_mode, timeout, media=None):
        calls.append((spec.model_id, json_mode, system, prompt, media))
        if fake.script:
            step = fake.script.pop(0)
            if isinstance(step, Exception):
                raise step
        return providers.Result(fake.replies.pop(0) if fake.replies else fake.reply, 10, 5, "stop")
    fake.reply, fake.script, fake.calls, fake.replies = "Paris.", [], calls, []
    monkeypatch.setitem(providers.ADAPTERS, "openai", fake)
    monkeypatch.setitem(providers.EMBEDDERS, "gemini", _fake_embed)
    yield fake
    config.get_settings.cache_clear(); config.get_guard.cache_clear()
