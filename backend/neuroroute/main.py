import json
import logging
import time
import uuid

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from . import bench, cache, engine, policy, security, store, tuner
from .config import exec_mode, get_guard, get_settings, registry
from .schemas import InferRequest, InferResponse, MetricsSummary, Policy, Trace, TraceSummary


class JsonFormatter(logging.Formatter):
    """One JSON line per record; known secret values are masked."""

    def format(self, r: logging.LogRecord) -> str:
        line = json.dumps({"ts": round(time.time(), 3), "level": r.levelname, "msg": r.getMessage(),
                           **getattr(r, "extra_fields", {})})
        for s in get_settings().secrets():
            line = line.replace(s, "***")
        return line


def setup_logging() -> logging.Logger:
    log = logging.getLogger("neuroroute")
    if not log.handlers:
        h = logging.StreamHandler()
        h.setFormatter(JsonFormatter())
        log.addHandler(h)
        log.setLevel(logging.INFO)
    return log


log = setup_logging()
app = FastAPI(title="NeuroRoute")


@app.middleware("http")
async def access_log(request: Request, call_next):
    rid = f"req_{uuid.uuid4().hex[:12]}"
    t0 = time.monotonic()
    resp = await call_next(request)
    log.info("http", extra={"extra_fields": {"request_id": rid, "path": request.url.path,
             "status": resp.status_code, "ms": round((time.monotonic() - t0) * 1000, 1)}})
    return resp


app.middleware("http")(security.guard)


@app.get("/health")
def health():
    s = get_settings()
    return {
        "status": "ok",
        "mode": exec_mode(s),
        "read_only": s.read_only,
        "models": [m.model_dump() for m in registry(s)],
        "spend": {"cap_usd": get_guard().cap, "spent_usd": get_guard().spent},
        "note": "configured = credentials/URL present; reachability is not checked",
    }


@app.post("/api/v1/infer", response_model=InferResponse)
async def infer(req: InferRequest):
    try:
        return await engine.infer(req)
    except engine.NotConfigured as e:
        raise HTTPException(503, str(e)) from None


@app.post("/api/v1/infer/stream")
async def infer_stream(req: InferRequest):
    """Server-sent events: estimate, plan, node start/finish, confidence, escalation, then the final result."""
    import asyncio
    q: asyncio.Queue = asyncio.Queue()
    task = asyncio.create_task(engine.infer(req, emit=q.put_nowait))
    task.add_done_callback(lambda _: q.put_nowait(None))

    async def gen():
        try:
            while (ev := await q.get()) is not None:
                yield f"data: {json.dumps(ev)}\n\n"
            try:
                yield f"data: {json.dumps({'type': 'result', 'response': task.result().model_dump(mode='json')})}\n\n"
            except engine.NotConfigured as e:
                yield f"data: {json.dumps({'type': 'error', 'status': 503, 'message': str(e)})}\n\n"
            except Exception as e:  # surfaced to the client, never swallowed
                yield f"data: {json.dumps({'type': 'error', 'status': 500, 'message': type(e).__name__})}\n\n"
        finally:
            task.cancel()  # client disconnected: stop spending
    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/api/v1/infer/compare")
async def infer_compare(req: InferRequest):
    """Same request through the default policy and the fixed strong+RAG+verifier baseline, for side-by-side inspection."""
    import asyncio
    try:
        a, b = await asyncio.gather(engine.infer(req, tag="compare"), engine.infer(req, "fixed_full", "compare"))
    except engine.NotConfigured as e:
        raise HTTPException(503, str(e)) from None
    return {"adaptive": a, "fixed_full": b}


@app.get("/api/v1/traces/{request_id}", response_model=Trace)
def trace(request_id: str):
    t = store.get(request_id)
    if t is None:
        raise HTTPException(404, "trace not found")
    return t


@app.get("/api/v1/metrics/summary", response_model=MetricsSummary)
def metrics():
    return store.summary()


class EvalRequest(BaseModel):
    split: Literal["dev", "test", "dev2", "test2", "pubdev", "pub"]
    policies: list[str]
    runs: int = Field(1, ge=1, le=5)
    confirm: bool = False  # false: return the cost estimate only


EVAL_RUNS: dict[str, dict] = {}  # run_id -> progress; in-memory, lost on restart (raw rows are on disk)


@app.post("/api/v1/evaluations/run")
async def run_evaluation(req: EvalRequest):
    bad = [p for p in req.policies if p not in engine.POLICIES]
    if bad:
        raise HTTPException(422, f"unknown policies {bad}")
    jobs = bench.todo(bench.load_cases(req.split), req.policies, req.runs)
    est, g = bench.estimate(jobs), get_guard()
    info = {"pending_runs": len(jobs), "estimated_cost_usd": round(est, 4), "spent_usd": round(g.spent, 4), "cap_usd": g.cap}
    if not req.confirm:
        return info | {"started": False}
    if any(r["status"] == "running" for r in EVAL_RUNS.values()):
        raise HTTPException(409, "a benchmark run is already in progress")
    if est > (g.cap - g.spent) * 0.6:
        raise HTTPException(409, f"estimate exceeds 60% of remaining spend cap: {info}")
    import asyncio
    import uuid
    rid = uuid.uuid4().hex[:8]
    EVAL_RUNS[rid] = {"run_id": rid, "status": "running", "done": 0, "total": len(jobs), "split": req.split, "error": None}

    async def _go():
        try:
            await bench.run_jobs(jobs, 4, rid, EVAL_RUNS[rid])
            EVAL_RUNS[rid]["status"] = "finished"
        except Exception as e:  # surfaced to the UI, never swallowed
            EVAL_RUNS[rid].update(status="failed", error=f"{type(e).__name__}: {e}")

    EVAL_TASKS.add(t := asyncio.create_task(_go()))
    t.add_done_callback(EVAL_TASKS.discard)  # keep a reference so the task is not garbage-collected mid-run
    return info | {"started": True, "run_id": rid}


EVAL_TASKS: set = set()


@app.get("/api/v1/evaluations/runs/{run_id}")
def evaluation_run(run_id: str):
    if run_id not in EVAL_RUNS:
        raise HTTPException(404, "unknown run id (runs are tracked in memory; check the report for finished rows)")
    return EVAL_RUNS[run_id]


@app.get("/api/v1/evaluations/summary")
def evaluation_summary(split: Literal["dev", "test", "dev2", "test2", "pubdev", "pub"]):
    return bench.aggregate([r for r in bench.read_raw() if r["split"] == split and r["status"] != "error"])


class TuneRequest(BaseModel):
    source: Literal["benchmark_dev", "live_traces"] = "benchmark_dev"  # the test split can never be tuned on


@app.post("/api/v1/policy/tune", response_model=Policy)
def tune_policy(req: TuneRequest = TuneRequest()):
    try:
        return tuner.tune(("dev", "dev2")) if req.source == "benchmark_dev" else tuner.update_priors(store.traces("live"))
    except ValueError as e:
        raise HTTPException(409, str(e)) from e


@app.get("/api/v1/policy", response_model=Policy)
def get_policy():
    return policy.current()


@app.get("/api/v1/traces", response_model=list[TraceSummary])
def list_traces(limit: int = 50):
    return store.list_traces(min(max(limit, 1), 200))


@app.get("/api/v1/analytics")
def analytics():
    return store.analytics()


FIXTURES = Path(__file__).resolve().parents[2] / "data" / "fixtures"


@app.get("/api/v1/demo/fixtures/{name}")
def fixture(name: str):
    f = FIXTURES / name
    if f.parent != FIXTURES or not f.is_file():  # only files directly inside the fixtures folder
        raise HTTPException(404, "no such fixture")
    return FileResponse(f)


@app.get("/api/v1/evaluations/report")
def evaluation_report():
    rows = {}
    for r in bench.read_raw():
        if r["status"] != "error":
            rows[r["key"]] = r
    cases = {c["id"]: c for c in bench.load_cases()}
    for r in rows.values():
        r["correct"] = bench.is_correct(cases[r["case_id"]], r.get("answer"))
    SPLITS = ("dev", "test", "dev2", "test2", "pubdev", "pub")
    by_split = {sp: [r for r in rows.values() if r["split"] == sp] for sp in SPLITS}
    splits = {sp: bench.aggregate(by_split[sp]) for sp in SPLITS}
    pairs = {sp: {b: bench.paired(by_split[sp], "adaptive", b) for b in ("fixed_full", "fixed_small", "cascade_only")
                  if splits[sp].keys() >= {"adaptive", b}} for sp in SPLITS}
    t = splits["test"]
    claim = []
    if {"adaptive", "fixed_full", "fixed_small", "cascade_only"} <= t.keys():
        a, tol = t["adaptive"], bench.cfg()["tolerance"]
        claim = [
            dict(text=f"Adaptive success within {tol} of fixed_full", ok=a["success_rate"] >= t["fixed_full"]["success_rate"] - tol,
                 detail=f"{a['success_rate']:.3f} vs {t['fixed_full']['success_rate']:.3f}"),
            dict(text="Adaptive mean cost below fixed_full", ok=a["cost_mean_usd"] < t["fixed_full"]["cost_mean_usd"],
                 detail=f"${a['cost_mean_usd']:.5f} vs ${t['fixed_full']['cost_mean_usd']:.5f}"),
            dict(text="Adaptive mean latency below fixed_full", ok=a["latency_mean_ms"] < t["fixed_full"]["latency_mean_ms"],
                 detail=f"{a['latency_mean_ms']:.0f} ms vs {t['fixed_full']['latency_mean_ms']:.0f} ms"),
            dict(text="Adaptive success above fixed_small", ok=a["success_rate"] > t["fixed_small"]["success_rate"],
                 detail=f"{a['success_rate']:.3f} vs {t['fixed_small']['success_rate']:.3f}"),
            dict(text="Adaptive mean latency no worse than cascade_only", ok=a["latency_mean_ms"] <= t["cascade_only"]["latency_mean_ms"],
                 detail=f"{a['latency_mean_ms']:.0f} ms vs {t['cascade_only']['latency_mean_ms']:.0f} ms")]
    failures = [dict(policy=r["policy"], split=r["split"], case_id=r["case_id"], category=r["category"],
                     message=cases[r["case_id"]]["message"], answer=(r.get("answer") or "")[:300], term=r.get("term"))
                for r in rows.values() if not r["correct"]]
    runs = [json.loads(line) for line in bench.RUNS.read_text().splitlines()] if bench.RUNS.exists() else []
    cats: dict = {}
    for c in cases.values():
        cats.setdefault(c["category"], {sp: 0 for sp in SPLITS})[c["split"]] += 1
    pairs_x = {sp: {b: bench.paired(by_split[sp], "adaptive_x", b) for b in ("fixed_full", "fixed_small", "cascade_only", "adaptive")
                    if splits[sp].keys() >= {"adaptive_x", b}} for sp in SPLITS}
    ctrl = {sp: {p: c for p in ("adaptive", "adaptive_x") if (c := bench.controls(by_split[sp], p))} for sp in SPLITS}
    claim_v2 = []
    t2, p2 = splits["test2"], pairs["test2"]
    if {"adaptive", "fixed_full", "fixed_small", "cascade_only"} <= t2.keys() and all(p2.get(b) for b in ("fixed_full", "cascade_only")):
        a, margin = t2["adaptive"], bench.cfg()["v2"]["noninferiority_margin"]
        ff = p2["fixed_full"]
        claim_v2 = [
            dict(text=f"Adaptive minus fixed_full task-success: 95% interval lower bound at least -{margin}", ok=ff["success"]["lo"] >= -margin,
                 detail=f"diff {ff['success']['diff']:+.3f} [{ff['success']['lo']:+.3f}, {ff['success']['hi']:+.3f}]"),
            dict(text="Adaptive mean cost below fixed_full", ok=a["cost_mean_usd"] < t2["fixed_full"]["cost_mean_usd"],
                 detail=f"${a['cost_mean_usd']:.5f} vs ${t2['fixed_full']['cost_mean_usd']:.5f}"),
            dict(text="Adaptive mean latency below fixed_full", ok=a["latency_mean_ms"] < t2["fixed_full"]["latency_mean_ms"],
                 detail=f"{a['latency_mean_ms']:.0f} ms vs {t2['fixed_full']['latency_mean_ms']:.0f} ms"),
            dict(text="Adaptive task-success at least fixed_small (point estimate)", ok=a["success_rate"] >= t2["fixed_small"]["success_rate"],
                 detail=f"{a['success_rate']:.3f} vs {t2['fixed_small']['success_rate']:.3f}"),
            dict(text="Adaptive mean latency at most cascade_only (point estimate)", ok=a["latency_mean_ms"] <= t2["cascade_only"]["latency_mean_ms"],
                 detail=f"{a['latency_mean_ms']:.0f} ms vs {t2['cascade_only']['latency_mean_ms']:.0f} ms")]
    claim_v3 = []
    pb, pp = splits["pub"], pairs["pub"]
    if {"adaptive", "adaptive_x", "fixed_full", "fixed_small"} <= pb.keys() and pp.get("fixed_full"):
        a, ff, margin = pb["adaptive"], pp["fixed_full"], bench.cfg()["v3"]["noninferiority_margin"]
        ax_auc, a_auc = pb["adaptive_x"]["conf_auc"], a["conf_auc"]
        claim_v3 = [
            dict(text=f"Adaptive minus fixed_full task-success: 95% interval lower bound at least -{margin}", ok=ff["success"]["lo"] >= -margin,
                 detail=f"diff {ff['success']['diff']:+.3f} [{ff['success']['lo']:+.3f}, {ff['success']['hi']:+.3f}]"),
            dict(text="Adaptive mean cost below fixed_full", ok=a["cost_mean_usd"] < pb["fixed_full"]["cost_mean_usd"],
                 detail=f"${a['cost_mean_usd']:.5f} vs ${pb['fixed_full']['cost_mean_usd']:.5f}"),
            dict(text="Adaptive mean latency below fixed_full", ok=a["latency_mean_ms"] < pb["fixed_full"]["latency_mean_ms"],
                 detail=f"{a['latency_mean_ms']:.0f} ms vs {pb['fixed_full']['latency_mean_ms']:.0f} ms"),
            dict(text="Adaptive task-success at least fixed_small (point estimate)", ok=a["success_rate"] >= pb["fixed_small"]["success_rate"],
                 detail=f"{a['success_rate']:.3f} vs {pb['fixed_small']['success_rate']:.3f}"),
            dict(text="adaptive_x confidence AUC at least adaptive's (point estimate)", ok=ax_auc is not None and a_auc is not None and ax_auc >= a_auc,
                 detail=f"{ax_auc if ax_auc is None else round(ax_auc, 3)} vs {a_auc if a_auc is None else round(a_auc, 3)}")]
    return dict(config=bench.cfg(), categories=cats, splits=splits, paired=pairs, paired_x=pairs_x, controls=ctrl, claim=claim, claim_v2=claim_v2, claim_v3=claim_v3, failures=failures, runs=runs,
                spend_usd=store.total_cost())


class CacheToggle(BaseModel):
    enabled: bool


@app.get("/api/v1/cache")
def cache_status():
    on = get_settings().semantic_cache if cache.OVERRIDE is None else cache.OVERRIDE
    return {"enabled": on, "threshold": get_settings().cache_threshold, **store.cache_stats(),
            "note": "Always disabled for benchmark runs."}


@app.post("/api/v1/cache")
def cache_toggle(req: CacheToggle):
    cache.OVERRIDE = req.enabled
    return cache_status()


@app.delete("/api/v1/cache")
def cache_clear():
    store.cache_clear()
    return cache_status()


# Serve the built frontend (npm run build in ./frontend) from the same process. Mounted last so API routes win.
_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if _DIST.is_dir():
    from fastapi.staticfiles import StaticFiles
    app.mount("/", StaticFiles(directory=_DIST, html=True), name="ui")
