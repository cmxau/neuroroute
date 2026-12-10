import base64
import time
import uuid

from . import cache, confidence, escalation, estimator, orchestrator, planner, policy, store
from .config import exec_mode, fallbacks, get_guard, get_settings, registry
from .schemas import (DOC_MIMES, BudgetClass, Complexity, Estimate, Execution, Intent, Level, InferRequest, InferResponse, ModalityDecision, NodeRecord, NodeStatus, NodeType, PlanNode, Plan, Route, Source,
                      Status, Termination, Trace)


class NotConfigured(RuntimeError):
    pass


def _failure(records) -> tuple[Status, Termination] | None:
    codes = {r.error_code for r in records if r.status is NodeStatus.FAILED}
    if "spend_cap" in codes:
        return Status.FAILED, Termination.SPEND_CAP
    if codes == {"tool_error"}:
        return Status.STOPPED, Termination.SAFE_STOP
    return (Status.FAILED, Termination.PROVIDER_UNAVAILABLE) if codes else None


POLICIES = ("adaptive", "adaptive_x", "adaptive_untuned", "adaptive_no_escalation", "adaptive_no_estimator", "fixed_small",
            "fixed_full", "cascade_only")
# The product policy: adaptive routing plus an independent-family verifier. Without a configured verifier it plans exactly like `adaptive`.
DEFAULT_POLICY = "adaptive_x"
FIXED = {"fixed_small", "fixed_full", "cascade_only"}


def neutral_estimate() -> Estimate:
    """What a router sees when it has no estimator: a middling, retrieval-grounded text request."""
    return Estimate(intent=Intent.DOCUMENT_QA, complexity=Complexity.MODERATE, risk=Level.LOW, needs_retrieval=True,
                    needs_tool=False, modality_decision=ModalityDecision.TEXT_ONLY, modality_reason="not estimated",
                    budget_class=BudgetClass.MODERATE, rationale="no estimator: neutral defaults")


def fixed_plan(name: str) -> Plan:
    kind, verify = ("strong", True) if name == "fixed_full" else ("fast", False)
    nodes = [PlanNode(id="retrieve", type=NodeType.RETRIEVE, purpose="hybrid retrieval", component="retriever",
                              timeout_s=30, retries=1),
             PlanNode(id="generate", type=NodeType.GENERATE_STRONG if kind == "strong" else NodeType.GENERATE_FAST,
                      purpose=f"answer with the {kind} model", component=kind, retries=1, timeout_s=45,
                      depends_on=["retrieve"])]
    last = "generate"
    if verify:
        nodes.append(planner.VERIFY.model_copy(update={"depends_on": [last]}))
        last = "verify"
    nodes.append(planner.EVAL.model_copy(update={"depends_on": [last]}))
    return Plan(route=Route.RAG_ANSWER, route_reason=f"fixed pipeline {name}: always retrieve, {kind} model"
                + (", verifier" if verify else ""), nodes=nodes)


async def infer(req: InferRequest, policy_name: str = DEFAULT_POLICY, tag: str = "live", emit=None, neutral: bool = False) -> InferResponse:
    if policy_name not in POLICIES:
        raise ValueError(f"unknown policy {policy_name!r}")
    s = get_settings()
    pol = policy.HAND if policy_name in FIXED | {"adaptive_untuned"} else policy.current()
    specs = {m.role: m for m in registry(s)}
    for role in ("fast", "strong", "embed"):
        if not specs[role].configured:
            raise NotConfigured(f"{role} model is not configured; set NEUROROUTE_{role.upper()}_MODEL and its API key")
    t0 = time.monotonic()
    rid, created = f"req_{uuid.uuid4().hex[:12]}", time.time()
    use_cache = cache.enabled(tag, policy_name) and cache.eligible(req)
    q_emb = None
    if use_cache:
        hit, q_emb = await cache.lookup(req, specs["embed"])
        if hit:
            return _cache_response(req, hit, rid, created, t0, specs["embed"], s)

    if policy_name in FIXED | {"adaptive_no_estimator"}:
        est, est_rec = neutral_estimate(), None
    else:
        est, est_rec = await estimator.estimate(req, specs["fast"])
    if req.preferences.risk_sensitivity == "high" and policy_name not in FIXED:  # preferences only tighten
        est = est.model_copy(update={"risk": Level.HIGH, "budget_class": BudgetClass.HIGH_RISK})
    if emit:
        emit({"type": "estimate", "intent": est.intent.value, "complexity": est.complexity.value, "risk": est.risk.value,
              "budget_class": est.budget_class.value, "tool": est.tool, "needs_retrieval": est.needs_retrieval})
    budget = planner.make_budget(est, req)
    if policy_name in ("adaptive_no_escalation", "fixed_small", "fixed_full"):
        budget = budget.model_copy(update={"max_escalations": 0})
    if policy_name == "cascade_only":
        budget = budget.model_copy(update={"max_escalations": 1})
    caps = frozenset(r for r in ("vision", "audio") if r in specs and specs[r].configured)
    xv = policy_name == "adaptive_x" and "verifier" in specs and specs["verifier"].configured
    if xv:  # the independent verifier is one more model call
        budget = budget.model_copy(update={"max_model_calls": budget.max_model_calls + 1})
    plan = fixed_plan(policy_name) if policy_name in FIXED else planner.plan(est, budget, caps, pol, xv)
    planner.validate(plan, budget)
    if emit:
        emit({"type": "plan", "route": plan.route.value, "reason": plan.route_reason,
              "nodes": [{"id": n.id, "type": n.type.value, "component": n.component, "depends_on": n.depends_on} for n in plan.nodes]})
    allowed = frozenset({"stronger_model"}) if policy_name == "cascade_only" else frozenset(
        {"more_context", "stronger_model", "verify"})
    chains = {r: [specs[r]] + fallbacks(s, r) for r in specs}
    audio = next(((a.name, a.mime, base64.b64decode(a.data_b64)) for a in req.attachments
                  if a.mime.startswith("audio/")), None)
    ctx = orchestrator.Ctx(question=req.message, budget=budget, max_tokens=min(600, req.preferences.max_output_tokens or 600), specs=specs, guard=get_guard(),
                           tool_input=req.tool_input, chains=chains, audio=audio,
                           docs=[(a.name, base64.b64decode(a.data_b64).decode()) for a in req.attachments if a.mime in DOC_MIMES],
                           xverify=xv, emit=emit, neutral=neutral,
                           general=policy_name in FIXED | {"adaptive_no_estimator"},
                           images=[(a.mime, a.data_b64) for a in req.attachments if a.mime.startswith("image/")])
    ctx.req_cost = (est_rec.estimated_cost_usd or 0.0) if est_rec else 0.0

    records = [est_rec] if est_rec else []
    outputs: dict = {}
    escalations: list[str] = []
    conf, status, term = None, Status.COMPLETED, Termination.THRESHOLD_MET
    used_strong = any(n.type is NodeType.GENERATE_STRONG for n in plan.nodes)
    did_more_ctx, calls_used, prev_score, rnd = False, 0, None, 0
    cur = plan
    while True:
        recs, outs = await orchestrator.execute(cur, ctx, outputs)
        if rnd:  # tag follow-up rounds so the trace keeps every attempt
            recs = [r.model_copy(update={"node_id": f"{r.node_id}@e{rnd}"}) for r in recs]
        records += recs
        outputs = {**outputs, **outs}
        calls_used += sum(n.type in planner.MODEL_CALL_NODES for n in cur.nodes)
        fail = _failure(recs)
        if fail:
            status, term = fail
            if rnd and "generate" in outputs:  # keep the earlier answer if only an escalation step broke
                status = Status.STOPPED
            break
        if cur.route is Route.UNSUPPORTED_OR_CLARIFY:
            status, term = Status.STOPPED, Termination.UNSUPPORTED
            break
        ev = outputs["evaluate"]
        prior = planner.prior("strong" if used_strong else "fast", est, pol)
        conf = confidence.score(ev["signals"], prior, pol)
        if emit:
            emit({"type": "confidence", "round": rnd, "score": conf.score, "label": conf.label})
        sig = ev["signals"]
        d = escalation.next_step(
            score=conf.score, threshold=pol.confidence_threshold[est.budget_class], min_delta=pol.escalation_min_delta, allowed=allowed, prev_score=prev_score, budget=budget,
            escalations=rnd, calls_used=calls_used, elapsed_s=time.monotonic() - t0, spend_ok=get_guard().allow(),
            retrieval="retrieve" in outputs, did_more_context=did_more_ctx, used_strong=used_strong,
            weak_retrieval=not sig.get("retrieval_relevant", True) or bool(sig.get("refused") and sig.get("retrieval_relevant")),
            have_verify="verify" in outputs, has_answer="generate" in outputs and est.tool is None)
        if d.action is None:
            term = d.termination
            status = Status.COMPLETED if term is Termination.THRESHOLD_MET else Status.STOPPED
            if rnd:
                escalations.append(f"stop: {d.reason}")
            break
        escalations.append(f"round {rnd + 1}: {d.reason} -> {d.action}")
        prev_score, rnd = conf.score, rnd + 1
        ctx.round = rnd
        if emit:
            emit({"type": "escalate", "round": rnd, "action": d.action, "reason": d.reason})
        did_more_ctx |= d.action == "more_context"
        used_strong |= d.action in ("more_context", "stronger_model")
        cur = planner.escalation_plan(d.action, est)
        planner.validate(cur, budget, calls_used)
        if any(n.type is NodeType.GENERATE_STRONG for n in cur.nodes):  # new answer invalidates old verdict/eval
            outputs = {k: v for k, v in outputs.items() if k not in ("verify", "evaluate")}
        outputs.pop("evaluate", None)

    gen = outputs.get("tool") or outputs.get("generate") or outputs.get("vision") or outputs.get("clarify")
    used = set((outputs.get("generate") or {}).get("used_sources", []))
    sources = [Source(source_id=h["source_id"], chunk_id=h["chunk_id"], source_name=h["source_name"],
                      retrieval_score=h["retrieval_score"], excerpt=h["text"][:240], used_in_answer=i in used)
               for i, h in enumerate((outputs.get("retrieve") or {}).get("hits", []), 1)]
    err = next((r for r in records if r.error_code == "tool_error"), None)
    # tokens: provider-reported only (embedding tokens are estimated and shown per node); no paid call => 0 / 0.0
    toks = [(r.input_tokens or 0) + (r.output_tokens or 0) for r in records if r.tokens_source == "provider"]
    costs = [r.estimated_cost_usd for r in records if r.model_id]
    llm = [r for r in records if r.model_id and r.node_type is not NodeType.RETRIEVE]
    route = Route.ESCALATED_VERIFY if escalations and plan.route is not Route.UNSUPPORTED_OR_CLARIFY else plan.route
    reason = plan.route_reason + ("".join(f" | {e}" for e in escalations) if escalations else "")
    resp = InferResponse(
        request_id=rid, status=status,
        answer=(f"I couldn't do that: {err.error_message}" if err else
                gen["text"] if gen and status is not Status.FAILED else None),
        route=route, route_reason=reason, termination_reason=term, confidence=conf, sources=sources,
        execution=Execution(
            total_latency_ms=round((time.monotonic() - t0) * 1000, 1), total_tokens=sum(toks),
            estimated_cost_usd=None if None in costs else sum(costs),  # [] -> 0.0: nothing paid ran
            model_calls=len(llm), mode=exec_mode(s)),
        trace_url=f"/api/v1/traces/{rid}")
    if use_cache:
        cache.put(req, resp, q_emb)
    store.save(tag=tag, t=Trace(request_id=rid, created_at=created, message_preview=req.message[:140], estimate=est, budget=budget, plan=plan, nodes=records,
                     sources=sources, escalations=escalations, response=resp))
    return resp


def _cache_response(req, hit, rid, created, t0, embed_spec, s) -> InferResponse:
    src, src_id, kind, sim, k = hit
    store.cache_hit(k)
    orig = store.get(src_id)
    est = orig.estimate if orig else neutral_estimate()
    ms = round((time.monotonic() - t0) * 1000, 1)
    why = (f"Served from the semantic cache ({'exact text match' if kind == 'exact' else f'similarity {sim:.3f}'}) "
           f"of {src_id}; no model was called for the answer.")
    node = PlanNode(id="cache", type=NodeType.CACHE, purpose="exact / embedding-similarity answer lookup", component="cache")
    rec = NodeRecord(node_id="cache", node_type=NodeType.CACHE, component="cache", provider=embed_spec.provider,
                     model_id=embed_spec.model_id, status=NodeStatus.COMPLETED, duration_ms=ms)
    resp = src.model_copy(update=dict(
        request_id=rid, route=Route.SEMANTIC_CACHE, route_reason=why, termination_reason=Termination.THRESHOLD_MET,
        status=Status.COMPLETED, trace_url=f"/api/v1/traces/{rid}",
        execution=Execution(total_latency_ms=ms, total_tokens=0, estimated_cost_usd=0.0, model_calls=0, mode=exec_mode(s))))
    store.save(Trace(request_id=rid, created_at=created, message_preview=req.message[:140], estimate=est,
                     budget=planner.make_budget(est, req), plan=Plan(route=Route.SEMANTIC_CACHE, route_reason=why, nodes=[node]),
                     nodes=[rec], sources=resp.sources, escalations=[], response=resp))
    return resp
