"""Gemini checks the students' answers, finds where each wrong one goes wrong, and groups the mistakes into kinds."""

from __future__ import annotations

from dataclasses import dataclass, field

from . import gemini

_CHECK_PROMPT = """You are an experienced {subject} teacher (grade {grade}, topic: {topic}). Check each student's solution to this question.
The solutions were read from handwriting with OCR, so small reading errors are possible; judge what the student clearly meant.

Question: {question}
Correct answer: {correct}

Solutions:
{solutions}

For every solution give:
- final_answer: the student's final answer
- is_correct: true if the final answer means the same as the correct answer (equivalent forms such as 1/2 and 0,5 are correct)
For a wrong answer also give:
- wrong_step: the first wrong line, copied from the student's work
- what_went_wrong: two short sentences for the teacher: what is wrong in that line, what it should have been, and the idea or skill the student got wrong
Write everything in English.
Reply with JSON only, in this shape:
{{"results": [{{"student": "S1", "final_answer": "", "is_correct": false, "wrong_step": "", "what_went_wrong": ""}}]}}"""

_GROUP_PROMPT = """You are an experienced teacher and assessment expert. Below are the mistakes students made in one assessment.
Subject: {subject}
Grade: {grade}
Topic: {topic}

Questions:
{questions}

Mistakes:
{mistakes}

Group the mistakes by the underlying error: the idea or skill the student got wrong, not the question or the topic. Mistakes with the same underlying error belong together even when they are in different questions or worded differently; mistakes about different ideas go into different groups. Put every mistake number in exactly one group.
For each group write:
- name: a short, specific name of the error that a teacher would recognise (3-7 words), for example "Reading 'less than' as addition"
- description: one sentence that explains the error in general terms
- kind: "misconception" if it comes from a misunderstanding, "slip" if it is a careless error
- activity: a short classroom activity for grade {grade} students that fixes this error, with title, method, duration_minutes (10-40), materials, steps (3-6 short steps) and followup_questions (2-3 short questions that check understanding)
Write everything in English.
Reply with JSON only, in this shape:
{{"groups": [{{"name": "", "description": "", "kind": "misconception", "mistakes": [1, 2], "activity": {{"title": "", "method": "", "duration_minutes": 15, "materials": [""], "steps": [""], "followup_questions": [""]}}}}]}}"""

_MAX_WORK = 2000


@dataclass
class Context:
    subject: str = ""
    topic: str = ""
    grade: int | None = None

    def fields(self) -> dict:
        return {"subject": self.subject or "school", "grade": self.grade or "unknown", "topic": self.topic or "-"}


@dataclass
class Verdict:
    is_correct: bool
    final_answer: str
    wrong_step: str = ""
    what_went_wrong: str = ""


@dataclass
class Mistake:
    question_label: str
    question_text: str
    correct_answer: str
    wrong_step: str
    what_went_wrong: str


@dataclass
class Category:
    code: str
    name: str
    description: str
    slip: bool
    activity: dict = field(default_factory=dict)


def _text(data: dict, key: str, limit: int = 600) -> str:
    v = data.get(key)
    return "" if v is None else str(v).strip()[:limit]


def _items(data: dict, key: str) -> list[str]:
    v = data.get(key)
    return [str(x).strip() for x in v if str(x).strip()] if isinstance(v, list) else []


def _flag(v) -> bool | None:
    if isinstance(v, bool):
        return v
    s = str(v).strip().lower()
    return True if s in ("true", "yes", "1") else False if s in ("false", "no", "0") else None


def check_answers(question: str, correct: str, works: list[str], context: Context) -> list[Verdict | None]:
    """The verdict on each student's work (None where Gemini gave none); GeminiError when Gemini cannot answer."""
    solutions = "\n\n".join(f"S{n}:\n<<<\n{w.strip()[:_MAX_WORK]}\n>>>" for n, w in enumerate(works, 1))
    data, _ = gemini.ask_json(_CHECK_PROMPT.format(**context.fields(), question=question, correct=correct, solutions=solutions))
    verdicts: list[Verdict | None] = [None] * len(works)
    for row in data.get("results") or []:
        if not isinstance(row, dict):
            continue
        ref = _text(row, "student").upper().removeprefix("S")
        is_correct = _flag(row.get("is_correct"))
        if not ref.isdigit() or not 0 < int(ref) <= len(works) or is_correct is None:
            continue
        verdicts[int(ref) - 1] = Verdict(
            is_correct=is_correct,
            final_answer=_text(row, "final_answer", 200),
            wrong_step="" if is_correct else _text(row, "wrong_step", 300),
            what_went_wrong="" if is_correct else _text(row, "what_went_wrong"),
        )
    return verdicts


def group_mistakes(mistakes: list[Mistake], context: Context) -> tuple[list[Category], list[str | None]]:
    """The kinds of mistakes and the code of each mistake's kind; GeminiError when Gemini cannot answer."""
    questions = {m.question_label: m for m in mistakes}
    data, model = gemini.ask_json(_GROUP_PROMPT.format(
        **context.fields(),
        questions="\n".join(
            f"{q.question_label}: {q.question_text.strip()[:600]} (correct answer: {q.correct_answer})" for q in questions.values()
        ),
        mistakes="\n".join(
            f"{n}. [{m.question_label}] Wrong step: {m.wrong_step or '-'} Note: {m.what_went_wrong}" for n, m in enumerate(mistakes, 1)
        ),
    ))
    categories: list[Category] = []
    codes: list[str | None] = [None] * len(mistakes)
    for g in data.get("groups") or []:
        if not isinstance(g, dict) or not _text(g, "name"):
            continue
        code = f"G{len(categories) + 1}"
        members = []
        for n in g.get("mistakes") if isinstance(g.get("mistakes"), list) else []:
            try:
                i = int(n) - 1
            except (TypeError, ValueError):
                continue
            if 0 <= i < len(mistakes) and codes[i] is None:
                members.append(i)
        if not members:
            continue
        for i in members:
            codes[i] = code
        name = _text(g, "name", 120)
        categories.append(Category(
            code=code,
            name=name,
            description=_text(g, "description", 400) or name,
            slip=_text(g, "kind").lower().startswith("slip"),
            activity=_activity(g.get("activity") if isinstance(g.get("activity"), dict) else {}, name),
        ))
    if not categories:
        raise gemini.GeminiError(f"{model} returned no groups")
    return categories, codes


def _activity(data: dict, name: str) -> dict:
    try:
        minutes = min(180, max(1, int(data.get("duration_minutes") or 15)))
    except (TypeError, ValueError):
        minutes = 15
    return {
        "title": _text(data, "title", 200) or f"Working on: {name}",
        "method": _text(data, "method", 200),
        "duration_minutes": minutes,
        "materials": _items(data, "materials"),
        "steps": _items(data, "steps") or ["Ask the student to explain the solution aloud and stop at the first wrong step."],
        "followup_questions": _items(data, "followup_questions"),
    }
