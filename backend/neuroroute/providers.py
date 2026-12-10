"""Real provider adapters (OpenAI, Gemini) over httpx. No mock provider exists."""
from dataclasses import dataclass

import httpx

from .config import ModelSpec, get_settings
from .security import scrub


class ProviderError(Exception):
    def __init__(self, code: str, msg: str = ""):
        super().__init__(f"{code}: {msg}" if msg else code)
        self.code, self.msg = code, msg

    @property
    def retryable(self) -> bool:
        return self.code in {"rate_limited", "timeout", "network", "server"}


class SpendCapError(Exception):
    pass


@dataclass
class Result:
    text: str
    in_tok: int | None
    out_tok: int | None
    finish: str | None


def _check(r: httpx.Response) -> dict:
    if r.status_code < 300:
        return r.json()
    code = ("auth" if r.status_code in (401, 403) else "rate_limited" if r.status_code == 429
            else "server" if r.status_code >= 500 else "bad_request")
    try:
        msg = str(r.json().get("error", {}).get("message", ""))[:200]
    except Exception:
        msg = ""
    raise ProviderError(code, scrub(msg))


async def _openai(spec: ModelSpec, system: str, prompt: str, max_tokens: int, json_mode: bool,
                  timeout: float, media: list | None = None) -> Result:
    user = prompt if not media else [{"type": "text", "text": prompt}] + [
        {"type": "image_url", "image_url": {"url": f"data:{m};base64,{b}"}} for m, b in media]
    body = {"model": spec.model_id, "max_completion_tokens": max_tokens,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    key = get_settings().openai_api_key.get_secret_value()
    async with httpx.AsyncClient(timeout=timeout) as c:
        d = _check(await c.post("https://api.openai.com/v1/chat/completions", json=body,
                                headers={"Authorization": f"Bearer {key}"}))
    ch, u = d["choices"][0], d.get("usage", {})
    return Result(ch["message"].get("content") or "", u.get("prompt_tokens"),
                  u.get("completion_tokens"), ch.get("finish_reason"))


async def _gemini(spec: ModelSpec, system: str, prompt: str, max_tokens: int, json_mode: bool,
                  timeout: float, media: list | None = None) -> Result:
    cfg = {"maxOutputTokens": max_tokens}
    if json_mode:
        cfg["responseMimeType"] = "application/json"
    body = {"systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}] + [
                {"inline_data": {"mime_type": m, "data": b}} for m, b in (media or [])]}],
            "generationConfig": cfg}
    key = get_settings().gemini_api_key.get_secret_value()
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{spec.model_id}:generateContent"
    async with httpx.AsyncClient(timeout=timeout) as c:
        d = _check(await c.post(url, json=body, headers={"x-goog-api-key": key}))
    cand, u = d["candidates"][0], d.get("usageMetadata", {})
    text = "".join(p.get("text", "") for p in cand.get("content", {}).get("parts", []))
    return Result(text, u.get("promptTokenCount"), u.get("candidatesTokenCount"), cand.get("finishReason"))


ADAPTERS = {"openai": _openai, "gemini": _gemini}  # tests may replace entries


async def complete(spec: ModelSpec, system: str, prompt: str, *, max_tokens: int = 512,
                   json_mode: bool = False, timeout: float = 30, media: list | None = None) -> Result:
    adapter = ADAPTERS.get(spec.provider)
    if adapter is None or not spec.configured:
        raise ProviderError("not_configured", f"{spec.role} -> {spec.provider}:{spec.model_id}")
    try:
        return await adapter(spec, system, prompt, max_tokens, json_mode, timeout, media)
    except httpx.TimeoutException:
        raise ProviderError("timeout") from None
    except httpx.HTTPError as e:
        raise ProviderError("network", type(e).__name__) from None


# ---- embeddings: return (vectors, provider-reported tokens or None) ----
async def _openai_embed(spec: ModelSpec, texts: list[str], task: str, timeout: float):
    key = get_settings().openai_api_key.get_secret_value()
    async with httpx.AsyncClient(timeout=timeout) as c:
        d = _check(await c.post("https://api.openai.com/v1/embeddings", json={"model": spec.model_id, "input": texts},
                                headers={"Authorization": f"Bearer {key}"}))
    return [x["embedding"] for x in d["data"]], d.get("usage", {}).get("prompt_tokens")


async def _gemini_embed(spec: ModelSpec, texts: list[str], task: str, timeout: float):
    t = "RETRIEVAL_QUERY" if task == "query" else "RETRIEVAL_DOCUMENT"
    reqs = [{"model": f"models/{spec.model_id}", "content": {"parts": [{"text": x}]}, "taskType": t,
             "outputDimensionality": 768} for x in texts]
    key = get_settings().gemini_api_key.get_secret_value()
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{spec.model_id}:batchEmbedContents"
    async with httpx.AsyncClient(timeout=timeout) as c:
        d = _check(await c.post(url, json={"requests": reqs}, headers={"x-goog-api-key": key}))
    return [e["values"] for e in d["embeddings"]], None  # Gemini returns no token usage


EMBEDDERS = {"openai": _openai_embed, "gemini": _gemini_embed}  # tests may replace entries


async def embed(spec: ModelSpec, texts: list[str], task: str = "document", timeout: float = 30):
    fn = EMBEDDERS.get(spec.provider)
    if fn is None or not spec.configured:
        raise ProviderError("not_configured", f"embed -> {spec.provider}:{spec.model_id}")
    try:
        return await fn(spec, texts, task, timeout)
    except httpx.TimeoutException:
        raise ProviderError("timeout") from None
    except httpx.HTTPError as e:
        raise ProviderError("network", type(e).__name__) from None


FAILOVER = {"rate_limited", "timeout", "network", "server", "auth", "not_configured"}


async def complete_with_fallback(specs: list[ModelSpec], system: str, prompt: str, **kw) -> tuple[Result, ModelSpec, str | None]:
    """Try each registered model for a role in order. Returns (result, spec used, failover note)."""
    note = None
    for i, spec in enumerate(specs):
        try:
            return await complete(spec, system, prompt, **kw), spec, note
        except ProviderError as e:
            if i == len(specs) - 1 or e.code not in FAILOVER:
                raise
            note = f"failover from {spec.provider}:{spec.model_id} ({e.code})"
    raise ProviderError("not_configured")  # empty list


async def _openai_transcribe(spec: ModelSpec, audio: bytes, name: str, mime: str, timeout: float) -> Result:
    key = get_settings().openai_api_key.get_secret_value()
    async with httpx.AsyncClient(timeout=timeout) as c:
        d = _check(await c.post("https://api.openai.com/v1/audio/transcriptions", data={"model": spec.model_id},
                                files={"file": (name, audio, mime)}, headers={"Authorization": f"Bearer {key}"}))
    u = d.get("usage") or {}
    return Result(d.get("text", ""), u.get("input_tokens"), u.get("output_tokens"), "stop")


async def transcribe(spec: ModelSpec, audio: bytes, name: str, mime: str, timeout: float = 60) -> Result:
    try:
        if spec.provider == "openai" and spec.configured:
            return await _openai_transcribe(spec, audio, name, mime, timeout)
    except httpx.TimeoutException:
        raise ProviderError("timeout") from None
    except httpx.HTTPError as e:
        raise ProviderError("network", type(e).__name__) from None
    import base64
    return await complete(spec, "Transcribe the audio verbatim. Output only the transcript.", "Transcribe this audio.",
                          max_tokens=2000, timeout=timeout, media=[(mime, base64.b64encode(audio).decode())])
