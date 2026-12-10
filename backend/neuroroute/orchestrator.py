"""LangGraph executor. Every node goes through `traced`, which owns timing, retries and cost."""
import asyncio
import operator
import time
import json
from dataclasses import dataclass, field
from typing import Annotated, Any, TypedDict

from langgraph.graph import END, START, StateGraph

import re

from . import providers, rag, tools
from .config import ModelSpec, SpendGuard, cost_usd, get_settings
from .schemas import Budget, NodeRecord, NodeStatus, NodeType, Plan, PlanNode


@dataclass
class Ctx:
    question: str
    budget: Budget
    specs: dict[str, ModelSpec]  # role -> spec
    guard: SpendGuard
    req_cost: float = 0.0
    note: str = ""  # reason used by the clarify node
    max_tokens: int = 600
    tool_input: dict | None = None
    chains: dict[str, list[ModelSpec]] = field(default_factory=dict)  # role -> [primary, fallbacks...]
    images: list = field(default_factory=list)  # [(mime, b64)]
    audio: tuple | None = None  # (name, mime, bytes)
    docs: list = field(default_factory=list)  # [(filename, text)] uploaded by the user for this request
    emit: Any = None  # optional callable(dict): live progress events for the streaming endpoint
    round: int = 0
    xverify: bool = False  # verify with the independent-family `verifier` role instead of the strong model
    neutral: bool = False  # fixed pipelines on non-lesson data: do not describe the corpus as a children's app
    general: bool = False  # fixed pipelines: one prompt for every request, so it must handle both kinds


@dataclass
class Out:
    value: Any
    spec: ModelSpec | None = None
    in_tok: int | None = None
    out_tok: int | None = None
    cost: float | None = None  # explicit cost overrides price-table lookup
    src: str | None = None  # tokens_source override
    warn: str | None = None  # degraded-but-completed note


class State(TypedDict):
    outputs: Annotated[dict, lambda a, b: {**a, **b}]
    records: Annotated[list, operator.add]


SYSTEM = "You are a concise, accurate assistant. Answer directly."
RAG_SYSTEM = ("Answer using ONLY the numbered context. Cite the sources you use like [S1]. If the context does not "
              "contain the answer, reply exactly: Not in the supplied material. Be concise.")
QUIZ_SYSTEM = ("Create a multiple-choice quiz using ONLY the numbered context. Follow the requested number of "
               'questions. Reply with JSON only: {"questions":[{"question":str,"choices":[4 strings],'
               '"answer_index":int}]}')
GENERAL_SYSTEM = ("You are a concise, accurate assistant for a children's learning app. Numbered context from the "
                  "lesson materials may be provided and may be irrelevant. If the question is about the lessons or "
                  "supplied material, answer ONLY from the context, cite sources like [S1], and if the context does "
                  "not contain the answer reply exactly: Not in the supplied material. If the question is a general "
                  "question unrelated to the lessons, answer it directly from your own knowledge without citing.")
GENERAL_NEUTRAL = ("You are a concise, accurate assistant. Numbered context may be provided and may be irrelevant. If the question "
                   "can be answered from the context, answer from it and cite sources like [S1]; if it needs the context and the "
                   "context lacks the answer, reply exactly: Not in the supplied material. Otherwise answer directly from your own knowledge.")
NOT_FOUND = "not in the supplied material"


def _context(outs: dict) -> str:
    return "\n\n".join(f"[S{i}] ({h['source_name']} / {h['chunk_id']})\n{h['text']}"
                        for i, h in enumerate(outs["retrieve"]["hits"], 1))


async def _retrieve(node: PlanNode, ctx: Ctx, outs: dict) -> Out:
    k = int(node.args.get("k", rag.TOP_K))
    ret = rag.doc_retriever(ctx.docs, ctx.specs["embed"]) if ctx.docs else rag.get_retriever(ctx.specs["embed"])
    r = await ret.search(ctx.question, k, scoped=node.args.get("scope") != "all")
    hits = [{"source_id": h.chunk.source_id, "chunk_id": h.chunk.chunk_id, "source_name": h.chunk.source_name,
             "text": h.chunk.text, "dense": h.dense, "bm25": h.bm25, "retrieval_score": h.dense if h.dense is not None
             else h.bm25} for h in r.hits]
    price = get_settings().embed_price_in_per_m
    return Out({"hits": hits, "mode": r.mode}, ctx.specs["embed"] if r.mode == "hybrid" else None,
               r.embed_tokens_est or None, None, None if price is None else r.embed_tokens_est * price / 1e6,
               "estimated(chars/4)", r.warn)


async def _generate(node: PlanNode, ctx: Ctx, outs: dict) -> Out:
    if not ctx.guard.allow() or ctx.req_cost > ctx.budget.max_cost_usd:
        raise providers.SpendCapError
    quiz = node.args.get("mode") == "quiz_json"
    system, prompt = SYSTEM, ctx.question
    if "transcribe" in outs:
        prompt = f"{ctx.question}\n\nAudio transcript:\n{outs['transcribe']['text']}"
    if "retrieve" in outs:
        system = QUIZ_SYSTEM if quiz else (GENERAL_NEUTRAL if ctx.neutral else GENERAL_SYSTEM) if ctx.general else RAG_SYSTEM
        prompt = f"Context:\n{_context(outs)}\n\nRequest: {prompt}"
    r, spec, note = await providers.complete_with_fallback(
        ctx.chains[node.component], system, prompt, max_tokens=1500 if quiz else ctx.max_tokens,
        json_mode=quiz, timeout=node.timeout_s)
    return Out({"text": r.text, "finish": r.finish}, spec, r.in_tok, r.out_tok, warn=note)


VERIFY_SYSTEM = ('You verify an answer. Reply with JSON only: {"verdict": "supported"|"partially_supported"|'
                 '"insufficient"|"contradicted", "issues": [short strings]}. "supported" = every claim is backed by '
                 'the context. "contradicted" = a claim conflicts with the context, or the context itself contains '
                 'conflicting statements the answer does not acknowledge. With no context, judge factual correctness.')


async def _verify(node: PlanNode, ctx: Ctx, outs: dict) -> Out:
    if not ctx.guard.allow() or ctx.req_cost > ctx.budget.max_cost_usd:
        raise providers.SpendCapError
    ctxt = _context(outs) if "retrieve" in outs else "(none)"
    prompt = f"Context:\n{ctxt}\n\nQuestion: {ctx.question}\n\nAnswer to verify:\n{outs['generate']['text']}"
    chain = ctx.chains["verifier" if ctx.xverify and "verifier" in ctx.chains else "strong"]
    try:
        r, spec, note = await providers.complete_with_fallback(chain, VERIFY_SYSTEM, prompt, max_tokens=400, json_mode=True,
                                                               timeout=node.timeout_s)
    except providers.ProviderError as e:
        if not ctx.xverify:
            raise
        # the independent verifier is an optional signal: degrade to "no verdict" instead of failing the request
        return Out({"verdict": "unknown", "issues": []}, warn=f"verifier unavailable ({e.code}); answer not independently checked")
    try:
        d = json.loads(r.text)
        verdict = d["verdict"] if d.get("verdict") in {"supported", "partially_supported", "insufficient",
                                                       "contradicted"} else "unknown"
        issues = [str(x)[:200] for x in d.get("issues", [])][:5]
    except (json.JSONDecodeError, AttributeError, TypeError):
        verdict, issues = "unknown", []
    return Out({"verdict": verdict, "issues": issues}, spec, r.in_tok, r.out_tok, warn=note)


async def _vision(node: PlanNode, ctx: Ctx, outs: dict) -> Out:
    if not ctx.guard.allow() or ctx.req_cost > ctx.budget.max_cost_usd:
        raise providers.SpendCapError
    r, spec, note = await providers.complete_with_fallback(
        ctx.chains["vision"], "Answer the user's question about the attached image. Be concise and describe only "
        "what is visible.", ctx.question, max_tokens=ctx.max_tokens, media=ctx.images, timeout=node.timeout_s)
    return Out({"text": r.text, "finish": r.finish}, spec, r.in_tok, r.out_tok, warn=note)


async def _transcribe(node: PlanNode, ctx: Ctx, outs: dict) -> Out:
    name, mime, data = ctx.audio
    r = await providers.transcribe(ctx.specs["audio"], data, name, mime, node.timeout_s)
    # transcription is billed per audio duration, not per token: cost stays unknown (None) on purpose
    return Out({"text": r.text}, ctx.specs["audio"], r.in_tok, r.out_tok)


async def _tool(node: PlanNode, ctx: Ctx, outs: dict) -> Out:
    kind = node.args["tool"]
    if kind not in tools.ALLOWED:
        raise tools.ToolError(f"tool {kind!r} is not allow-listed")
    if kind == "calculator":
        return Out(tools.calculator(ctx.question))
    if kind == "datetime":
        return Out(tools.datetime_now(ctx.question))
    if kind == "quiz_score":
        return Out(tools.quiz_score(ctx.tool_input))
    return Out(tools.quiz_create(outs["generate"]["text"], ctx.question))


# support below is reported as a signal; the score decides acceptance
_WORDS = lambda t: {w for w in rag.tokens(t) if len(w) > 3}
# ponytail: hand-set thresholds; the Policy Tuner and calibrator replace them 
MIN_DENSE, MIN_BM25 = 0.65, 2.0  # live check: related ~0.7+, unrelated up to ~0.59


async def _evaluate(node: PlanNode, ctx: Ctx, outs: dict) -> Out:
    """Deterministic evidence/output checks. Emits signals only; confidence.py turns them into a score."""
    if "tool" in outs:
        return Out({"valid": True, "signals": {"tool_success": True, "output_usable": True}})
    g = outs.get("generate") or outs["vision"]
    sig: dict = {"non_empty": bool(g["text"].strip()), "not_truncated": g["finish"] not in ("length", "MAX_TOKENS")}
    ok = all(sig.values())
    sig["output_usable"] = ok
    if "verify" in outs:
        sig["verdict"] = outs["verify"]["verdict"]
    if "retrieve" in outs:
        hits = outs["retrieve"]["hits"]
        text = g["text"]
        cited = sorted({int(n) for n in re.findall(r"\[S(\d+)\]", text) if 1 <= int(n) <= len(hits)})
        refused = NOT_FOUND in text.lower()
        ctx_words = _WORDS(" ".join(h["text"] for h in hits))
        # judge only the answer's new claim words; words echoed from the question prove nothing either way
        ans_words = _WORDS(re.sub(r"\[S\d+\]", "", text)) - _WORDS(ctx.question)
        support = len(ans_words & ctx_words) / len(ans_words) if ans_words else 1.0
        top_d = max((h["dense"] for h in hits if h["dense"] is not None), default=None)
        top_b = max((h["bm25"] for h in hits), default=0.0)
        relevant = bool(hits) and ((top_d is not None and top_d >= MIN_DENSE) or top_b >= MIN_BM25)
        sig["general"] = ctx.general
        sig.update(retrieval_mode=outs["retrieve"]["mode"], top_dense=top_d, top_bm25=round(top_b, 3),
                   retrieval_relevant=relevant, cited_sources=cited, refused=refused,
                   evidence_support=round(support, 3))
        # either channel matching strongly is evidence: dense cosine 0.5..0.8 or BM25 0..6, each mapped to 0..1
        sig["relevance_score"] = max(max(0.0, min(1.0, (top_d - 0.5) / 0.3)) if top_d is not None else 0.0,
                                     min(1.0, top_b / 6))
        g["used_sources"] = cited
    return Out({"valid": ok, "signals": sig})


async def _clarify(node: PlanNode, ctx: Ctx, outs: dict) -> Out:
    return Out({"text": f"I can't process this yet: {node.purpose}. Please rephrase as a text-only question."})


HANDLERS = {NodeType.RETRIEVE: _retrieve, NodeType.VERIFY: _verify, NodeType.VISION: _vision,
            NodeType.TRANSCRIBE: _transcribe, NodeType.TOOL: _tool, NodeType.GENERATE_FAST: _generate, NodeType.GENERATE_STRONG: _generate,
            NodeType.EVALUATE: _evaluate, NodeType.CLARIFY: _clarify}


def traced(node: PlanNode, ctx: Ctx):
    async def run(state: State) -> dict:
        if any(d not in state["outputs"] for d in node.depends_on):  # upstream failed
            return {"outputs": {}, "records": [NodeRecord(node_id=node.id, node_type=node.type,
                    status=NodeStatus.SKIPPED, error_code="upstream_failed")]}
        handler = HANDLERS.get(node.type)
        if ctx.emit:
            ctx.emit({"type": "node_start", "round": ctx.round, "node_id": node.id, "node_type": node.type.value, "component": node.component})
        t0, wall = time.monotonic(), time.time()
        rec = dict(node_id=node.id, node_type=node.type, component=node.component, started_at=wall)
        out = None
        for attempt in range(1, node.retries + 2):
            rec["attempt"] = attempt
            try:
                if handler is None:
                    raise providers.ProviderError("not_implemented", node.type.value)
                out = await asyncio.wait_for(handler(node, ctx, state["outputs"]), node.timeout_s)
                rec["status"] = NodeStatus.COMPLETED
                break
            except tools.ToolError as e:
                rec.update(status=NodeStatus.FAILED, error_code="tool_error", error_message=str(e)[:200])
                break
            except providers.SpendCapError:
                rec.update(status=NodeStatus.FAILED, error_code="spend_cap")
                break
            except providers.ProviderError as e:
                rec.update(status=NodeStatus.FAILED, error_code=e.code, error_message=e.msg or None)
                if not e.retryable:
                    break
            except TimeoutError:
                rec.update(status=NodeStatus.FAILED, error_code="timeout")
            if attempt <= node.retries:
                await asyncio.sleep(min(2 ** attempt, 8))
        if out and out.spec:
            c = out.cost if out.cost is not None else cost_usd(out.spec, out.in_tok, out.out_tok)
            ctx.guard.record(c)
            ctx.req_cost += c or 0.0
            rec.update(provider=out.spec.provider, model_id=out.spec.model_id, input_tokens=out.in_tok,
                       output_tokens=out.out_tok, estimated_cost_usd=c,
                       tokens_source=out.src or ("provider" if out.in_tok is not None else None))
        if out and out.warn:
            rec["error_message"] = out.warn
        rec.update(finished_at=time.time(), duration_ms=round((time.monotonic() - t0) * 1000, 1))
        nr = NodeRecord(**rec)
        if ctx.emit:
            ctx.emit({"type": "node", "round": ctx.round, "node_id": nr.node_id, "node_type": nr.node_type.value, "status": nr.status.value,
                      "duration_ms": nr.duration_ms, "model": f"{nr.provider}:{nr.model_id}" if nr.model_id else nr.component,
                      "cost": nr.estimated_cost_usd, "error": nr.error_code})
        return {"outputs": {node.id: out.value} if out else {}, "records": [nr]}
    return run


async def execute(plan: Plan, ctx: Ctx, seed: dict | None = None) -> tuple[list[NodeRecord], dict]:
    g = StateGraph(State)
    for n in plan.nodes:
        g.add_node(n.id, traced(n, ctx))
    needed = {d for n in plan.nodes for d in n.depends_on}
    for n in plan.nodes:
        if not n.depends_on:
            g.add_edge(START, n.id)
        else:
            g.add_edge(n.depends_on, n.id)  # list form waits for all dependencies
        if n.id not in needed:
            g.add_edge(n.id, END)
    final = await g.compile().ainvoke({"outputs": dict(seed or {}), "records": []})
    return final["records"], final["outputs"]
