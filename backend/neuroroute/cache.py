"""Semantic cache: exact (normalised text) then embedding-similarity lookup. Off by default, never in benchmarks.
Only stateless, completed DIRECT_FAST / RAG_ANSWER answers are cached; tools, quizzes, media, conversations are not.
Entries are keyed to a hash of the lesson corpus, so editing the lessons invalidates them."""
import hashlib
import json
import re
from pathlib import Path

import numpy as np

from . import providers, store
from .config import get_settings
from .schemas import InferRequest, InferResponse, Route, Status

OVERRIDE: bool | None = None  # runtime toggle from the Settings view; None = follow NEUROROUTE_SEMANTIC_CACHE
CACHEABLE = {Route.DIRECT_FAST, Route.RAG_ANSWER}


def enabled(tag: str, policy_name: str) -> bool:
    on = get_settings().semantic_cache if OVERRIDE is None else OVERRIDE
    return on and tag == "live" and policy_name in ("adaptive", "adaptive_x")  # benchmarks (tag bench:*) can never hit the cache


def eligible(req: InferRequest) -> bool:
    return not (req.attachments or req.tool_input or req.context_id)


def norm(text: str) -> str:
    return re.sub(r"\W+", " ", text.lower()).strip()


def corpus_hash() -> str:
    h = hashlib.sha256()
    for f in sorted(Path(get_settings().lessons_dir).glob("*.md")):
        h.update(f.name.encode() + f.read_bytes())
    return h.hexdigest()[:16]


def key(req: InferRequest) -> str:
    return hashlib.sha256(norm(req.message).encode()).hexdigest()[:24]


async def lookup(req: InferRequest, embed_spec):
    """-> (hit | None, query embedding | None). hit = (response, trace_id, kind, similarity, key)."""
    rows = store.cache_rows(corpus_hash())
    k = key(req)
    for row_key, _, trace_id, resp in rows:
        if row_key == k:
            return (InferResponse.model_validate_json(resp), trace_id, "exact", 1.0, row_key), None
    try:
        vecs, _ = await providers.embed(embed_spec, [norm(req.message)], "query")
        q = np.asarray(vecs[0], dtype=float)
    except Exception:  # embedding unavailable: exact-match only, never fail the request
        return None, None
    q /= np.linalg.norm(q) or 1
    best = None
    for row_key, emb, trace_id, resp in rows:
        if not emb:
            continue
        v = np.asarray(json.loads(emb), dtype=float)
        sim = float(q @ (v / (np.linalg.norm(v) or 1)))
        if sim >= get_settings().cache_threshold and (best is None or sim > best[3]):
            best = (InferResponse.model_validate_json(resp), trace_id, "similarity", sim, row_key)
    return best, q.tolist()


def put(req: InferRequest, resp: InferResponse, emb: list[float] | None) -> None:
    if resp.status is Status.COMPLETED and resp.route in CACHEABLE and resp.answer:
        store.cache_put(key(req), corpus_hash(), emb, resp.request_id, resp.model_dump_json())
