import json
import sqlite3
import statistics
import time

from .config import get_settings
from .schemas import MetricsSummary, Route, Trace, TraceSummary

# P95 needs >=20 samples to mean anything. ponytail: sync sqlite inside async handlers; fine at demo scale, move to a thread/pool if it ever blocks
_DDL = """CREATE TABLE IF NOT EXISTS traces (request_id TEXT PRIMARY KEY, created_at REAL, route TEXT,
status TEXT, mode TEXT, latency_ms REAL, tokens INTEGER, cost REAL, escalations INTEGER, body TEXT,
tag TEXT DEFAULT 'live')"""
_CACHE_DDL = """CREATE TABLE IF NOT EXISTS answer_cache (key TEXT PRIMARY KEY, corpus TEXT, emb TEXT, trace_id TEXT,
response TEXT, created_at REAL, hits INTEGER DEFAULT 0)"""


def _db() -> sqlite3.Connection:
    c = sqlite3.connect(get_settings().db_path)
    c.execute(_DDL)
    c.execute(_CACHE_DDL)
    if "tag" not in {r[1] for r in c.execute("PRAGMA table_info(traces)")}:  # tables created before tags existed
        c.execute("ALTER TABLE traces ADD COLUMN tag TEXT DEFAULT 'live'")
    return c


def save(t: Trace, tag: str = "live") -> None:
    e = t.response.execution
    with _db() as c:
        c.execute("INSERT OR REPLACE INTO traces (request_id, created_at, route, status, mode, latency_ms, tokens, cost, "
                  "escalations, body, tag) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                  (t.request_id, t.created_at, t.response.route, t.response.status, e.mode, e.total_latency_ms,
                   e.total_tokens, e.estimated_cost_usd, len(t.escalations), t.model_dump_json(), tag))


def get(request_id: str) -> Trace | None:
    row = _db().execute("SELECT body FROM traces WHERE request_id=?", (request_id,)).fetchone()
    return Trace.model_validate_json(row[0]) if row else None


def total_cost() -> float:
    """Lifetime estimated spend across every tag (live, benchmark runs). Unknown costs count as 0."""
    return _db().execute("SELECT COALESCE(SUM(cost), 0) FROM traces").fetchone()[0]


def traces(tag: str = "live") -> list[Trace]:
    return [Trace.model_validate_json(r[0]) for r in
            _db().execute("SELECT body FROM traces WHERE tag=? ORDER BY created_at", (tag,))]


def summary(tag: str = "live") -> MetricsSummary:
    rows = _db().execute("SELECT route, status, latency_ms, tokens, cost, escalations FROM traces WHERE tag=?",
                         (tag,)).fetchall()
    lat = sorted(r[2] for r in rows)
    tok = [r[3] for r in rows if r[3] is not None]
    cost = [r[4] for r in rows if r[4] is not None]
    count = lambda i: {k: sum(1 for r in rows if r[i] == k) for k in {r[i] for r in rows}}
    return MetricsSummary(
        total_requests=len(rows), by_status=count(1), by_route=count(0),
        latency_ms_mean=statistics.fmean(lat) if lat else None,
        latency_ms_p50=statistics.median(lat) if lat else None,
        latency_ms_p95=statistics.quantiles(lat, n=20)[18] if len(lat) >= 20 else None,
        total_tokens=sum(tok) if tok else None, estimated_cost_usd=sum(cost) if cost else None,
        escalation_rate=sum(1 for r in rows if r[5]) / len(rows) if rows else None)


def save_quiz(quiz_id: str, body: dict) -> None:
    with _db() as c:
        c.execute("CREATE TABLE IF NOT EXISTS quizzes (quiz_id TEXT PRIMARY KEY, body TEXT)")
        c.execute("INSERT OR REPLACE INTO quizzes VALUES (?,?)", (quiz_id, json.dumps(body)))


def get_quiz(quiz_id: str) -> dict | None:
    c = _db()
    c.execute("CREATE TABLE IF NOT EXISTS quizzes (quiz_id TEXT PRIMARY KEY, body TEXT)")
    row = c.execute("SELECT body FROM quizzes WHERE quiz_id=?", (quiz_id,)).fetchone()
    return json.loads(row[0]) if row else None


def list_traces(limit: int = 50, tag: str = "live") -> list[TraceSummary]:
    rows = _db().execute("SELECT body FROM traces WHERE tag=? ORDER BY created_at DESC LIMIT ?", (tag, limit))
    out = []
    for (body,) in rows:
        t = Trace.model_validate_json(body)
        r = t.response
        out.append(TraceSummary(request_id=t.request_id, created_at=t.created_at, message_preview=t.message_preview,
                                route=r.route, status=r.status, termination_reason=r.termination_reason,
                                confidence=r.confidence.score if r.confidence else None,
                                latency_ms=r.execution.total_latency_ms, cost_usd=r.execution.estimated_cost_usd,
                                tokens=r.execution.total_tokens, model_calls=r.execution.model_calls,
                                escalations=sum(e.startswith("round") for e in t.escalations)))
    return out


def analytics(tag: str = "live") -> dict:
    """Everything the Routing Analytics view shows, derived from recorded traces only."""
    ts = traces(tag)
    mean = lambda xs: statistics.fmean(xs) if xs else None
    p50 = lambda xs: statistics.median(xs) if xs else None
    by_route, by_model, by_node, term, bins = {}, {}, {}, {}, [0] * 5
    for t in ts:
        r = t.response
        g = by_route.setdefault(r.route.value, dict(count=0, completed=0, lat=[], cost=[], conf=[], esc=0))
        g["count"] += 1
        g["completed"] += r.status.value == "completed"
        g["lat"].append(r.execution.total_latency_ms)
        if r.execution.estimated_cost_usd is not None:
            g["cost"].append(r.execution.estimated_cost_usd)
        if r.confidence:
            g["conf"].append(r.confidence.score)
            bins[min(4, int(r.confidence.score * 5))] += 1
        g["esc"] += any(e.startswith("round") for e in t.escalations)
        term[r.termination_reason.value] = term.get(r.termination_reason.value, 0) + 1
        for n in t.nodes:
            d = by_node.setdefault(n.node_type.value, dict(count=0, failed=0, dur=[]))
            d["count"] += 1
            d["failed"] += n.status.value == "failed"
            if n.duration_ms is not None:
                d["dur"].append(n.duration_ms)
            if n.model_id:
                m = by_model.setdefault(f"{n.provider}:{n.model_id}", dict(calls=0, tokens=0, cost=0.0, unknown_cost=0, dur=[]))
                m["calls"] += 1
                m["tokens"] += (n.input_tokens or 0) + (n.output_tokens or 0) if n.tokens_source == "provider" else 0
                if n.estimated_cost_usd is None:
                    m["unknown_cost"] += 1
                else:
                    m["cost"] += n.estimated_cost_usd
                if n.duration_ms is not None:
                    m["dur"].append(n.duration_ms)
    return dict(
        total=len(ts),
        by_route=[dict(route=k, count=v["count"], success_rate=v["completed"] / v["count"], latency_mean_ms=mean(v["lat"]),
                       latency_p50_ms=p50(v["lat"]), cost_mean_usd=mean(v["cost"]), confidence_mean=mean(v["conf"]),
                       escalation_rate=v["esc"] / v["count"]) for k, v in sorted(by_route.items())],
        terminations=term,
        confidence_bins=[dict(lo=i / 5, hi=(i + 1) / 5, count=c) for i, c in enumerate(bins)],
        by_node_type=[dict(node_type=k, count=v["count"], failed=v["failed"], duration_mean_ms=mean(v["dur"]))
                      for k, v in sorted(by_node.items())],
        by_model=[dict(model=k, calls=v["calls"], tokens=v["tokens"], cost_usd=v["cost"], unknown_cost_calls=v["unknown_cost"],
                       duration_mean_ms=mean(v["dur"])) for k, v in sorted(by_model.items())],
        series=[dict(request_id=t.request_id, route=t.response.route.value, latency_ms=t.response.execution.total_latency_ms,
                     cost_usd=t.response.execution.estimated_cost_usd,
                     confidence=t.response.confidence.score if t.response.confidence else None) for t in ts[-80:]],
        retrieval_requests=sum(any(n.node_type.value == "retrieve" for n in t.nodes) for t in ts),
        tool_requests=sum(any(n.node_type.value == "tool" for n in t.nodes) for t in ts),
        cache_hits=sum(t.response.route is Route.SEMANTIC_CACHE for t in ts))


def cache_rows(corpus: str) -> list[tuple]:
    return _db().execute("SELECT key, emb, trace_id, response FROM answer_cache WHERE corpus=?", (corpus,)).fetchall()


def cache_put(key: str, corpus: str, emb: list[float] | None, trace_id: str, response_json: str) -> None:
    with _db() as c:
        c.execute("INSERT OR REPLACE INTO answer_cache (key, corpus, emb, trace_id, response, created_at) VALUES (?,?,?,?,?,?)",
                  (key, corpus, json.dumps(emb) if emb else None, trace_id, response_json, time.time()))


def cache_hit(key: str) -> None:
    with _db() as c:
        c.execute("UPDATE answer_cache SET hits = hits + 1 WHERE key=?", (key,))


def cache_stats() -> dict:
    r = _db().execute("SELECT COUNT(*), COALESCE(SUM(hits), 0) FROM answer_cache").fetchone()
    return {"entries": r[0], "hits": r[1]}


def cache_clear() -> None:
    with _db() as c:
        c.execute("DELETE FROM answer_cache")
