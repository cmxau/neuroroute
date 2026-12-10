"""Transparent weighted confidence from observable signals. Heuristic: calibrated stays False until the
calibrator  reports a held-out error."""
from .schemas import Confidence, Policy

from . import policy as policy_mod

THRESHOLD = policy_mod.HAND.confidence_threshold  # hand-set defaults; the active policy may override
VERDICT = {"supported": 1.0, "partially_supported": 0.6, "insufficient": 0.3, "contradicted": 0.1}


def score(sig: dict, prior: float, pol: Policy | None = None) -> Confidence:
    parts: list[tuple[float, float]] = []  # (value, weight)
    verdict = VERDICT.get(sig.get("verdict"))
    if "tool_success" in sig:
        s = 0.97 if sig["tool_success"] else 0.0
        parts = [(s, 1.0)]
    elif "retrieval_relevant" in sig and not (sig.get("general") and not sig["retrieval_relevant"] and not sig["refused"]):
        # (a general-purpose pipeline answering an unrelated question has no evidence to score: use the prior)
        if sig["refused"]:  # abstaining is right only when retrieval found nothing relevant
            parts = [(0.35 if sig["retrieval_relevant"] else 0.85, 1.0)]
        else:
            parts = [(sig["relevance_score"], .30), (sig["evidence_support"], .30), (1.0 if sig["cited_sources"] else 0.0, .15)]
    else:
        parts = [(prior, 1.0)]  # no applicable evidence signal: fall back to the prior
    if verdict is not None:
        parts.append((verdict, .25 if "retrieval_relevant" in sig else .5))
    s = sum(v * w for v, w in parts) / sum(w for _, w in parts)
    if not sig.get("output_usable", True):
        s = min(s, 0.2)
    s = round(s, 3)
    label = ("abstained (no relevant evidence)" if sig.get("refused") and not sig.get("retrieval_relevant")
             else "supported" if s >= 0.8 else "partially supported" if s >= 0.6 else "weak")
    cal = (pol or policy_mod.HAND).calibration
    prob = round(platt(cal.params, s), 3) if cal and cal.heldout_error is not None and (cal.heldout_auc or 0) >= 0.6 and cal.params else None  # low ECE alone is a base-rate artefact; require discrimination too
    return Confidence(score=s, label=label, calibrated_probability=prob, calibrated=prob is not None, signals={k: v for k, v in sig.items() if isinstance(v, (float, int, bool, type(None)))}
                      | {"prior_success": prior})


def platt(params: list[float], x: float) -> float:
    """Platt scaling: P(correct) = sigmoid(a * score + b)."""
    import math
    a, b = params
    return 1 / (1 + math.exp(-(a * x + b)))
