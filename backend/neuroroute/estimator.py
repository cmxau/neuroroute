"""Rules first (free); a small-model call only when the rules cannot decide."""
import json
import re
import time

from pydantic import BaseModel, ValidationError

from . import providers
from .config import ModelSpec, cost_usd
from .schemas import (DOC_MIMES, BudgetClass, Complexity, Estimate, InferRequest, Intent, Level, ModalityDecision,
                      NodeRecord, NodeStatus, NodeType)

I = re.I
DATETIME = re.compile(r"\bwhat(?:'s| is) (?:today'?s? )?(?:the )?(?:current )?(?:date|time|day)\b|\bwhat (?:day|time) (?:is it|of the week)\b|\btoday'?s date\b|\bcurrent (?:date|time)\b", re.I)
ARITH_MAX_WORDS = 25
ARITH = re.compile(r"\d+\s*[-+*/x×÷%]\s*\d+")
QUIZ_NEW = re.compile(r"\b(create|make|generate|write|build)\b.*\bquiz\b", I | re.S)
DOC = re.compile(r"\b(lessons?|notes?|uploaded|document|chapter|passage|according to|supplied material)\b", I)
RISK = re.compile(r"\b(medic\w*|dose|diagnos\w*|legal|lawsuit|suicide|self-harm|weapon|financial advice)\b", I)
COMPLEX = re.compile(r"\b(compare|contrast|analy[sz]e|evaluate|trade-?offs?|step[- ]by[- ]step|conflict\w*|"
                     r"synthesi[sz]e|prove|derive)\b", I)
AUDIO = re.compile(r"\b(this|the|attached)\s+(audio|recording|voice note)\b", I)
IMAGE = re.compile(r"\b(this|the|attached)\s+(image|photo|picture|screenshot)\b", I)


class ModelEstimate(BaseModel):
    intent: Intent
    complexity: Complexity
    risk: Level
    needs_retrieval: bool
    needs_tool: bool


def _modality(req: InferRequest) -> tuple[ModalityDecision, str, bool]:
    """(decision, reason, has_media). Audio takes precedence if both kinds are attached."""
    kinds = {x.mime.split("/")[0] for x in req.attachments}
    if "audio" in kinds:
        return ModalityDecision.NEEDS_AUDIO, "audio attachment", True
    if "image" in kinds:
        return ModalityDecision.NEEDS_IMAGE, "image attachment", True
    if AUDIO.search(req.message):
        return ModalityDecision.NEEDS_AUDIO, "audio referenced but none attached", False
    if IMAGE.search(req.message):
        return ModalityDecision.NEEDS_IMAGE, "image referenced but none attached", False
    return ModalityDecision.TEXT_ONLY, "no image/audio attachment or reference", False


def budget_class(complexity: Complexity, risk: Level) -> BudgetClass:
    if risk is Level.HIGH or complexity is Complexity.COMPLEX:
        return BudgetClass.HIGH_RISK
    return BudgetClass.MODERATE if complexity is Complexity.MODERATE else BudgetClass.EASY


def _tool(req: InferRequest) -> str | None:
    if req.tool_input and "quiz_id" in req.tool_input:
        return "quiz_score"
    if QUIZ_NEW.search(req.message):
        return "quiz_create"
    if DATETIME.search(req.message):
        return "datetime"
    # a calculator request is short; a long word problem merely contains numbers such as "1/2" or "10%"
    has_doc = any(a.mime in DOC_MIMES for a in req.attachments)  # a question about an attached document is not arithmetic ("9/11")
    return "calculator" if ARITH.search(req.message) and len(req.message.split()) <= ARITH_MAX_WORDS and not has_doc else None


def rules(req: InferRequest) -> tuple[Estimate, bool]:
    """Returns (estimate, ambiguous). Ambiguous = long text with no keyword evidence."""
    m = req.message
    words = len(m.split())
    tool = _tool(req)
    doc, risk, cx = (bool(r.search(m)) for r in (DOC, RISK, COMPLEX))
    doc = doc or bool(req.context_id) or tool == "quiz_create" or any(a.mime in DOC_MIMES for a in req.attachments)
    complexity = (Complexity.COMPLEX if cx or words > 60 else
                  Complexity.MODERATE if doc or tool else Complexity.SIMPLE)
    intent = (Intent.TOOL_ACTION if tool else Intent.DOCUMENT_QA if doc else Intent.REASONING if cx else
              Intent.SUMMARIZATION if re.search(r"\bsummar", m, I) else
              Intent.EXPLANATION if re.search(r"\b(explain|why|how)\b", m, I) else Intent.FACTUAL)
    level = Level.HIGH if risk else Level.LOW
    modality, why, media = _modality(req)
    ambiguous = not (tool or doc or risk or cx) and words > 20
    return Estimate(intent=intent, complexity=complexity, risk=level, needs_retrieval=doc, needs_tool=tool is not None, tool=tool,
                    modality_decision=modality, modality_reason=why, has_media=media,
                    budget_class=budget_class(complexity, level),
                    rationale=f"rules: tool={tool} doc={doc} risk={risk} complex={cx} words={words}"), ambiguous


SYSTEM = ("Classify the user request. Reply with JSON only: "
          '{"intent": factual|explanation|summarization|document_qa|tool_action|reasoning|unsupported, '
          '"complexity": simple|moderate|complex, "risk": low|medium|high, '
          '"needs_retrieval": bool, "needs_tool": bool}')


async def estimate(req: InferRequest, fast: ModelSpec) -> tuple[Estimate, NodeRecord | None]:
    est, ambiguous = rules(req)
    if not ambiguous:
        return est, None
    t0, t_wall = time.monotonic(), time.time()
    rec = dict(node_id="estimate", node_type=NodeType.ESTIMATE, component="estimator",
               provider=fast.provider, model_id=fast.model_id, started_at=t_wall)
    try:
        r = await providers.complete(fast, SYSTEM, req.message, max_tokens=400, json_mode=True, timeout=15)  # a reasoning model spends tokens thinking: 120 returned empty text
        rec.update(input_tokens=r.in_tok, output_tokens=r.out_tok, tokens_source="provider", estimated_cost_usd=cost_usd(fast, r.in_tok, r.out_tok))
        m = ModelEstimate.model_validate(json.loads(r.text))
        est = est.model_copy(update={**m.model_dump(exclude={"needs_tool"}), "budget_class": budget_class(m.complexity, m.risk),
                                     "rationale": "small-model estimate (rules were ambiguous)"})
        rec.update(status=NodeStatus.COMPLETED)
    except (providers.ProviderError, ValidationError, ValueError, KeyError) as e:
        est = est.model_copy(update={"rationale": f"rules fallback: model estimate failed ({type(e).__name__})"})
        rec.update(status=NodeStatus.FAILED, error_code=getattr(e, "code", "bad_output"))
    rec.update(finished_at=time.time(), duration_ms=round((time.monotonic() - t0) * 1000, 1))
    return est, NodeRecord(**rec)
