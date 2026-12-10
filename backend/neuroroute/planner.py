"""Candidate graphs -> score -> pick cheapest that meets the target -> validate."""
from . import policy as policy_mod
from .schemas import (Budget, BudgetClass, Candidate, Complexity, Estimate, InferRequest, Level, ModalityDecision,
                      NodeType, Plan, PlanNode, Policy, Route)


class PlanError(ValueError):
    pass


# (max_model_calls, max_escalations, deadline_s, max_cost_usd, reasoning)
CLASSES = {
    BudgetClass.EASY: (1, 0, 10, 0.02, "minimal"),
    BudgetClass.MODERATE: (2, 1, 30, 0.05, "low"),
    BudgetClass.HIGH_RISK: (4, 2, 60, 0.15, "higher"),
}
TARGET = {BudgetClass.EASY: 0.80, BudgetClass.MODERATE: 0.85, BudgetClass.HIGH_RISK: 0.90}
MODEL_CALL_NODES = {NodeType.GENERATE_FAST, NodeType.GENERATE_STRONG, NodeType.VERIFY, NodeType.VISION}
# ponytail: hand-set priors (grounding in retrieved context adds +0.15) until the Policy Tuner writes policy.json 
# (success by complexity, cost usd, latency ms) per candidate kind
PRIORS = {
    "fast": ({Complexity.SIMPLE: .90, Complexity.MODERATE: .70, Complexity.COMPLEX: .45}, 0.0005, 700),
    "strong": ({Complexity.SIMPLE: .95, Complexity.MODERATE: .90, Complexity.COMPLEX: .80}, 0.01, 2500),
}


def make_budget(est: Estimate, req: InferRequest) -> Budget:
    calls, esc, deadline, cost, reasoning = CLASSES[est.budget_class]
    p = req.preferences  # preferences may only tighten
    if p.max_latency_ms:
        deadline = min(deadline, p.max_latency_ms / 1000)
    if p.max_estimated_cost_usd:
        cost = min(cost, p.max_estimated_cost_usd)
    return Budget(max_model_calls=calls, max_escalations=esc, deadline_s=deadline, max_cost_usd=cost,
                  reasoning=reasoning)


VERIFY = PlanNode(id="verify", type=NodeType.VERIFY, purpose="verify the answer against the evidence",
                  component="strong", timeout_s=45, retries=1)
XVERIFY = VERIFY.model_copy(update={"component": "verifier", "purpose": "independent-family check of the answer"})
EVAL = PlanNode(id="evaluate", type=NodeType.EVALUATE, purpose="validate the output", timeout_s=5)


def _nodes(kind: str | None, est: Estimate, xverify: bool = False) -> list[PlanNode]:
    """Build one candidate graph. kind = model tier for generation, None for pure-tool graphs."""
    nodes: list[PlanNode] = []
    last = None
    if est.tool in ("calculator", "datetime", "quiz_score"):
        nodes.append(PlanNode(id="tool", type=NodeType.TOOL, purpose=f"run {est.tool}", component=est.tool,
                              args={"tool": est.tool}, timeout_s=5))
        return nodes + [EVAL.model_copy(update={"depends_on": ["tool"]})]
    if est.needs_retrieval:
        nodes.append(PlanNode(id="retrieve", type=NodeType.RETRIEVE, purpose="hybrid retrieval of lesson chunks",
                              component="retriever", timeout_s=30, retries=1))
        last = "retrieve"
    gen = NodeType.GENERATE_FAST if kind == "fast" else NodeType.GENERATE_STRONG
    args = {"mode": "quiz_json"} if est.tool == "quiz_create" else {}
    nodes.append(PlanNode(id="generate", type=gen, purpose=f"answer with the {kind} model", component=kind,
                          retries=1, depends_on=[last] if last else [], args=args, timeout_s=45))
    last = "generate"
    if est.tool == "quiz_create":
        nodes.append(PlanNode(id="tool", type=NodeType.TOOL, purpose="validate and store the quiz",
                              component="quiz_create", args={"tool": "quiz_create"}, depends_on=[last], timeout_s=5))
        last = "tool"
    if (est.budget_class is BudgetClass.HIGH_RISK or xverify) and est.tool is None:  # risk policy; adaptive_x verifies every answer
        nodes.append((XVERIFY if xverify else VERIFY).model_copy(update={"depends_on": [last]}))
        last = "verify"
    return nodes + [EVAL.model_copy(update={"depends_on": [last]})]


def _route(est: Estimate) -> Route:
    high = est.budget_class is BudgetClass.HIGH_RISK
    if est.needs_tool:
        return Route.TOOL_ASSISTED
    if est.needs_retrieval:
        return Route.COMPLEX_SYNTHESIS if high or est.complexity is Complexity.COMPLEX else Route.RAG_ANSWER
    return Route.ESCALATED_VERIFY if high else Route.DIRECT_FAST


def _learned(kind: str, est: Estimate, pol: Policy):
    b = policy_mod.bucket(pol, kind, _route(est), est.complexity)
    return b if b and b.n >= 3 else None  # too few observations: keep the hand-set prior


def prior(kind: str, est: Estimate, pol: Policy = policy_mod.HAND) -> float:
    b = _learned(kind, est, pol)
    if b:  # shrink toward the hand-set prior so a handful of cases cannot swing the planner
        hand = min(.99, PRIORS[kind][0][est.complexity] + (.15 if est.needs_retrieval else 0))
        return round((b.success_rate * b.n + hand * 2) / (b.n + 2), 3)
    return min(.99, PRIORS[kind][0][est.complexity] + (.15 if est.needs_retrieval else 0))


def _clarify(why: str) -> Plan:
    return Plan(route=Route.UNSUPPORTED_OR_CLARIFY, route_reason=why,
                nodes=[PlanNode(id="clarify", type=NodeType.CLARIFY, purpose=why, timeout_s=1)])


def plan(est: Estimate, budget: Budget, caps: frozenset[str] = frozenset(), pol: Policy = policy_mod.HAND,
         xverify: bool = False) -> Plan:
    """caps = optional roles that are configured (e.g. {"vision", "audio"})."""
    md = est.modality_decision
    if md is not ModalityDecision.TEXT_ONLY:
        role = "vision" if md is ModalityDecision.NEEDS_IMAGE else "audio"
        if not est.has_media:
            return _clarify(f"you referred to {'an image' if role == 'vision' else 'audio'} but none was attached")
        if role not in caps:
            return _clarify(f"{role} processing is not configured")
        if role == "vision":
            return Plan(route=Route.MULTIMODAL, route_reason="image attached: answered by the vision model",
                        nodes=[PlanNode(id="vision", type=NodeType.VISION, purpose="answer about the image",
                                        component="vision", timeout_s=45, retries=1),
                               EVAL.model_copy(update={"depends_on": ["vision"]})])
        base = plan(est.model_copy(update={"modality_decision": ModalityDecision.TEXT_ONLY, "has_media": False}),
                    budget, caps, pol, xverify)
        if base.route is Route.UNSUPPORTED_OR_CLARIFY:
            return base
        tr = PlanNode(id="transcribe", type=NodeType.TRANSCRIBE, purpose="transcribe the attached audio",
                      component="audio", timeout_s=60, retries=1)
        nodes = [tr] + [n.model_copy(update={"depends_on": n.depends_on or ["transcribe"]}) for n in base.nodes]
        return Plan(route=Route.MULTIMODAL, route_reason="audio attached: transcribed, then " + base.route_reason,
                    nodes=nodes, candidates=base.candidates)
    if est.intent.value == "unsupported":
        return _clarify("request is outside supported scope")
    return _plan_text(est, budget, pol, xverify)


def _plan_text(est: Estimate, budget: Budget, pol: Policy, xverify: bool = False) -> Plan:
    route = _route(est)
    if est.tool in ("calculator", "datetime", "quiz_score"):  # deterministic: no model tier to choose
        kinds = [None]
    elif est.risk is Level.HIGH:  # risk policy: high-risk requests always get the strong model
        kinds = ["strong"]
    else:
        kinds = ["fast", "strong"]
    cands = []
    for kind in kinds:
        if kind is None:
            succ, cost, lat = 0.97, 0.0, 10
        else:
            sp, cost, lat = PRIORS[kind]
            succ = prior(kind, est, pol)
            b = _learned(kind, est, pol)
            if b:  # measured on the dev split; ponytail: the strong bucket was measured with a verifier, so it overstates cost
                cost, lat = b.mean_cost_usd, b.mean_latency_ms
            else:
                cost, lat = cost + (0.0002 if est.needs_retrieval else 0), lat + (600 if est.needs_retrieval else 0)
                if est.budget_class is BudgetClass.HIGH_RISK and est.tool is None:  # verifier adds a strong call
                    succ, cost, lat = min(.99, succ + .05), cost + PRIORS["strong"][1], lat + PRIORS["strong"][2]
        cands.append((kind, Candidate(route=route, node_types=[n.type for n in _nodes(kind, est, xverify)],
                                      expected_cost_usd=cost, expected_latency_ms=lat, expected_success=succ)))
    ok = [c for _, c in cands if c.expected_success >= TARGET[est.budget_class]]
    kind, best = (min(((k, c) for k, c in cands if c in ok), key=lambda kc: kc[1].expected_cost_usd) if ok
                  else max(cands, key=lambda kc: kc[1].expected_success))
    for _, c in cands:
        c.chosen = c is best
        if not c.chosen:
            c.rejection_reason = ("costlier than the chosen candidate" if c in ok
                                  else f"expected success {c.expected_success:.2f} below target "
                                       f"{TARGET[est.budget_class]:.2f}")
    what = "deterministic tool" if kind is None else f"{kind} model"
    reason = (f"{est.complexity.value} request needing "
              f"{'retrieval' if est.needs_retrieval else 'no retrieval'}"
              f"{' + ' + est.tool if est.tool else ''}, budget class {est.budget_class.value}: "
              + (f"cheapest candidate meeting target {TARGET[est.budget_class]:.2f} is the {what}" if ok
                 else f"no candidate meets target; highest-success candidate ({what}) chosen"))
    return Plan(route=route, route_reason=reason, nodes=_nodes(kind, est, xverify), candidates=[c for _, c in cands])


def validate(p: Plan, b: Budget, used_calls: int = 0) -> None:
    ids = [n.id for n in p.nodes]
    if len(set(ids)) != len(ids):
        raise PlanError("duplicate node ids")
    if len(ids) > b.max_nodes:
        raise PlanError("too many nodes")
    deps = {n.id: n.depends_on for n in p.nodes}
    if any(d not in deps for ds in deps.values() for d in ds):
        raise PlanError("unknown dependency")
    seen: set[str] = set()
    while len(seen) < len(deps):  # Kahn-style: a cycle leaves nodes that never become ready
        ready = [i for i, ds in deps.items() if i not in seen and all(d in seen for d in ds)]
        if not ready:
            raise PlanError("cycle in plan")
        seen.update(ready)
    if used_calls + sum(n.type in MODEL_CALL_NODES for n in p.nodes) > b.max_model_calls:
        raise PlanError("plan exceeds model-call budget")


def escalation_plan(action: str, est: Estimate) -> Plan:
    """A short follow-up graph; earlier outputs (retrieval, answer) are seeded into the executor."""
    if action == "verify":
        nodes = [VERIFY, EVAL.model_copy(update={"depends_on": ["verify"]})]
        why = "verify the existing answer"
    else:
        nodes = []
        if action == "more_context":
            nodes.append(PlanNode(id="retrieve", type=NodeType.RETRIEVE, purpose="wider retrieval (more chunks, all lessons)",
                                  component="retriever", timeout_s=30, retries=1, args={"k": "8", "scope": "all"}))
        nodes.append(PlanNode(id="generate", type=NodeType.GENERATE_STRONG, purpose="regenerate with the strong model",
                              component="strong", retries=1, timeout_s=45,
                              depends_on=["retrieve"] if action == "more_context" else [],
                              args={"mode": "quiz_json"} if est.tool == "quiz_create" else {}))
        nodes.append(EVAL.model_copy(update={"depends_on": ["generate"]}))
        why = {"more_context": "wider retrieval and the strong model", "stronger_model": "the strong model"}[action]
    return Plan(route=Route.ESCALATED_VERIFY, route_reason=f"escalation: {why}", nodes=nodes)
