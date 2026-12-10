import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from neuroroute import config, engine, planner, providers, rag, tools
from neuroroute.estimator import rules
from neuroroute.main import app
from neuroroute.schemas import InferRequest, NodeType, Route, Status, Termination

LESSONS = Path(__file__).resolve().parents[2] / "data" / "lessons"


def req(msg, **kw):
    return InferRequest(message=msg, **kw)


# ---- chunking, BM25, fusion ----
def test_chunks_have_provenance_and_heading_context():
    cs = rag.load_chunks(LESSONS)
    assert len({c.chunk_id for c in cs}) == len(cs) > 15
    hexa = next(c for c in cs if "hexagon" in c.text.lower() and c.source_id == "lesson-3-shapes")
    assert hexa.source_name == "Lesson 3: Shapes and Their Sides" and hexa.text.startswith("Hexagon.")


def test_bm25_ranks_the_matching_chunk_first():
    cs = rag.load_chunks(LESSONS)
    b = rag.BM25([rag.tokens(c.text) for c in cs])
    top = cs[int(b.scores(rag.tokens("how many sides does a triangle have")).argmax())]
    assert top.source_id == "lesson-3-shapes" and "triangle" in top.text.lower()


async def test_retriever_hybrid_and_bm25_fallback(env, monkeypatch):
    spec = next(m for m in config.registry(config.get_settings()) if m.role == "embed")
    r = await rag.Retriever(rag.load_chunks(LESSONS), spec).search("How many sides does a hexagon have?")
    assert r.mode == "hybrid" and r.hits[0].chunk.source_id in ("lesson-3-shapes", "teacher-notes-draft")
    assert r.hits[0].dense is not None and r.embed_tokens_est > 0

    async def down(*a):
        raise providers.ProviderError("auth")
    monkeypatch.setitem(providers.EMBEDDERS, "gemini", down)
    r2 = await rag.Retriever(rag.load_chunks(LESSONS), spec).search("hexagon sides")
    assert r2.mode == "bm25_only" and r2.hits and "unavailable" in r2.warn


async def test_embeddings_are_cached_on_disk(env):
    spec = next(m for m in config.registry(config.get_settings()) if m.role == "embed")
    await rag.Retriever(rag.load_chunks(LESSONS), spec).search("hexagon")
    again = await rag.Retriever(rag.load_chunks(LESSONS), spec).search("hexagon")
    assert again.embed_tokens_est == 0  # corpus and query served from cache


# ---- calculator ----
@pytest.mark.parametrize("q,res", [("Calculate 12 * 7", 84), ("what is (3 + 4) x 5?", 35), ("10 / 4", 2.5), ("-3 + 10", 7)])
def test_calculator(q, res):
    assert tools.calculator(q)["result"] == res


@pytest.mark.parametrize("q", ["no numbers here", "9 ** 9 ** 9", "1 / 0", "__import__('os')"])
def test_calculator_rejects_unsafe_or_invalid(q):
    with pytest.raises(tools.ToolError):
        tools.calculator(q)


# ---- quiz ----
GOOD = {"questions": [{"question": f"Q{i}?", "choices": ["a", "b", "c", "d"], "answer_index": i % 4} for i in range(5)]}


def test_quiz_roundtrip_hides_answers_and_scores_deterministically(env):
    out = tools.quiz_create(json.dumps(GOOD), "Create a five-question quiz from Lesson 3")
    assert "answer_index" not in out["text"] and out["quiz_id"] in out["text"]
    s = tools.quiz_score({"quiz_id": out["quiz_id"], "answers": ["A", "b", "C", "D", "B"]})
    assert (s["score"], s["total"]) == (4, 5) and "incorrect (answer: A)" in s["text"]


def test_quiz_validation_errors(env):
    for bad in ("not json", json.dumps({"questions": []}),
                json.dumps({"questions": [{"question": "q", "choices": ["a", "b"], "answer_index": 5}]}),
                json.dumps({"questions": GOOD["questions"][:2]})):  # wrong count for "five-question"
        with pytest.raises(tools.ToolError):
            tools.quiz_create(bad, "Create a five-question quiz")
    with pytest.raises(tools.ToolError):
        tools.quiz_score({"quiz_id": "nope", "answers": []})


# ---- planning ----
def test_tool_and_retrieval_estimates_and_plans():
    c = rules(req("Calculate 12 * 7"))[0]
    assert c.tool == "calculator" and c.needs_tool
    p = planner.plan(c, planner.make_budget(c, req("x")))
    assert p.route is Route.TOOL_ASSISTED and [n.type for n in p.nodes] == [NodeType.TOOL, NodeType.EVALUATE]
    assert rules(req("score", tool_input={"quiz_id": "q"}))[0].tool == "quiz_score"
    q = rules(req("Create a five-question quiz from Lesson 3"))[0]
    assert q.tool == "quiz_create" and q.needs_retrieval
    types = [n.type for n in planner.plan(q, planner.make_budget(q, req("x"))).nodes]
    assert types[0] is NodeType.RETRIEVE and NodeType.TOOL in types
    d = rules(req("Explain the concept from Lesson 3 using the uploaded lesson notes."))[0]
    assert planner.plan(d, planner.make_budget(d, req("x"))).route is Route.RAG_ANSWER


# ---- engine end to end ----
async def test_rag_route_cites_sources_and_records_embedding(env):
    env.reply = "A hexagon has 6 sides and 6 corners [S1]."
    r = await engine.infer(req("How many sides does a hexagon have according to the lesson notes?"))
    assert r.route is Route.RAG_ANSWER and r.status is Status.COMPLETED, r
    assert r.sources and any(s.used_in_answer for s in r.sources)
    t = TestClient(app).get(r.trace_url).json()
    ids = [n["node_id"] for n in t["nodes"]]
    assert ids == ["retrieve", "generate", "evaluate"]
    assert t["nodes"][0]["provider"] == "gemini" and t["nodes"][0]["tokens_source"] == "estimated(chars/4)"
    assert "Context:" in env.calls[-1][3] and "[S1]" in env.calls[-1][3]


async def test_rag_answer_without_citation_or_support_is_not_accepted(env):
    env.reply = "Hexagons are the best shape ever invented by wizards."
    r = await engine.infer(req("How many sides does a hexagon have according to the lesson notes?"))
    assert r.status is Status.STOPPED and r.termination_reason is Termination.MAX_ESCALATIONS
    assert r.confidence.score < 0.7 and r.confidence.calibrated is False


async def test_calculator_route_makes_no_model_call(env):
    r = await engine.infer(req("Calculate 12 * 7"))
    assert r.route is Route.TOOL_ASSISTED and r.answer == "12 * 7 = 84" and env.calls == []
    assert r.execution.model_calls == 0 and r.execution.estimated_cost_usd == 0.0 and r.execution.total_tokens == 0


async def test_quiz_create_then_score_two_request_flow(env):
    env.reply = json.dumps(GOOD)
    r1 = await engine.infer(req("Create a five-question quiz from Lesson 3"))
    assert r1.route is Route.TOOL_ASSISTED and r1.status is Status.COMPLETED and "answer_index" not in r1.answer
    assert env.calls[-1][1] is True  # JSON mode used for generation
    qid = next(w for w in r1.answer.split() if w.startswith("quiz_"))
    env.calls.clear()
    r2 = await engine.infer(req("Score my quiz", tool_input={"quiz_id": qid, "answers": ["A", "B", "C", "D", "A"]}))
    assert r2.answer.startswith("Score: 5/5") and env.calls == []


async def test_bad_quiz_json_is_a_safe_stop_not_a_crash(env):
    env.reply = "sorry, no json"
    r = await engine.infer(req("Create a five-question quiz from Lesson 3"))
    assert r.status is Status.STOPPED and r.termination_reason is Termination.SAFE_STOP
    assert "schema validation" in r.answer


async def test_infer_503_when_embed_unconfigured(env, monkeypatch):
    monkeypatch.delenv("NEUROROUTE_EMBED_MODEL")
    config.get_settings.cache_clear()
    with pytest.raises(engine.NotConfigured):
        await engine.infer(req("hi"))


async def test_lesson_number_filters_retrieval(env):
    spec = next(m for m in config.registry(config.get_settings()) if m.role == "embed")
    r = await rag.Retriever(rag.load_chunks(LESSONS), spec).search("Create a five-question quiz from Lesson 3")
    assert r.hits and {h.chunk.source_id for h in r.hits} == {"lesson-3-shapes"}


async def test_echoed_question_words_do_not_fail_a_grounded_answer(env):
    env.reply = "A hexagon has 6 sides, according to the lesson notes. [S1]"
    r = await engine.infer(req("How many sides does a hexagon have according to the lesson notes?"))
    assert r.status is Status.COMPLETED

