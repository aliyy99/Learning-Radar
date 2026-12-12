from __future__ import annotations

import logging
import re
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..models import Assessment, Diagnosis, ErrorCategory, StudentAnswer
from . import answer_solver, gemini, statuses as st
from .contracts import AnalyzerError, AnswerItem, AnswerVerdict, Mistake, NewCategory, QuestionAnalysisRequest
from .engines import AnswerAnalyzer, get_answer_analyzer

logger = logging.getLogger(__name__)

MIN_INDEPENDENT_EVIDENCE = 2
_AGGREGATABLE = (st.LIKELY, st.FOLLOWUP)
_CODE_RE = re.compile(r"^C(\d{1,3})$")

BATCH_SIZE = 30

SOURCE_ANALYZED = "analyzed"
SOURCE_BLANK = "blank"
SOURCE_FAILED = "failed"


class AnalyzerUnavailableError(Exception):
    pass


class AnalysisFailedError(Exception):
    pass


@dataclass
class AnalysisContext:
    subject: str = ""
    topic: str = ""
    grade: int | None = None


@dataclass
class DiagnosisInput:
    student_ref: Any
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
    is_correct: bool | None  # None = not analyzed
    status: str
    misconception_code: str | None
    confidence: float | None
    evidence: str
    explanation: str
    recommendation: str
    source: str = SOURCE_ANALYZED
    signals: list[str] = field(default_factory=list)
    final_answer: str = ""


@dataclass
class DiagnosisResult:
    items: list[ItemDiagnosis]
    categories: list[Category]


def _next_code(categories: dict[str, Category]) -> str:
    nums = [int(m.group(1)) for c in categories if (m := _CODE_RE.match(c))]
    return f"C{max(nums, default=0) + 1}"


def _register_categories(new: list[NewCategory], categories: dict[str, Category]) -> dict[str, str]:
    """Returns {engine code: stored code}; same-name categories are merged, clashing codes renumbered."""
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
        evidence="This answer could not be analyzed in this run.",
        explanation="No interpretation is available yet.",
        recommendation="Run the analysis again to complete it.",
        source=SOURCE_FAILED, signals=["NOT_ANALYZED"],
    )


def _analyzed_item(inp: DiagnosisInput, d: AnswerVerdict, code: str | None, grouped_later: bool = False) -> ItemDiagnosis:
    status = d.status
    if d.is_correct and status == st.LIKELY:
        status = st.FOLLOWUP  # a correct answer is never a definite misconception, at most "correct by luck"
    if not d.is_correct and status == st.NO_ISSUE:
        status = st.FOLLOWUP  # a wrong answer cannot be "no issue"
    if status in (st.NO_ISSUE, st.UNKNOWN):
        code = None
    elif status == st.LIKELY and code is None and not grouped_later:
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
        source=SOURCE_ANALYZED, signals=signals, final_answer=d.final_answer.strip(),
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


def _group_mistakes(
    analyzer, inputs: list[DiagnosisInput], result: dict[int, ItemDiagnosis], categories: dict[str, Category],
    context, notes, phase,
) -> None:
    """Lets the analyzer name the kinds of mistakes once every answer is judged, across all questions."""
    wrong = [
        Mistake(i, inputs[i].question_label, inputs[i].question_text, inputs[i].correct_answer, it.explanation, it.evidence)
        for i, it in sorted(result.items())
        if it.source == SOURCE_ANALYZED and it.is_correct is False
    ]
    codes: dict[int, str] = {}
    new: list[NewCategory] = []
    if wrong:
        if phase:
            phase("grouping")
        try:
            new, codes = analyzer.categorize(wrong, context, notes)
        except Exception as exc:
            logger.exception("Grouping the mistakes failed (%s): %s", analyzer.name, exc)
            notes.append(str(exc) if isinstance(exc, AnalyzerError) else "The mistakes could not be grouped into kinds in this run.")
    slips = {c.code: c.slip for c in new}
    mapping = _register_categories(new, categories)
    for i, code in codes.items():
        it = result[i]
        if it.status in (st.NO_ISSUE, st.UNKNOWN):
            continue
        slip = slips.get(code)
        code = mapping.get(code, code)
        if code in categories:
            it.misconception_code = code
            if slip is not None:
                it.status = st.FOLLOWUP if slip else st.LIKELY
    for it in result.values():
        if it.status == st.LIKELY and it.misconception_code is None:
            it.status = st.FOLLOWUP


def diagnose_items(
    inputs: list[DiagnosisInput],
    analyzer: AnswerAnalyzer,
    context: AnalysisContext | None = None,
    batch_size: int | None = None,
    notes: list[str] | None = None,
    progress: Callable[[int], None] | None = None,
    phase: Callable[[str], None] | None = None,
) -> DiagnosisResult:
    context = context or AnalysisContext()
    batch_size = max(1, batch_size or getattr(analyzer, "batch_size", BATCH_SIZE))
    notes = notes if notes is not None else []
    anon: dict[Any, str] = {}
    categories: dict[str, Category] = {}
    result: dict[int, ItemDiagnosis] = {}
    grouped_later = hasattr(analyzer, "categorize")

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
        if to_analyze and not inputs[to_analyze[0]].correct_answer.strip():
            for i in to_analyze:
                result[i] = _failed_item(inputs[i])
            notes.append(
                f"{inputs[to_analyze[0]].question_label} has no correct answer, so its answers were not checked. "
                "Run the analysis again to let Gemini solve it."
            )
            if progress:
                progress(len(result))
            continue
        for start in range(0, len(to_analyze), batch_size):
            batch = to_analyze[start : start + batch_size]
            ref_to_index = {anon.setdefault(inputs[i].student_ref, f"A{len(anon) + 1:02d}"): i for i in batch}
            q = inputs[batch[0]]
            request = QuestionAnalysisRequest(
                question_id=q.question_label,
                question_text=q.question_text,
                correct_answer=q.correct_answer,
                concept=q.concept,
                subject=context.subject,
                topic=context.topic,
                grade=context.grade,
                existing_categories=[
                    {"code": c.code, "name": c.name, "description": c.description} for c in categories.values()
                ],
                next_category_code=_next_code(categories),
                answers=[
                    AnswerItem(ref, (inputs[i].answer or "").strip(), (inputs[i].reasoning or "").strip())
                    for ref, i in ref_to_index.items()
                ],
            )
            try:
                out = analyzer.analyze(request)
            except Exception as exc:
                logger.exception("Answer analysis failed (%s) for %s: %s", analyzer.name, q.question_label, exc)
                note = str(exc) if isinstance(exc, AnalyzerError) else f"Some answers to {q.question_label} could not be analyzed."
                if note not in notes:
                    notes.append(note)
                out = None
            if out is not None:
                mapping = _register_categories(out.new_categories, categories)
                for d in out.diagnoses:
                    i = ref_to_index.get(d.student_id.strip())
                    if i is None or i in result:
                        continue
                    code = d.category_code
                    code = mapping.get(code, code) if code else None
                    result[i] = _analyzed_item(inputs[i], d, code if code in categories else None, grouped_later)
            for i in batch:
                if i not in result:
                    result[i] = _failed_item(inputs[i])
            if progress:
                progress(len(result))

    if grouped_later:
        _group_mistakes(analyzer, inputs, result, categories, context, notes, phase)
    items = [result[i] for i in range(len(inputs))]
    aggregate_patterns(items)
    used = {it.misconception_code for it in items if it.misconception_code}
    return DiagnosisResult(items, [c for c in categories.values() if c.code in used])


def _solve_unanswered(db: Session, assessment: Assessment, questions: list, notes: list[str], phase) -> None:
    unanswered = [q for q in questions if not q.correct_answer.strip()]
    if not unanswered:
        return
    if phase:
        phase("solving")
    try:
        answers, _ = answer_solver.solve(
            [q.question_text for q in unanswered],
            subject=assessment.subject, topic=assessment.topic, grade=assessment.school_class.grade,
        )
    except gemini.GeminiError as exc:
        logger.warning("Gemini could not solve the questions: %s", exc)
        notes.append(f"Gemini could not find the correct answers ({exc}).")
        return
    for q, answer in zip(unanswered, answers):
        if answer:
            q.correct_answer = answer
    db.commit()


def run_assessment_diagnosis(
    db: Session,
    assessment: Assessment,
    analyzer: AnswerAnalyzer | None = None,
    progress: Callable[[int, int], None] | None = None,
    phase: Callable[[str], None] | None = None,
) -> dict:
    analyzer = analyzer or get_answer_analyzer()
    if analyzer is None:
        raise AnalyzerUnavailableError(
            "Answer analysis needs the local model: set HANDWRITING_MODEL (e.g. gemma3:4b) and start Ollama. "
            "The papers are saved and can be analyzed once it is ready."
        )
    questions = list(assessment.questions)
    notes: list[str] = []
    _solve_unanswered(db, assessment, questions, notes, phase)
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
                continue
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
    )
    tick = (lambda done: progress(done, len(inputs))) if progress else None
    res = diagnose_items(inputs, analyzer, context, notes=notes, progress=tick, phase=phase)
    items = res.items
    failed = sum(1 for it in items if it.source == SOURCE_FAILED)
    analyzed = sum(1 for it in items if it.source == SOURCE_ANALYZED)
    if analyzed == 0 and failed:
        raise AnalysisFailedError(
            "No answer could be analyzed, so the previous results were kept. "
            + (" ".join(notes) or "Check the backend logs, or try again.")
        )

    for it in items:
        ans = by_student.get(it.student_ref, {}).get(it.question_ref)
        if ans is not None and it.is_correct is not None:
            ans.is_correct = it.is_correct
            if it.final_answer:
                ans.answer = it.final_answer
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
        "categories_created": len(res.categories),
        "analyzed": analyzed,
        "not_analyzed": failed,
        "engine": analyzer.name,
        "notes": notes,
    }
