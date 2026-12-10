"""The active routing policy: thresholds, priors, calibrator. Hand-set until the tuner writes policy.json."""
from pathlib import Path

from .schemas import BudgetClass, Complexity, Policy, Route

HAND = Policy(version=0, source="hand_set",
              confidence_threshold={BudgetClass.EASY: 0.60, BudgetClass.MODERATE: 0.70, BudgetClass.HIGH_RISK: 0.80},
              escalation_min_delta=0.05)
PATH = Path(__file__).resolve().parents[2] / "data" / "policy.json"
_cache: Policy | None = None


def current() -> Policy:
    global _cache
    if _cache is None:
        _cache = Policy.model_validate_json(PATH.read_text()) if PATH.exists() else HAND
    return _cache


def save(p: Policy, path: Path = PATH) -> None:
    global _cache
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(p.model_dump_json(indent=2))
    if path == PATH:
        _cache = p


def reset() -> None:
    global _cache
    _cache = None


def bucket(p: Policy, tier: str, route: Route, complexity: Complexity):
    return next((x for x in p.priors if (x.tier, x.route, x.complexity) == (tier, route, complexity)), None)
