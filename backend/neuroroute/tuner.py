"""Policy Tuner + calibrator. Offline replay of recorded benchmark rows (no API calls) -> data/policy.json.
`tune(split="dev")` fits on dev only; `evaluate_calibration()` reports held-out error on test and is the only thing
that may set `calibrated`. `update_priors` is the online feedback hook (live traces -> route priors)."""
import math
from collections import defaultdict

from . import bench, policy
from .planner import TARGET
from .schemas import BudgetClass, Calibration, Complexity, Policy, Route, RoutePrior

GRID = [x / 100 for x in range(50, 96, 5)]
ESTIMATED = {"adaptive", "adaptive_x", "adaptive_untuned", "adaptive_no_escalation"}  # budget class is only meaningful when the estimator ran
MIN_N = 10  # fewer replayed rows than this for a class: keep the hand-set threshold


def _rows(*splits: str) -> list[dict]:
    cases = {c["id"]: c for c in bench.load_cases()}
    latest = {}
    for r in bench.read_raw():
        if r["split"] in splits and r["status"] != "error" and r.get("conf") is not None:
            latest[r["key"]] = r | {"correct": bench.is_correct(cases[r["case_id"]], r.get("answer"))}  # current rubric
    return list(latest.values())


def fit_thresholds(rows: list[dict], base: Policy) -> dict:
    out = dict(base.confidence_threshold)
    for cls in BudgetClass:
        rs = [r for r in rows if r.get("budget_class") == cls.value and r["policy"] in ESTIMATED]
        if len(rs) < MIN_N:
            continue
        for t in GRID:  # lowest threshold whose accepted answers still meet the class's precision target
            acc = [r for r in rs if r["conf"] >= t]
            if len(acc) >= 5 and sum(r["correct"] for r in acc) / len(acc) >= TARGET[cls]:
                out[cls] = t
                break
    return out


def fit_platt(xs: list[float], ys: list[int], iters: int = 500, lr: float = 0.5) -> list[float]:
    a, b = 1.0, 0.0
    n = len(xs)
    for _ in range(iters):  # ponytail: plain gradient descent on log-loss; fine for 1 feature and ~100 points
        ga = gb = 0.0
        for x, y in zip(xs, ys):
            p = 1 / (1 + math.exp(-(a * x + b)))
            ga += (p - y) * x
            gb += p - y
        a, b = a - lr * ga / n, b - lr * gb / n
    return [round(a, 4), round(b, 4)]


def ece(ps: list[float], ys: list[int], bins: int = 5) -> float:
    tot = 0.0
    for i in range(bins):
        idx = [j for j, p in enumerate(ps) if i / bins <= p < (i + 1) / bins or (i == bins - 1 and p == 1)]
        if idx:
            tot += len(idx) / len(ps) * abs(sum(ps[j] for j in idx) / len(idx) - sum(ys[j] for j in idx) / len(idx))
    return round(tot, 4)


def cv_ece(xs: list[float], ys: list[int], folds: int = 5) -> float:
    """Mean ECE of Platt scaling fitted on k-1 folds and scored on the remaining fold (deterministic folds)."""
    from .confidence import platt
    errs = []
    for k in range(folds):
        tr = [i for i in range(len(xs)) if i % folds != k]
        te = [i for i in range(len(xs)) if i % folds == k]
        a, b = fit_platt([xs[i] for i in tr], [ys[i] for i in tr])
        errs.append(ece([platt([a, b], xs[i]) for i in te], [ys[i] for i in te]))
    return round(sum(errs) / folds, 4)


def fit_priors(rows: list[dict]) -> list[RoutePrior]:
    """Per-(tier, route, complexity) success/cost/latency from rows where the estimator ran (route + tier are then meaningful)."""
    g = defaultdict(list)
    for r in rows:
        if r["policy"] in ESTIMATED and r.get("tier") and r.get("est_complexity") and r.get("route"):
            g[(r["tier"], r["route"], r["est_complexity"])].append(r)
    return [RoutePrior(tier=k[0], route=Route(k[1]), complexity=Complexity(k[2]), success_rate=sum(x["correct"] for x in v) / len(v),
                       mean_cost_usd=sum(x["cost"] or 0 for x in v) / len(v), mean_latency_ms=sum(x["latency_ms"] or 0 for x in v) / len(v),
                       n=len(v)) for k, v in g.items()]


def tune(splits: tuple[str, ...] = ("dev", "dev2")) -> Policy:
    """Fits on development splits only. Test splits cannot be passed in."""
    if any(not s.startswith("dev") for s in splits):
        raise ValueError("only dev splits may be used for tuning")
    rows = _rows(*splits)
    if len(rows) < 30:
        raise ValueError(f"only {len(rows)} usable rows in {splits}; run the dev benchmark first")
    cur = policy.current()
    xs, ys = [r["conf"] for r in rows], [int(r["correct"]) for r in rows]
    new = Policy(version=cur.version + 1, source="tuned", fitted_on=f"{'+'.join(splits)}:{len(rows)} rows",
                 confidence_threshold=fit_thresholds(rows, policy.HAND), escalation_min_delta=cur.escalation_min_delta,
                 priors=fit_priors(rows),
                 calibration=Calibration(method="platt", params=fit_platt(xs, ys), cv_error=cv_ece(xs, ys), heldout_error=None))
    policy.save(new)
    return new


def evaluate_calibration(*splits: str) -> Calibration:
    """Held-out calibration error and AUC of the fitted calibrator; run only after tuning is frozen."""
    cur = policy.current()
    if not cur.calibration or not cur.calibration.params:
        raise ValueError("no calibrator fitted; run tune() first")
    rows = _rows(*splits)
    if len(rows) < 30:
        raise ValueError(f"only {len(rows)} rows in {splits}")
    from .confidence import platt
    ps = [platt(cur.calibration.params, r["conf"]) for r in rows]
    cal = cur.calibration.model_copy(update={"heldout_error": ece(ps, [int(r["correct"]) for r in rows]), "heldout_auc": bench.auc(rows)})
    policy.save(cur.model_copy(update={"calibration": cal}))
    return cal


def update_priors(traces) -> Policy:
    """Online feedback: fold completed traces into per-(tier, route, complexity) priors."""
    agg = defaultdict(lambda: [0, 0, 0.0, 0.0])
    for t in traces:
        r = t.response
        tier = ("tool" if any(n.type.value in ("CALCULATOR", "QUIZ_CREATE", "QUIZ_SCORE") for n in t.plan.nodes) else
                "strong" if any(n.type.value == "GENERATE_STRONG" for n in t.plan.nodes) else "fast")
        a = agg[(tier, r.route, t.estimate.complexity)]
        a[0] += 1
        a[1] += r.status.value == "completed"  # ponytail: "completed" is the live proxy; benchmark correctness is the better label
        a[2] += r.execution.estimated_cost_usd or 0
        a[3] += r.execution.total_latency_ms
    cur = policy.current()
    pri = [RoutePrior(tier=k[0], route=k[1], complexity=k[2], success_rate=v[1] / v[0], mean_cost_usd=v[2] / v[0],
                      mean_latency_ms=v[3] / v[0], n=v[0]) for k, v in agg.items()]
    new = cur.model_copy(update={"version": cur.version + 1, "source": "online_update", "priors": pri})
    policy.save(new)
    return new
