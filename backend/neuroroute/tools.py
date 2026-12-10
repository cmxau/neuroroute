"""Allow-listed deterministic tools. Nothing here executes model output as code."""
import ast
import json
import operator as op
import re
import uuid

from pydantic import BaseModel, ValidationError, field_validator, model_validator

from . import store
from datetime import UTC

ALLOWED = {"calculator", "datetime", "quiz_create", "quiz_score"}


class ToolError(Exception):
    pass


# ---- calculator ----
_OPS = {ast.Add: op.add, ast.Sub: op.sub, ast.Mult: op.mul, ast.Div: op.truediv, ast.Mod: op.mod,
        ast.FloorDiv: op.floordiv}
_EXPR = re.compile(r"[\d(\-][\d\s+\-*/().%x×÷]*")


def _eval(n: ast.AST) -> float:
    if isinstance(n, ast.Constant) and type(n.value) in (int, float):
        return n.value
    if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.USub, ast.UAdd)):
        return -_eval(n.operand) if isinstance(n.op, ast.USub) else _eval(n.operand)
    if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
        return _OPS[type(n.op)](_eval(n.left), _eval(n.right))
    raise ToolError("unsupported expression")


def calculator(text: str) -> dict:
    cands = [m.group().strip() for m in _EXPR.finditer(text) if re.search(r"\d", m.group()) and re.search(r"[+\-*/%x×÷]", m.group())]
    if not cands:
        raise ToolError("no arithmetic expression found")
    expr = max(cands, key=len)
    py = re.sub(r"(?<=[\d)\s])[x×](?=[\d(\s])", "*", expr).replace("÷", "/")
    if len(py) > 100 or "**" in py:
        raise ToolError("expression too long or unsupported")
    try:
        val = _eval(ast.parse(py, mode="eval").body)
    except (SyntaxError, ZeroDivisionError, OverflowError) as e:
        raise ToolError(f"cannot evaluate: {type(e).__name__}") from None
    if abs(val) > 1e15:
        raise ToolError("result out of range")
    val = int(val) if float(val).is_integer() else round(val, 6)
    return {"text": f"{expr} = {val}", "tool": "calculator", "result": val}


# ---- datetime ----
def datetime_now(text: str, now=None) -> dict:
    """Server clock in UTC. Deterministic and offline; a model must not guess the date."""
    from datetime import datetime
    n = now or datetime.now(UTC)
    if re.search(r"\bday of (the )?week|\bwhat day\b|\bweekday\b", text, re.I):
        out = f"Today is {n:%A}, {n:%d %B %Y} (UTC)."
    elif re.search(r"\btime\b", text, re.I) and not re.search(r"\bdate\b|\btoday\b", text, re.I):
        out = f"The current time is {n:%H:%M} UTC."
    else:
        out = f"Today is {n:%A}, {n:%d %B %Y}; the time is {n:%H:%M} UTC."
    return {"text": out, "tool": "datetime", "iso": n.isoformat(timespec="seconds")}


# ---- quiz ----
class Q(BaseModel):
    question: str
    choices: list[str]
    answer_index: int

    @model_validator(mode="after")
    def _ok(self):
        if not 2 <= len(self.choices) <= 6 or not 0 <= self.answer_index < len(self.choices):
            raise ValueError("bad choices/answer_index")
        return self


class Quiz(BaseModel):
    questions: list[Q]

    @field_validator("questions")
    @classmethod
    def _n(cls, v):
        if not 1 <= len(v) <= 10:
            raise ValueError("1-10 questions")
        return v


NUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}


def requested_count(text: str) -> int | None:
    m = re.search(r"\b(\d+|" + "|".join(NUM) + r")[- ]question", text, re.I)
    return None if not m else int(m.group(1)) if m.group(1).isdigit() else NUM[m.group(1).lower()]


def quiz_create(generated: str, question: str) -> dict:
    raw = re.sub(r"^```(?:json)?|```$", "", generated.strip(), flags=re.M).strip()
    try:
        quiz = Quiz.model_validate(json.loads(raw))
    except (json.JSONDecodeError, ValidationError) as e:
        raise ToolError(f"quiz failed schema validation ({type(e).__name__})") from None
    want = requested_count(question)
    if want and len(quiz.questions) != want:
        raise ToolError(f"asked for {want} questions, got {len(quiz.questions)}")
    qid = f"quiz_{uuid.uuid4().hex[:8]}"
    store.save_quiz(qid, quiz.model_dump())  # answer key stays server-side
    lines = [f"Quiz {qid} ({len(quiz.questions)} questions). Reply with quiz_id and answers (e.g. A, C, B...)."]
    for i, q in enumerate(quiz.questions, 1):
        lines.append(f"{i}. {q.question}")
        lines += [f"   {chr(65 + j)}. {c}" for j, c in enumerate(q.choices)]
    return {"text": "\n".join(lines), "tool": "quiz_create", "quiz_id": qid}


def quiz_score(args: dict | None) -> dict:
    args = args or {}
    key = store.get_quiz(str(args.get("quiz_id", "")))
    if key is None:
        raise ToolError("unknown quiz_id")
    answers = args.get("answers")
    if not isinstance(answers, list) or len(answers) != len(key["questions"]):
        raise ToolError(f"expected {len(key['questions'])} answers")
    given = [a if isinstance(a, int) else ord(str(a).strip().upper()[:1] or "?") - 65 for a in answers]
    right = [g == q["answer_index"] for g, q in zip(given, key["questions"])]
    detail = [f"{i}. {'correct' if r else 'incorrect (answer: ' + chr(65 + q['answer_index']) + ')'}"
              for i, (r, q) in enumerate(zip(right, key["questions"]), 1)]
    return {"text": f"Score: {sum(right)}/{len(right)}\n" + "\n".join(detail), "tool": "quiz_score",
            "score": sum(right), "total": len(right)}
