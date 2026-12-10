"""Bounded escalation policy. Returns the next action, or the reason to stop. Never loops silently."""
from dataclasses import dataclass

from .schemas import Budget, Termination



@dataclass
class Decision:
    action: str | None  # more_context | stronger_model | verify | None
    reason: str
    termination: Termination | None = None


def next_step(*, score: float, threshold: float, prev_score: float | None, budget: Budget, escalations: int,
              calls_used: int, elapsed_s: float, spend_ok: bool, retrieval: bool, weak_retrieval: bool,
              did_more_context: bool, used_strong: bool, have_verify: bool, has_answer: bool,
              min_delta: float = 0.05, allowed: frozenset = frozenset({"more_context", "stronger_model", "verify"})) -> Decision:
    if score >= threshold:
        return Decision(None, f"confidence {score:.2f} >= {threshold:.2f}", Termination.THRESHOLD_MET)
    if escalations >= budget.max_escalations:
        return Decision(None, f"confidence {score:.2f} < {threshold:.2f}; escalation limit reached",
                        Termination.MAX_ESCALATIONS)
    if prev_score is not None and score - prev_score < min_delta:
        return Decision(None, f"escalation raised confidence by {score - prev_score:+.2f} (< {min_delta})",
                        Termination.DIMINISHING_RETURNS)
    if not spend_ok:
        return Decision(None, "spend cap reached", Termination.SPEND_CAP)
    if elapsed_s > 0.8 * budget.deadline_s:
        return Decision(None, "request deadline nearly used", Termination.BUDGET_EXHAUSTED)
    if calls_used + 1 > budget.max_model_calls:
        return Decision(None, "model-call budget used", Termination.BUDGET_EXHAUSTED)
    why = f"confidence {score:.2f} < {threshold:.2f}"
    if retrieval and weak_retrieval and not did_more_context and "more_context" in allowed:
        return Decision("more_context", why + "; retrieval weak, widening context")
    if not used_strong and "stronger_model" in allowed:
        return Decision("stronger_model", why + "; retrying with the stronger model")
    if not have_verify and has_answer and "verify" in allowed:
        return Decision("verify", why + "; adding a verifier")
    return Decision(None, why + "; no further escalation step available", Termination.SAFE_STOP)
