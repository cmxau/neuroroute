"""Builds evals/public.jsonl: a small, seeded sample of two public datasets (a check outside the lesson domain).
GSM8K (MIT, OpenAI) and SQuAD v1.1 (CC BY-SA 4.0, Rajpurkar et al.). Input files are downloaded separately:
  python -I evals/build_public.py <dir containing gsm_{train,test}.jsonl and squad_{train,dev}.json>
pubdev (10 + 10) comes from the train files and is only for pipeline sanity checks; pub (50 + 50) comes from the
official test / dev files and is run once under a pre-registered claim."""
import json
import random
import sys
from pathlib import Path

d = Path(sys.argv[1])
ALL = ["DIRECT_FAST", "RAG_ANSWER", "COMPLEX_SYNTHESIS", "TOOL_ASSISTED", "ESCALATED_VERIFY", "UNSUPPORTED_OR_CLARIFY", "MULTIMODAL"]
rng = random.Random(0)


def gsm(path, n, split):
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    rows = [r for r in rows if len(r["question"].split()) <= 120]
    out = []
    for i, r in enumerate(rng.sample(rows, n), 1):
        gold = float(r["answer"].split("####")[-1].strip().replace(",", ""))
        out.append(dict(id=f"gsm8k-{split}-{i:02d}", split=split, category="gsm8k", message=r["question"], context_id=None, doc=None,
                        numeric=gold, final=True, check=None, expected_routes=ALL, version="v3"))
    return out


def squad(path, n, split):
    items = []
    for art in json.loads(path.read_text())["data"]:
        for p in art["paragraphs"]:
            if len(p["context"]) <= 1500:
                qa = rng.choice(p["qas"])
                items.append((art["title"], p["context"], qa))
    out = []
    for i, (title, ctx, qa) in enumerate(rng.sample(items, n), 1):
        golds = sorted({a["text"].lower().replace(",", "").strip() for a in qa["answers"]})
        out.append(dict(id=f"squad-{split}-{i:02d}", split=split, category="squad", message=qa["question"], context_id=None,
                        doc=dict(name=f"{title}.txt", text=ctx), numeric=None, final=False, soft=True, check=[golds], expected_routes=ALL, version="v3"))
    return out


cases = (gsm(d / "gsm_train.jsonl", 10, "pubdev") + squad(d / "squad_train.json", 10, "pubdev")
         + gsm(d / "gsm_test.jsonl", 50, "pub") + squad(d / "squad_dev.json", 50, "pub"))
assert len({c["message"] for c in cases}) == len(cases)
Path(__file__).with_name("public.jsonl").write_text("\n".join(json.dumps(c) for c in cases) + "\n")
print(len(cases), {s: sum(c["split"] == s for c in cases) for s in ("pubdev", "pub")})
