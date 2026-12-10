"""Benchmark runner: deterministic rubrics, resumable raw log, cost estimate, aggregation, exports.
Usage: python -m neuroroute.bench run --split dev|test --policies a,b --yes   |   report --split test"""
import argparse
import asyncio
import base64
import csv
import json
import platform
import random
import re
import statistics
import sys
import time
import uuid
from pathlib import Path

from . import engine, store
from .config import get_guard, get_settings, registry
from .schemas import InferRequest

ROOT = Path(__file__).resolve().parents[2] / "evals"
RAW = ROOT / "results" / "raw.jsonl"
RUNS = ROOT / "results" / "runs.jsonl"
# rough per-request cost (USD) used only for the pre-run estimate; real costs come from traces
# Mean per-request cost observed on the v1 test split (real runs), x1.5 margin for the harder v2 cases.
# ponytail: a flat per-policy mean; real costs always come from traces, this only gates the spend.
EST_COST = {"fixed_small": .0001, "fixed_full": .0034, "cascade_only": .0007, "adaptive": .0006, "adaptive_x": .0008,
            "adaptive_untuned": .0007, "adaptive_no_escalation": .0005, "adaptive_no_estimator": .0004}
RAG_LIKE = {"rag", "synthesis"}


def cfg() -> dict:
    return json.loads((ROOT / "config.json").read_text())


def load_cases(split: str | None = None) -> list[dict]:
    cs = [json.loads(line) for f in ("dataset.jsonl", "public.jsonl") if (ROOT / f).exists()
          for line in (ROOT / f).read_text().splitlines() if line.strip()]
    return [c for c in cs if split in (None, c["split"])]


def is_correct(case: dict, answer: str | None) -> bool:
    if not answer:
        return False
    a = answer.lower().replace(",", "")
    if case.get("numeric") is not None:
        nums = re.findall(r"-?\d+(?:\.\d+)?", a)
        if case.get("final"):  # worked solutions contain many numbers: only the last one is the answer
            nums = nums[-1:]
        return any(abs(float(n) - case["numeric"]) < 1e-6 for n in nums)
    if case.get("soft"):  # extractive QA: models answer in sentences, so accept >= 80% of the gold answer's words
        toks = lambda t: set(re.findall(r"\w+", t.replace("\u2212", "-")))
        got = toks(a)
        return all(any(alt in a or (toks(alt) and len(toks(alt) & got) / len(toks(alt)) >= .8) for alt in grp) for grp in case["check"])
    return all(any(alt in a for alt in grp) for grp in case["check"])


def read_raw() -> list[dict]:
    return [json.loads(line) for line in RAW.read_text().splitlines() if line.strip()] if RAW.exists() else []


async def run_one(policy: str, case: dict, run: int, run_id: str) -> dict:
    row = dict(key=f"{policy}|{case['id']}|{run}", run_id=run_id, policy=policy, case_id=case["id"],
               split=case["split"], category=case["category"], run=run, ts=time.time(),
               dataset_version=case.get("version", "v1"))
    try:
        doc = case.get("doc")
        att = [dict(name=doc["name"], mime="text/plain", data_b64=base64.b64encode(doc["text"].encode()).decode())] if doc else []
        r = await engine.infer(InferRequest(message=case["message"], context_id=case.get("context_id"), attachments=att),
                               policy_name=policy, tag=f"bench:{run_id}", neutral=case.get("version") == "v3")
    except Exception as e:  # recorded, never silently dropped
        return row | dict(status="error", term=None, route=None, route_ok=False, correct=False, grounded=None,
                          latency_ms=None, tokens=0, cost=None, model_calls=0, conf=None, escalations=0,
                          error=f"{type(e).__name__}: {str(e)[:200]}", answer=None)
    t = store.get(r.request_id)
    sig = r.confidence.signals if r.confidence else {}
    grounded = (any(s.used_in_answer for s in r.sources) and sig.get("evidence_support", 0) >= 0.5
                if case["category"] in RAG_LIKE else None)
    return row | dict(
        status=r.status.value, term=r.termination_reason.value, route=r.route.value,
        route_ok=r.route.value in case["expected_routes"], correct=is_correct(case, r.answer), grounded=grounded,
        latency_ms=r.execution.total_latency_ms, tokens=r.execution.total_tokens, cost=r.execution.estimated_cost_usd,
        model_calls=r.execution.model_calls, conf=r.confidence.score if r.confidence else None,
        conf_label=r.confidence.label if r.confidence else None, escalations=len([e for e in t.escalations if e.startswith("round")]),
        request_id=r.request_id,
        tier=("tool" if any(n.type.value == "tool" for n in t.plan.nodes) else
              "strong" if any(n.type.value == "generate_strong" for n in t.plan.nodes) else "fast"),
        est_complexity=t.estimate.complexity.value, est_intent=t.estimate.intent.value,
        budget_class=t.estimate.budget_class.value, evidence_support=sig.get("evidence_support"),
        answer=(r.answer or "")[:600], error=None)


def todo(cases, policies, runs, force=False):
    done = set() if force else {r["key"] for r in read_raw() if r["status"] != "error"}
    return [(p, c, n) for p in policies for c in cases for n in range(1, runs + 1) if f"{p}|{c['id']}|{n}" not in done]


def estimate(jobs) -> float:
    return sum(EST_COST[p] for p, _, _ in jobs)


async def run_jobs(jobs, concurrency: int, run_id: str, progress: dict | None = None) -> None:
    RAW.parent.mkdir(parents=True, exist_ok=True)
    sem, lock, n = asyncio.Semaphore(concurrency), asyncio.Lock(), 0

    async def one(p, c, k):
        nonlocal n
        async with sem:
            if not get_guard().allow():  # lifetime spend cap
                row = dict(key=f"{p}|{c['id']}|{k}", run_id=run_id, policy=p, case_id=c["id"], split=c["split"],
                           category=c["category"], run=k, ts=time.time(), status="error", correct=False,
                           error="spend cap reached", conf=None, escalations=0, cost=None, tokens=0, model_calls=0)
            else:
                row = await run_one(p, c, k, run_id)
        async with lock:
            with RAW.open("a") as f:
                f.write(json.dumps(row) + "\n")
            n += 1
            if progress is not None:
                progress.update(done=n, spent_usd=round(store.total_cost(), 5))
            if n % 10 == 0:
                print(f"  {n}/{len(jobs)} done, lifetime spend ${store.total_cost():.4f}", flush=True)
    await asyncio.gather(*(one(*j) for j in jobs))


def pct(xs, q):
    xs = sorted(xs)
    return statistics.quantiles(xs, n=100)[q - 1] if len(xs) >= 20 else None  # too few samples => no P95


def _case_means(rows: list[dict], f) -> dict[str, float]:
    """Mean of f over repeats, per case. Cases are the unit of resampling (repeats of a case are not independent)."""
    g: dict[str, list[float]] = {}
    for r in rows:
        v = f(r)
        if v is not None:
            g.setdefault(r["case_id"], []).append(float(v))
    return {k: statistics.fmean(v) for k, v in g.items()}


def bootstrap(xs: list[float], n: int = 2000, seed: int = 0) -> tuple[float, float, float] | None:
    """(mean, lo, hi) 95% percentile interval of the mean, resampling cases."""
    if len(xs) < 5:
        return None
    rng = random.Random(seed)
    means = sorted(statistics.fmean(rng.choices(xs, k=len(xs))) for _ in range(n))
    return statistics.fmean(xs), means[int(.025 * n)], means[int(.975 * n)]


def paired(rows: list[dict], a: str, b: str) -> dict | None:
    """Paired cluster bootstrap of (a - b) per metric over the cases both policies ran."""
    out = {}
    for name, f in (("success", lambda r: r["correct"]), ("cost", lambda r: r.get("cost")), ("latency", lambda r: r.get("latency_ms"))):
        ma = _case_means([r for r in rows if r["policy"] == a], f)
        mb = _case_means([r for r in rows if r["policy"] == b], f)
        ks = sorted(set(ma) & set(mb))
        ci = bootstrap([ma[k] - mb[k] for k in ks])
        if ci:
            out[name] = dict(diff=ci[0], lo=ci[1], hi=ci[2], cases=len(ks))
    return out or None


def controls(rows: list[dict], policy: str = "adaptive") -> dict | None:
    """Offline controls from recorded rows ($0): is routing better than chance, and how far from perfect?
    - random router: sends each request to the strong pipeline with probability p, chosen so its expected cost equals
      `policy`'s mean cost; per-case expected success is the mix of the two fixed pipelines' per-case outcomes.
    - oracle: knows per case which fixed pipeline is correct and takes the cheaper correct one (an upper bound)."""
    need = {policy, "fixed_small", "fixed_full"}
    if not need <= {r["policy"] for r in rows}:
        return None
    f = lambda p, g: _case_means([r for r in rows if r["policy"] == p], g)
    s_s, s_f, s_a = (f(p, lambda r: r["correct"]) for p in ("fixed_small", "fixed_full", policy))
    c_s, c_f, c_a = (f(p, lambda r: r.get("cost")) for p in ("fixed_small", "fixed_full", policy))
    ks = sorted(set(s_s) & set(s_f) & set(s_a) & set(c_s) & set(c_f) & set(c_a))
    if len(ks) < 5:
        return None
    m = lambda d: statistics.fmean(d[k] for k in ks)
    cs, cf, ca = m(c_s), m(c_f), m(c_a)
    p = 0.0 if cf <= cs else min(1.0, max(0.0, (ca - cs) / (cf - cs)))
    rand = {k: (1 - p) * s_s[k] + p * s_f[k] for k in ks}
    diff = bootstrap([s_a[k] - rand[k] for k in ks])
    oracle_pick = {k: (c_s[k], s_s[k]) if s_s[k] >= s_f[k] else (c_f[k], s_f[k]) for k in ks}
    curve = [dict(p=i / 10, cost=cs + (i / 10) * (cf - cs), success=statistics.fmean((1 - i / 10) * s_s[k] + (i / 10) * s_f[k] for k in ks))
             for i in range(11)]
    return dict(policy=policy, cases=len(ks), strong_share=p, random_success=statistics.fmean(rand.values()), random_cost=cs + p * (cf - cs),
                adaptive_minus_random=dict(zip(("diff", "lo", "hi"), diff)) if diff else None,
                oracle_success=statistics.fmean(v[1] for v in oracle_pick.values()), oracle_cost=statistics.fmean(v[0] for v in oracle_pick.values()),
                curve=curve)


def auc(rows: list[dict]) -> float | None:
    """P(confidence of a correct answer > confidence of an incorrect one); 0.5 = no discrimination."""
    pos = [r["conf"] for r in rows if r.get("conf") is not None and r["correct"]]
    neg = [r["conf"] for r in rows if r.get("conf") is not None and not r["correct"]]
    if not pos or not neg:
        return None
    return sum((p > q) + .5 * (p == q) for p in pos for q in neg) / (len(pos) * len(neg))


def aggregate(rows: list[dict]) -> dict:
    out = {}
    for p in sorted({r["policy"] for r in rows}):
        rs = [r for r in rows if r["policy"] == p]
        lat = [r["latency_ms"] for r in rs if r["latency_ms"] is not None]
        costs = [r["cost"] for r in rs if r["cost"] is not None]
        gr = [r["grounded"] for r in rs if r["grounded"] is not None]
        by_cat = {}
        for c in sorted({r["category"] for r in rs}):
            cr = [r for r in rs if r["category"] == c]
            by_cat[c] = {"n": len(cr), "success": sum(r["correct"] for r in cr) / len(cr)}
        out[p] = dict(
            n=len(rs), success_rate=sum(r["correct"] for r in rs) / len(rs),
            groundedness=sum(gr) / len(gr) if gr else None, route_accuracy=sum(bool(r.get("route_ok")) for r in rs) / len(rs),
            error_rate=sum(r["status"] in ("error", "failed") for r in rs) / len(rs),
            latency_mean_ms=statistics.fmean(lat) if lat else None, latency_p50_ms=statistics.median(lat) if lat else None,
            latency_p95_ms=pct(lat, 95), tokens_mean=statistics.fmean(r["tokens"] or 0 for r in rs),
            cost_mean_usd=statistics.fmean(costs) if costs else None, cost_unknown=len(rs) - len(costs),
            model_calls_mean=statistics.fmean(r["model_calls"] or 0 for r in rs),
            escalation_rate=sum(r["escalations"] > 0 for r in rs) / len(rs), by_category=by_cat,
            repeats=max(r["run"] for r in rs), conf_auc=auc(rs),
            success_ci=bootstrap(list(_case_means(rs, lambda r: r["correct"]).values())),
            cost_ci=bootstrap(list(_case_means(rs, lambda r: r.get("cost")).values())),
            latency_ci=bootstrap(list(_case_means(rs, lambda r: r.get("latency_ms")).values())))
    return out


def improvement(base, new, lower_better: bool):
    if base in (None, 0) or new is None:
        return None
    return round(((base - new) if lower_better else (new - base)) / base * 100, 1)


def report(split: str) -> str:
    rows = [r for r in read_raw() if r["split"] == split and r["status"] != "error" or (r["split"] == split and r.get("error") != "spend cap reached")]
    # keep the latest row per key so reruns replace earlier attempts
    latest = {}
    cases = {c["id"]: c for c in load_cases()}
    for r in rows:
        if r.get("answer") is not None or r["status"] != "error":  # rescore from the stored answer: rubric fixes need no re-spend
            r["correct"] = is_correct(cases[r["case_id"]], r.get("answer"))
        latest[r["key"]] = r
    agg = aggregate(list(latest.values()))
    (ROOT / "results").mkdir(parents=True, exist_ok=True)
    (ROOT / "results" / f"summary_{split}.json").write_text(json.dumps(agg, indent=2))
    with (ROOT / "results" / f"per_case_{split}.csv").open("w", newline="") as f:
        cols = ["policy", "case_id", "category", "run", "status", "term", "route", "route_ok", "correct", "grounded",
                "latency_ms", "tokens", "cost", "model_calls", "conf", "escalations"]
        w = csv.DictWriter(f, cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(sorted(latest.values(), key=lambda r: (r["policy"], r["case_id"], r["run"])))
    f2 = lambda v, d=3: "n/a" if v is None else (f"{v:.{d}f}" if isinstance(v, float) else str(v))
    pols = list(agg)
    lines = [f"### Results on the `{split}` split (dataset {cfg()['dataset_version']}, tolerance {cfg()['tolerance']})", "",
             "| Metric | " + " | ".join(pols) + " |", "|---|" + "---:|" * len(pols)]
    for label, k, d in [("n", "n", 0), ("Task success", "success_rate", 3), ("Groundedness (rag+synthesis)", "groundedness", 3),
                        ("Route accuracy", "route_accuracy", 3), ("Error rate", "error_rate", 3),
                        ("Mean latency ms", "latency_mean_ms", 0), ("P50 latency ms", "latency_p50_ms", 0),
                        ("P95 latency ms", "latency_p95_ms", 0), ("Mean tokens", "tokens_mean", 0),
                        ("Mean cost USD", "cost_mean_usd", 5), ("Unknown-cost requests", "cost_unknown", 0),
                        ("Model calls", "model_calls_mean", 2), ("Escalation rate", "escalation_rate", 3)]:
        lines.append(f"| {label} | " + " | ".join(f2(agg[p][k], d) for p in pols) + " |")
    if "adaptive" in agg:
        for base in ("fixed_full", "fixed_small", "cascade_only"):
            if base in agg:
                a, b = agg["adaptive"], agg[base]
                lines.append(f"\nAdaptive vs `{base}` (improvement %, positive = adaptive better): success "
                             f"{improvement(b['success_rate'], a['success_rate'], False)}, mean latency "
                             f"{improvement(b['latency_mean_ms'], a['latency_mean_ms'], True)}, mean cost "
                             f"{improvement(b['cost_mean_usd'], a['cost_mean_usd'], True)}")
    text = "\n".join(lines)
    (ROOT / "results" / f"summary_{split}.md").write_text(text + "\n")
    return text


def main(argv=None) -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--split", choices=["dev", "test", "dev2", "test2", "pubdev", "pub"], required=True)
    r.add_argument("--policies", required=True)
    r.add_argument("--runs", type=int, default=1)
    r.add_argument("--concurrency", type=int, default=1)
    r.add_argument("--yes", action="store_true", help="actually spend; without it only the estimate is printed")
    r.add_argument("--force", action="store_true")
    rp = sub.add_parser("report")
    rp.add_argument("--split", choices=["dev", "test", "dev2", "test2", "pubdev", "pub"], required=True)
    a = ap.parse_args(argv)
    if a.cmd == "report":
        print(report(a.split))
        return
    pols = a.policies.split(",")
    bad = [p for p in pols if p not in engine.POLICIES]
    if bad:
        sys.exit(f"unknown policies: {bad}")
    jobs = todo(load_cases(a.split), pols, a.runs, a.force)
    est, g = estimate(jobs), get_guard()
    print(f"{len(jobs)} runs pending; estimated cost ${est:.3f}; lifetime spend ${g.spent:.4f} of ${g.cap:.2f} cap")
    if not a.yes or est > (g.cap - g.spent) * 0.6:
        sys.exit("dry run (pass --yes to spend)" if not a.yes else "estimate exceeds 60% of remaining cap; refusing")
    run_id = uuid.uuid4().hex[:8]
    s = get_settings()
    RUNS.parent.mkdir(parents=True, exist_ok=True)
    with RUNS.open("a") as f:
        f.write(json.dumps(dict(run_id=run_id, started=time.time(), split=a.split, policies=pols, runs=a.runs,
                                concurrency=a.concurrency, dataset_version="+".join(sorted({c["version"] for c in load_cases(a.split)})),
                                models=[{"role": m.role, "provider": m.provider, "model_id": m.model_id} for m in registry(s)],
                                python=platform.python_version(), platform=platform.platform(),
                                estimated_cost_usd=est, spend_before=g.spent)) + "\n")
    t0 = time.monotonic()
    asyncio.run(run_jobs(jobs, a.concurrency, run_id))
    print(f"done in {time.monotonic() - t0:.0f}s; lifetime spend ${store.total_cost():.4f}")
    print(report(a.split))


if __name__ == "__main__":
    main()
