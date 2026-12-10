"""Build data/demo/traces.sqlite3: real recorded traces of the default policy from the held-out benchmark runs,
shown as the live trace list of a read-only deployment. Run from backend/: PYTHONPATH=. .venv/bin/python ../scripts/make_demo_db.py"""
import json
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "demo" / "traces.sqlite3"
rows = [json.loads(line) for line in open(ROOT / "evals/results/raw.jsonl")]
picked, seen = [], {}
for r in rows:  # at most 2 per (split, route, category), so every route and the escalation cases are represented
    if r["policy"] != "adaptive_x" or r["status"] == "error" or not r.get("request_id") or r["split"] not in ("test", "test2", "pub"):
        continue
    k = (r["split"], r["route"], r["category"])
    if seen.get(k, 0) < 2:
        seen[k] = seen.get(k, 0) + 1
        picked.append(r["request_id"])
OUT.unlink(missing_ok=True)
dst = sqlite3.connect(OUT)
dst.execute("ATTACH ? AS src", (str(ROOT / "backend/neuroroute.sqlite3"),))
dst.execute("CREATE TABLE traces AS SELECT * FROM src.traces WHERE 0")
q = ",".join("?" * len(picked))
dst.execute(f"INSERT INTO traces SELECT request_id, created_at, route, status, mode, latency_ms, tokens, cost, escalations, body, 'live' FROM src.traces WHERE request_id IN ({q})", picked)
dst.commit()
print(dst.execute("SELECT COUNT(*) FROM traces").fetchone()[0], "traces ->", OUT)
