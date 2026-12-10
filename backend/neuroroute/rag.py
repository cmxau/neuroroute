"""Chunking, cached embeddings, numpy cosine + BM25, fused with reciprocal-rank fusion."""
import asyncio
import hashlib
import json
import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from . import providers
from .config import ModelSpec, get_settings

STOP = frozenset(["a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "has", "have", "how", "in", "is", "it", "of", "on", "or", "that", "the", "this", "to", "was", "what", "which", "with", "you", "your", "i", "me", "my", "do", "does"])
TOP_K, RRF_K = 4, 60


def tokens(t: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9]+", t.lower()) if w not in STOP]


@dataclass
class Chunk:
    source_id: str
    chunk_id: str
    source_name: str
    text: str


def load_chunks(d: Path, max_chars: int = 600) -> list[Chunk]:
    return [c for f in sorted(d.glob("*.md")) for c in chunk_text(f.stem, f.read_text(), max_chars)]


def chunk_text(stem: str, text: str, max_chars: int = 600) -> list[Chunk]:
    out: list[Chunk] = []
    title, heading, buf, n = stem, "", [], 0

    def emit():
        nonlocal buf, n
        if buf:
            out.append(Chunk(stem, f"{stem}#{n:02d}", title, " ".join(buf)))
            n += 1
            buf = []

    for para in (p.strip() for p in re.split(r"\n\s*\n", text)):
        if para.startswith("# "):
            title = para[2:].strip()
        elif para:
            if para.startswith("## "):  # heading line, body may follow on the next line
                emit()
                heading, _, para = para[3:].partition("\n")
                heading, para = heading.strip(), para.strip()
                if not para:
                    continue
            if buf and sum(map(len, buf)) + len(para) > max_chars:
                emit()
            buf = buf or ([heading + "."] if heading else [])
            buf.append(para)
    emit()
    return out


class BM25:
    def __init__(self, docs: list[list[str]], k1: float = 1.5, b: float = 0.75):
        self.tf, self.k1, self.b = [Counter(d) for d in docs], k1, b
        self.len = [len(d) for d in docs]
        self.avg = sum(self.len) / max(len(docs), 1)
        df = Counter(t for d in docs for t in set(d))
        n = len(docs)
        self.idf = {t: math.log(1 + (n - c + 0.5) / (c + 0.5)) for t, c in df.items()}

    def scores(self, query: list[str]) -> np.ndarray:
        s = np.zeros(len(self.tf))
        for i, tf in enumerate(self.tf):
            for t in query:
                if t in tf:
                    s[i] += self.idf[t] * tf[t] * (self.k1 + 1) / (
                        tf[t] + self.k1 * (1 - self.b + self.b * self.len[i] / self.avg))
        return s


@dataclass
class Hit:
    chunk: Chunk
    dense: float | None
    bm25: float
    rrf: float


@dataclass
class Retrieval:
    hits: list[Hit]
    mode: str  # hybrid | bm25_only
    warn: str | None = None
    embed_tokens_est: int = 0  # estimated (chars/4) tokens of texts actually sent to the embedder


def _key(model: str, task: str, text: str) -> str:
    return hashlib.sha256(f"{model}|{task}|{text}".encode()).hexdigest()


class Retriever:
    def __init__(self, chunks: list[Chunk], embed_spec: ModelSpec):
        self.chunks, self.spec = chunks, embed_spec
        self.bm25 = BM25([tokens(c.text) for c in chunks])
        self.vecs: np.ndarray | None = None
        self._cache_file = Path(get_settings().cache_dir) / "embeddings.json"
        self._cache: dict[str, list[float]] = (json.loads(self._cache_file.read_text())
                                               if self._cache_file.exists() else {})

    async def _embed(self, texts: list[str], task: str) -> tuple[np.ndarray, int]:
        miss = [t for t in dict.fromkeys(texts) if _key(self.spec.model_id, task, t) not in self._cache]
        for i in range(0, len(miss), 100):
            batch = miss[i:i + 100]
            for attempt in range(3):  # free-tier rate limits: bounded backoff
                try:
                    vecs, _ = await providers.embed(self.spec, batch, task)
                    break
                except providers.ProviderError as e:
                    if not e.retryable or attempt == 2:
                        raise
                    await asyncio.sleep(2 * (attempt + 1))
            for t, v in zip(batch, vecs):
                self._cache[_key(self.spec.model_id, task, t)] = v
        if miss:
            self._cache_file.parent.mkdir(parents=True, exist_ok=True)
            self._cache_file.write_text(json.dumps(self._cache))
        m = np.array([self._cache[_key(self.spec.model_id, task, t)] for t in texts], dtype=float)
        return m / np.maximum(np.linalg.norm(m, axis=1, keepdims=True), 1e-12), sum(len(t) for t in miss) // 4

    async def search(self, query: str, k: int = TOP_K, scoped: bool = True) -> Retrieval:
        lex = self.bm25.scores(tokens(query))
        m = re.search(r"\blesson\s*(\d+)\b", query, re.I)  # metadata filter: "Lesson 3" -> lesson-3-* sources
        allowed = np.array([bool(m) and c.source_id.startswith(f"lesson-{m.group(1)}-") for c in self.chunks])
        scope = allowed if (scoped and allowed.any()) else np.ones(len(self.chunks), dtype=bool)
        dense, mode, warn, est = None, "hybrid", None, 0
        try:
            if self.vecs is None:
                self.vecs, est = await self._embed([c.text for c in self.chunks], "document")
            q, e2 = await self._embed([query], "query")
            dense, est = self.vecs @ q[0], est + e2
        except providers.ProviderError as e:
            mode, warn = "bm25_only", f"dense retrieval unavailable ({e.code}); using BM25 only"
        ranks = []
        for s in ([dense] if dense is not None else []) + [lex]:
            order = np.argsort(-s, kind="stable")
            r = np.empty(len(s)); r[order] = np.arange(len(s))
            ranks.append(1 / (RRF_K + r + 1))
        fused = np.where(scope, np.sum(ranks, axis=0), -1.0)
        # a chunk with no lexical and no dense signal is not evidence
        top = [i for i in np.argsort(-fused, kind="stable")[:k]
               if scope[i] and (lex[i] > 0 or (dense is not None and dense[i] > 0.5))]
        return Retrieval([Hit(self.chunks[i], None if dense is None else float(dense[i]), float(lex[i]),
                              float(fused[i])) for i in top], mode, warn, est)


def doc_retriever(docs: list[tuple[str, str]], spec: ModelSpec) -> Retriever:
    """Per-request retriever over documents the user uploaded. Never shared or cached across requests."""
    chunks = [c for name, text in docs for c in chunk_text(Path(name).stem or "document", text)]
    return Retriever(chunks, spec)


_retriever: Retriever | None = None


def get_retriever(spec: ModelSpec) -> Retriever:
    global _retriever
    if _retriever is None or _retriever.spec != spec:
        _retriever = Retriever(load_chunks(Path(get_settings().lessons_dir)), spec)
    return _retriever
