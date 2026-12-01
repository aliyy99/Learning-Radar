"""Diagnosis engine: every answer is analyzed by the LLM, error categories are created on the fly.

Flow:
1. Answers are grouped by question. For each question the LLM receives the question, its correct answer and
   the students' answers (anonymous references only), in batches of LLM_BATCH_SIZE students.
2. For each answer the LLM decides whether it is correct, assigns a status and classifies the error into a
   category. The LLM creates a category the first time it sees a type of error; the categories created so far
   are passed on to the following questions so the same category can be reused across questions.
3. If the same category is seen in ≥2 different questions for the same student -> confirmed_pattern.
4. The categories and diagnoses are written to the database.

Answers left completely blank (no answer, no reasoning) are not sent to the LLM. If the LLM cannot analyze a
batch, those answers are saved as "not analyzed" (status unknown, source "failed") so the teacher can re-run.
"""

from __future__ import annotations

import logging
import re
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import Assessment, Diagnosis, ErrorCategory, StudentAnswer
from . import statuses as st
from .ai_service import AIRequest, AIService, AnswerItem, LLMAnswerDiagnosis, LLMCategory, provider_issue

logger = logging.getLogger(__name__)

MIN_INDEPENDENT_EVIDENCE = 2
_AGGREGATABLE = (st.LIKELY, st.FOLLOWUP)
_CODE_RE = re.compile(r"^C(\d{1,3})$")

SOURCE_LLM = "llm"
SOURCE_BLANK = "blank"
SOURCE_FAILED = "failed"


class AIUnavailableError(Exception):
    """The LLM is not configured, so the analysis cannot run."""


class AnalysisFailedError(Exception):
    """The LLM could not analyze any answer; previous results are kept."""


@dataclass
class AnalysisContext:
    subject: str = ""
    topic: str = ""
    grade: int | None = None
    learning_objective: str = ""


@dataclass
class DiagnosisInput:
    student_ref: Any  # DB id or any key for tests
    question_ref: Any
    question_label: str
    question_text: str
    correct_answer: str
    answer: str
    reasoning: str | None
    concept: str = ""


@dataclass
class Category:
    code: str
    name: str
    description: str
    activity: dict = field(default_factory=dict)


@dataclass
class ItemDiagnosis:
    student_ref: Any
    question_ref: Any
    question_label: str
    is_correct: bool | None  # None = could not be determined (not analyzed)
    status: str
    misconception_code: str | None
    confidence: float | None
    evidence: str
    explanation: str
    recommendation: str
    source: str = SOURCE_LLM
    signals: list[str] = field(default_factory=list)


@dataclass
class DiagnosisResult:
    items: list[ItemDiagnosis]
    categories: list[Category]


# ---------------------------------------------------------------------------
# Categories
# ---------------------------------------------------------------------------
def _next_code(categories: dict[str, Category]) -> str:
    nums = [int(m.group(1)) for c in categories if (m := _CODE_RE.match(c))]
    return f"C{max(nums, default=0) + 1}"


def _register_categories(new: list[LLMCategory], categories: dict[str, Category]) -> dict[str, str]:
    """Adds the LLM's new categories; returns {code used by the LLM: stored code}.

    A new category with the same name as an existing one is merged into it; a malformed or already used code
    is renumbered so that codes stay unique within the assessment.
    """
    mapping: dict[str, str] = {}
    by_name = {c.name.strip().lower(): c.code for c in categories.values()}
    for c in new:
        dup = by_name.get(c.name.strip().lower())
        if dup is not None:
            mapping[c.code] = dup
            continue
        code = c.code.strip().upper()
        if not _CODE_RE.match(code) or code in categories:
            code = _next_code(categories)
        categories[code] = Category(
            code=code,
            name=c.name.strip(),
            description=c.description.strip(),
            activity={
                "title": c.activity_title.strip(),
                "method": c.method.strip(),
                "duration_minutes": c.duration_minutes,
                "materials": c.materials,
                "steps": c.steps,
                "followup_questions": c.followup_questions,
            },
        )
        by_name[c.name.strip().lower()] = code
        mapping[c.code] = code
    return mapping


# ---------------------------------------------------------------------------
# Per-answer results
# ---------------------------------------------------------------------------
def _blank_item(inp: DiagnosisInput) -> ItemDiagnosis:
    return ItemDiagnosis(
        inp.student_ref, inp.question_ref, inp.question_label,
        is_correct=False, status=st.UNKNOWN, misconception_code=None, confidence=None,
        evidence="The answer was left blank.",
        explanation="There is no answer or reasoning to interpret.",
        recommendation="Ask the student to try the question again and explain their thinking aloud.",
        source=SOURCE_BLANK, signals=["EMPTY"],
    )


def _failed_item(inp: DiagnosisInput) -> ItemDiagnosis:
    return ItemDiagnosis(
        inp.student_ref, inp.question_ref, inp.question_label,
        is_correct=None, status=st.UNKNOWN, misconception_code=None, confidence=None,
        evidence="The AI could not analyze this answer in this run.",
        explanation="No interpretation is available yet.",
        recommendation="Run the analysis again to complete it.",
        source=SOURCE_FAILED, signals=["NOT_ANALYZED"],
    )


def _llm_item(inp: DiagnosisInput, d: LLMAnswerDiagnosis, code: str | None) -> ItemDiagnosis:
    """Turns the LLM's interpretation into a diagnosis, keeping the statuses consistent with each other."""
    status = d.status
    if d.is_correct and status == st.LIKELY:
        status = st.FOLLOWUP  # a correct answer is never a definite misconception, at most "correct by luck"
    if not d.is_correct and status == st.NO_ISSUE:
        status = st.FOLLOWUP  # a wrong answer cannot be "no issue"
    if status in (st.NO_ISSUE, st.UNKNOWN):
        code = None
    elif status == st.LIKELY and code is None:
        status = st.FOLLOWUP  # a likely misconception without a category is not actionable
    signals = []
    if d.is_correct and status != st.NO_ISSUE:
        signals.append("CORRECT_WITH_FLAWED_REASONING")
    if status == st.NO_ISSUE:
        default_rec = "No additional intervention needed for this question."
    else:
        default_rec = "Ask the student to explain their solution aloud."
    return ItemDiagnosis(
        inp.student_ref, inp.question_ref, inp.question_label,
        is_correct=d.is_correct, status=status, misconception_code=code, confidence=round(d.confidence, 2),
        evidence=d.evidence.strip(), explanation=d.explanation.strip(),
        recommendation=d.recommended_intervention.strip() or default_rec,
        source=SOURCE_LLM, signals=signals,
    )


def aggregate_patterns(items: list[ItemDiagnosis]) -> None:
    """Per student: upgrades to confirmed_pattern if the same category appears in ≥2 independent questions (in place)."""
    by_student: dict[Any, list[ItemDiagnosis]] = defaultdict(list)
    for it in items:
        by_student[it.student_ref].append(it)
    for student_items in by_student.values():
        by_code: dict[str, list[ItemDiagnosis]] = defaultdict(list)
        for it in student_items:
            if it.misconception_code and it.status in _AGGREGATABLE:
                by_code[it.misconception_code].append(it)
        for group in by_code.values():
            questions = {g.question_ref for g in group}
            if len(questions) < MIN_INDEPENDENT_EVIDENCE:
                continue
            labels = ", ".join(sorted(g.question_label for g in group))
            top = max((g.confidence or 0.0) for g in group)
            for g in group:
                g.status = st.CONFIRMED
                g.confidence = round(min(0.95, top + 0.1), 2)
                g.evidence = f"{g.evidence} The same pattern was seen in {len(questions)} different questions ({labels})."
                if "CROSS_QUESTION_PATTERN" not in g.signals:
                    g.signals.append("CROSS_QUESTION_PATTERN")


def diagnose_items(
    inputs: list[DiagnosisInput],
    ai: AIService,
    context: AnalysisContext | None = None,
    batch_size: int | None = None,
) -> DiagnosisResult:
    """Pure (DB-free) diagnosis function — the testable core."""
    context = context or AnalysisContext()
    batch_size = max(1, batch_size or get_settings().llm_batch_size)
    anon: dict[Any, str] = {}
    categories: dict[str, Category] = {}
    result: dict[int, ItemDiagnosis] = {}  # index in `inputs` -> diagnosis (keeps the input order)

    by_question: dict[Any, list[int]] = defaultdict(list)
    for i, inp in enumerate(inputs):
        by_question[inp.question_ref].append(i)

    for indexes in by_question.values():
        to_analyze = []
        for i in indexes:
            inp = inputs[i]
            if not (inp.answer or "").strip() and not (inp.reasoning or "").strip():
                result[i] = _blank_item(inp)
            else:
                to_analyze.append(i)
        for start in range(0, len(to_analyze), batch_size):
            batch = to_analyze[start : start + batch_size]
            ref_to_index = {anon.setdefault(inputs[i].student_ref, f"A{len(anon) + 1:02d}"): i for i in batch}
            q = inputs[batch[0]]
            out = ai.analyze(
                AIRequest(
                    question_id=q.question_label,
                    question_text=q.question_text,
                    correct_answer=q.correct_answer,
                    concept=q.concept,
                    subject=context.subject,
                    topic=context.topic,
                    grade=context.grade,
                    learning_objective=context.learning_objective,
                    existing_categories=[
                        {"code": c.code, "name": c.name, "description": c.description} for c in categories.values()
                    ],
                    next_category_code=_next_code(categories),
                    answers=[
                        AnswerItem(ref, (inputs[i].answer or "").strip(), (inputs[i].reasoning or "").strip())
                        for ref, i in ref_to_index.items()
                    ],
                )
            )
            if out is not None:
                mapping = _register_categories(out.new_categories, categories)
                for d in out.diagnoses:
                    i = ref_to_index.get(d.student_id.strip())
                    if i is None or i in result:
                        continue  # unknown or duplicate reference
                    code = d.category_code
                    code = mapping.get(code, code) if code else None
                    result[i] = _llm_item(inputs[i], d, code if code in categories else None)
            for i in batch:
                if i not in result:  # the call failed or the LLM skipped this student
                    result[i] = _failed_item(inputs[i])

    items = [result[i] for i in range(len(inputs))]
    aggregate_patterns(items)
    used = {it.misconception_code for it in items if it.misconception_code}
    return DiagnosisResult(items, [c for c in categories.values() if c.code in used])


def run_assessment_diagnosis(db: Session, assessment: Assessment, ai: AIService | None = None) -> dict:
    """Analyzes all answers of an assessment with the LLM and writes the categories and diagnoses to the database."""
    ai = ai or AIService()
    if not ai.enabled:
        raise AIUnavailableError(
            f"AI analysis is not available ({provider_issue() or 'LLM disabled'}). "
            "Set LLM_PROVIDER=gemini and LLM_API_KEY in backend/.env and restart the backend."
        )
    questions = list(assessment.questions)
    q_by_id = {q.id: q for q in questions}
    students = list(assessment.school_class.students)

    answers = db.scalars(select(StudentAnswer).where(StudentAnswer.question_id.in_(q_by_id.keys()))).all()
    by_student: dict[int, dict[int, StudentAnswer]] = defaultdict(dict)
    for a in answers:
        by_student[a.student_id][a.question_id] = a

    inputs: list[DiagnosisInput] = []
    for q in questions:
        for s in students:
            student_answers = by_student.get(s.id)
            if not student_answers:
                continue  # students with no answers are not analyzed
            ans = student_answers.get(q.id)
            inputs.append(
                DiagnosisInput(
                    student_ref=s.id,
                    question_ref=q.id,
                    question_label=f"Q{q.order}",
                    question_text=q.question_text,
                    correct_answer=q.correct_answer,
                    concept=q.concept,
                    answer=ans.answer if ans else "",
                    reasoning=ans.reasoning if ans else None,
                )
            )

    context = AnalysisContext(
        subject=assessment.subject,
        topic=assessment.topic,
        grade=assessment.school_class.grade,
        learning_objective=assessment.learning_objective,
    )
    res = diagnose_items(inputs, ai, context)
    items = res.items
    failed = sum(1 for it in items if it.source == SOURCE_FAILED)
    analyzed = sum(1 for it in items if it.source == SOURCE_LLM)
    if analyzed == 0 and failed:
        notes = " ".join(ai.stats.notes)
        raise AnalysisFailedError(
            "The AI could not analyze any answer, so the previous results were kept. "
            + (notes or "Check the backend logs, or try again in a few minutes.")
        )

    # Write correctness back to the answers, replace old categories and diagnoses.
    for it in items:
        ans = by_student.get(it.student_ref, {}).get(it.question_ref)
        if ans is not None and it.is_correct is not None:
            ans.is_correct = it.is_correct
    db.execute(delete(Diagnosis).where(Diagnosis.question_id.in_(q_by_id.keys())))
    db.execute(delete(ErrorCategory).where(ErrorCategory.assessment_id == assessment.id))
    db.add_all(
        ErrorCategory(
            assessment_id=assessment.id, code=c.code, name=c.name, description=c.description, activity=c.activity
        )
        for c in res.categories
    )
    db.add_all(
        Diagnosis(
            student_id=it.student_ref,
            question_id=it.question_ref,
            misconception_code=it.misconception_code,
            evidence=it.evidence,
            explanation=it.explanation,
            confidence=it.confidence,
            status=it.status,
            recommendation=it.recommendation,
            source=it.source,
        )
        for it in items
    )
    db.commit()
    db.expire(assessment, ["categories"])

    return {
        "assessment_id": assessment.id,
        "analyzed_students": len({it.student_ref for it in items}),
        "diagnoses_created": len(items),
        "analysis_mode": "llm",
        "categories_created": len(res.categories),
        "not_analyzed": failed,
        "llm_provider": ai.provider.name,
        "llm_calls": ai.stats.calls,
        "llm_successes": ai.stats.successes,
        "llm_failures": ai.stats.failures,
        "llm_cache_hits": ai.stats.cache_hits,
        "llm_skipped": ai.stats.skipped,
        "llm_used_for": analyzed,
        "llm_unavailable": ai.stats.unavailable,
        "llm_models_used": ai.stats.models_used,
        "llm_notes": ai.stats.notes,
    }
