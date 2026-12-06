"""The local model judges each answer, then groups all mistakes of the assessment into kinds of its own naming."""

from __future__ import annotations

import hashlib
import logging
import re

from . import gemini, handwriting, statuses as st
from .contracts import AnalyzerError, AnswerVerdict, Mistake, NewCategory, QuestionAnalysis, QuestionAnalysisRequest

logger = logging.getLogger(__name__)

_VERDICT_PROMPT = """A student solved this {subject} question. The work was read from handwriting by OCR, so small reading errors are possible.
Question: {question}
Correct answer: {correct}
Student's work:
<<<
{work}
>>>
Reply with JSON only: {{"final_answer": "<the student's final answer>", "is_correct": <true if it means the same as the correct answer, else false>}}"""

# Writing the correct solution first makes the small model compare line by line instead of guessing.
_MISTAKE_PROMPT = """You are an experienced {subject} teacher (grade {grade}, topic: {topic}). A student's solution is wrong. The work was read from handwriting by OCR, so small reading errors are possible.
Question: {question}
Correct answer: {correct}
Student's work:
<<<
{work}
>>>
First write the correct solution in short steps. Then compare the student's lines with it, one by one, and find the first line where the student goes wrong.
Reply with JSON only:
{{"correct_solution": "<short steps of the correct solution>",
"wrong_line": "<the first wrong line, copied from the student's work>",
"what_went_wrong": "<two short sentences for the teacher: what exactly is wrong in that line and what it should have been>",
"kind": "<misconception if it comes from a misunderstanding, slip if it is a careless error>"}}"""

# Seeing all mistakes side by side groups them far more consistently than judging pairs one at a time.
_GROUP_PROMPT = """You are an experienced {subject} teacher. These are the mistakes students made in one assessment. Group them by the idea the student misunderstood (not by question or topic), so that one short lesson fixes each group. Mistakes about different ideas go into different groups; a group may have one mistake.
{known}{items}
Reply with JSON only:
{{"groups": [{{"name": "<short general name of the kind of mistake, 3-6 words>", "description": "<one sentence describing this kind of mistake in general>", "mistakes": [<the numbers of the mistakes in this group>]{reuse}}}]}}"""

_LABEL_PROMPT = """You are an experienced {subject} teacher. These are the mistakes students made in one assessment. Name the kind of each mistake by the idea the student misunderstood (not by question or topic). Mistakes about the same idea must get exactly the same name; mistakes about different ideas get different names.
{items}
Reply with JSON only: {{"mistakes": [{{"number": <mistake number>, "kind": "<short general name of the kind of mistake, 3-6 words>", "description": "<one sentence describing this kind of mistake in general>"}}]}}"""

# Offered only when earlier groups exist: with nothing to reuse, the field makes the model drop "mistakes".
_REUSE_FIELD = ', "same_as": "<the code of a group found so far that has the same idea, or NEW>"'

_GEMINI_GROUP_PROMPT = """You are an experienced teacher and assessment expert. Below are the mistakes students made in one assessment.
Subject: {subject}
Grade: {grade}
Topic: {topic}

Questions:
{questions}

Mistakes (each one was read from the student's handwritten work by OCR and noted by a teaching assistant; the note can be imprecise):
{mistakes}

Group the mistakes by the underlying error: the idea or skill the student got wrong, not the question or the topic. Mistakes with the same underlying error belong together even when they are in different questions or worded differently; mistakes about different ideas go into different groups. Put every mistake number in exactly one group. Judge from what the student wrote when the note seems wrong.
For each group write:
- name: a short, specific name of the error that a teacher would recognise (3-7 words), for example "Reading 'less than' as addition"
- description: one sentence that explains the error in general terms
- kind: "misconception" if it comes from a misunderstanding, "slip" if it is a careless error
- activity: a short classroom activity for grade {grade} students that fixes this error, with title, method, duration_minutes (10-40), materials, steps (3-6 short steps) and followup_questions (2-3 short questions that check understanding)
Write everything in English.
Reply with JSON only, in this shape:
{{"groups": [{{"name": "", "description": "", "kind": "misconception", "mistakes": [1, 2], "activity": {{"title": "", "method": "", "duration_minutes": 15, "materials": [""], "steps": [""], "followup_questions": [""]}}}}]}}"""

_ACTIVITY_PROMPT = """You are an experienced {subject} teacher. Some grade {grade} students ({topic}) make this mistake:
{name}: {description}
Write a short classroom activity that fixes it. Reply with JSON only:
{{"title": "<activity title>", "method": "<teaching method in a few words>", "duration_minutes": <10 to 40>,
"materials": ["<material>"], "steps": ["<step 1>", "<step 2>", "<step 3>"],
"followup_questions": ["<a short question to check the student has understood>", "<another one>"]}}
Keep every item short."""

_MAX_WORK = 2000
# The default Ollama context (4096 tokens) holds about this many mistakes plus the reply.
_GROUP_CHUNK = 40
_cache: dict[str, dict] = {}
_activities: dict[str, dict] = {}


class ModelUnavailableError(AnalyzerError):
    pass


def _text(data: dict, key: str, limit: int = 600) -> str:
    v = data.get(key)
    return "" if v is None else str(v).strip()[:limit]


def _items(data: dict, key: str) -> list[str]:
    v = data.get(key)
    return [str(x).strip()[:300] for x in v if str(x).strip()] if isinstance(v, list) else []


def _flag(v) -> bool | None:
    if isinstance(v, bool):
        return v
    s = str(v).strip().lower()
    return True if s in ("true", "yes", "1") else False if s in ("false", "no", "0") else None


def _norm(name: str) -> str:
    return re.sub(r"\W+", " ", name.casefold()).strip()


def _cached(prompt: str, max_tokens: int) -> dict:
    key = hashlib.sha256(prompt.encode()).hexdigest()
    if key not in _cache:
        _cache[key] = _ask(prompt, max_tokens)
    return _cache[key]


def _ask(prompt: str, max_tokens: int) -> dict:
    try:
        try:
            return handwriting.ask_json(prompt, max_tokens)
        except ValueError:
            # Usually a reply cut off at the token limit; one longer try is cheaper than losing the answer.
            return handwriting.ask_json(prompt, max_tokens * 2)
    except ConnectionError:
        raise ModelUnavailableError("The local model (Ollama) did not answer. Start Ollama and run the analysis again.") from None


class ModelAnalyzer:
    batch_size = 1

    def __init__(self):
        self.grouped_by = ""  # the model that named the kinds of mistakes in this run

    @property
    def name(self) -> str:
        from ..config import get_settings

        local = get_settings().handwriting_model
        return f"{local} + {self.grouped_by}" if self.grouped_by and self.grouped_by != local else local

    def analyze(self, req: QuestionAnalysisRequest) -> QuestionAnalysis:
        verdicts = []
        for item in req.answers:
            work = (item.reasoning or item.answer or "").strip()[:_MAX_WORK]
            fields = dict(subject=req.subject or "school", question=req.question_text, correct=req.correct_answer, work=work)
            verdict = _cached(_VERDICT_PROMPT.format(**fields), 80)
            is_correct = _flag(verdict.get("is_correct"))
            if is_correct is None:
                raise ValueError(f"The model gave no verdict for {req.question_id}")
            final = _text(verdict, "final_answer", 200)
            if is_correct:
                verdicts.append(AnswerVerdict(
                    student_id=item.student_id, is_correct=True, status=st.NO_ISSUE,
                    evidence=f"Final answer: {final or '(none)'}", explanation="The answer matches the correct answer.",
                    confidence=0.8, final_answer=final,
                ))
                continue
            data = _cached(_MISTAKE_PROMPT.format(**fields, grade=req.grade or "unknown", topic=req.topic or "-"), 450)
            slip = any(w in _text(data, "kind").lower() for w in ("slip", "careless"))
            line = _text(data, "wrong_line", 300)
            verdicts.append(AnswerVerdict(
                student_id=item.student_id, is_correct=False, status=st.FOLLOWUP if slip else st.LIKELY,
                evidence=f"“{line}”" if line else f"Final answer: {final or '(none)'}",
                explanation=_text(data, "what_went_wrong") or f"The final answer {final} does not match the correct answer.",
                confidence=0.6 if slip else 0.7, final_answer=final,
            ))
        return QuestionAnalysis(question_id=req.question_id, diagnoses=verdicts)

    def categorize(self, mistakes: list[Mistake], context, notes: list[str]) -> tuple[list[NewCategory], dict[int, str]]:
        """Kinds of mistakes and the kind of each mistake; Gemini when it is set up, else the local model."""
        if gemini.enabled():
            try:
                return self._gemini_groups(mistakes, context)
            except gemini.GeminiError as exc:
                notes.append(f"Gemini could not group the mistakes ({exc}), so the local model did it.")
        self.grouped_by = self.name
        return self._local_groups(mistakes, context)

    def _gemini_groups(self, mistakes: list[Mistake], context) -> tuple[list[NewCategory], dict[int, str]]:
        questions: dict[str, Mistake] = {}
        for m in mistakes:
            questions.setdefault(m.question_label, m)
        data, model = gemini.ask_json(_GEMINI_GROUP_PROMPT.format(
            subject=context.subject or "-", grade=context.grade or "-", topic=context.topic or "-",
            questions="\n".join(
                f"{q.question_label}: {q.question_text.strip()[:600]} (correct answer: {q.correct_answer})"
                for q in questions.values()
            ),
            mistakes="\n".join(
                f"{n + 1}. [{m.question_label}] Student wrote: {m.evidence} Note: {m.note}" for n, m in enumerate(mistakes)
            ),
        ))
        categories: list[NewCategory] = []
        codes: dict[int, str] = {}
        for g in data.get("groups") or []:
            if not isinstance(g, dict) or not _text(g, "name"):
                continue
            members = []
            for n in g.get("mistakes") if isinstance(g.get("mistakes"), list) else []:
                try:
                    i = mistakes[int(n) - 1].index
                except (TypeError, ValueError, IndexError):
                    continue
                if i not in codes:
                    members.append(i)
            if not members:
                continue
            code = f"G{len(categories) + 1}"
            act = _activity_from(g.get("activity") if isinstance(g.get("activity"), dict) else {}, _text(g, "name", 120))
            categories.append(NewCategory(
                code=code, name=_text(g, "name", 120), description=_text(g, "description", 400) or _text(g, "name", 120),
                activity_title=act["title"], method=act["method"], duration_minutes=act["duration_minutes"],
                materials=act["materials"], steps=act["steps"], followup_questions=act["followup_questions"],
                slip=_text(g, "kind").lower().startswith("slip"),
            ))
            codes.update({i: code for i in members})
        if not categories:
            raise gemini.GeminiError(f"{model} returned no groups")
        self.grouped_by = model
        return categories, codes

    def _local_groups(self, mistakes: list[Mistake], context) -> tuple[list[NewCategory], dict[int, str]]:
        subject = context.subject or "school"
        groups: list[dict] = []
        choices: dict[int, list[int]] = {}
        for start in range(0, len(mistakes), _GROUP_CHUNK):
            chunk = mistakes[start : start + _GROUP_CHUNK]
            known = ""
            if groups:
                listed = "\n".join(f"G{k + 1}: {g['name']} - {g['description']}" for k, g in enumerate(groups))
                known = f"Groups found so far (reuse them when the idea is the same):\n{listed}\nNew mistakes:\n"
            items = "\n".join(f"{n + 1}. {m.note}" for n, m in enumerate(chunk))
            data = _ask(_GROUP_PROMPT.format(
                subject=subject, known=known, items=items, reuse=_REUSE_FIELD if groups else "",
            ), 120 + 25 * len(chunk))
            for g in data.get("groups") or []:
                if not isinstance(g, dict):
                    continue
                m = re.fullmatch(r"G(\d+)", _text(g, "same_as").upper())
                if m and 0 < int(m.group(1)) <= len(groups):
                    target = int(m.group(1)) - 1
                else:
                    name = _text(g, "name", 120)
                    if not name:
                        continue
                    groups.append({"name": name, "description": _text(g, "description", 400) or name})
                    target = len(groups) - 1
                members = g.get("mistakes") if isinstance(g.get("mistakes"), list) else []
                for n in members:
                    try:
                        i = chunk[int(n) - 1].index
                    except (TypeError, ValueError, IndexError):
                        continue
                    choices.setdefault(i, []).append(target)
                    groups[target]["size"] = groups[target].get("size", 0) + 1

        # The small model sometimes names the groups but leaves out their members; label those mistakes one by one.
        missing = [m for m in mistakes if m.index not in choices]
        for start in range(0, len(missing), _GROUP_CHUNK):
            chunk = missing[start : start + _GROUP_CHUNK]
            items = "\n".join(f"{n + 1}. {m.note}" for n, m in enumerate(chunk))
            data = _ask(_LABEL_PROMPT.format(subject=subject, items=items), 120 + 45 * len(chunk))
            for row in data.get("mistakes") or []:
                if not isinstance(row, dict) or not _text(row, "kind"):
                    continue
                try:
                    i = chunk[int(row.get("number")) - 1].index
                except (TypeError, ValueError, IndexError):
                    continue
                name = _text(row, "kind", 120)
                target = next((k for k, g in enumerate(groups) if _norm(g["name"]) == _norm(name)), None)
                if target is None:
                    groups.append({"name": name, "description": _text(row, "description", 400) or name, "size": 0})
                    target = len(groups) - 1
                choices.setdefault(i, []).append(target)
                groups[target]["size"] = groups[target].get("size", 0) + 1

        # A mistake the model put into two groups belongs to the narrower one.
        assigned = {i: min(ks, key=lambda k: groups[k]["size"]) for i, ks in choices.items()}

        used = sorted(set(assigned.values()))
        codes = {k: f"G{n + 1}" for n, k in enumerate(used)}
        categories = []
        for k in used:
            g = groups[k]
            act = self._activity(context, g["name"], g["description"])
            categories.append(NewCategory(
                code=codes[k], name=g["name"], description=g["description"],
                activity_title=act["title"], method=act["method"], duration_minutes=act["duration_minutes"],
                materials=act["materials"], steps=act["steps"], followup_questions=act["followup_questions"],
            ))
        return categories, {i: codes[k] for i, k in assigned.items()}

    def _activity(self, context, name: str, description: str) -> dict:
        key = _norm(f"{context.subject}|{context.grade}|{name}")
        if key in _activities:
            return _activities[key]
        try:
            data = _ask(_ACTIVITY_PROMPT.format(
                subject=context.subject or "school", grade=context.grade or "", topic=context.topic or "-",
                name=name, description=description,
            ), 600)
        except ValueError:
            logger.warning("No activity could be written for %r", name)
            data = {}
        act = _activity_from(data, name)
        if data:
            _activities[key] = act
        return act


def _activity_from(data: dict, name: str) -> dict:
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
