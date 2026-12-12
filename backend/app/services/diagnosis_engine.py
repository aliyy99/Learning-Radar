"""Analyzes every answer of an assessment with Gemini and saves the diagnoses and the kinds of mistakes."""

from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..models import Assessment, Diagnosis, ErrorCategory, Question, StudentAnswer
from . import answer_analysis, answer_solver, gemini, statuses as st
from .answer_analysis import Category, Context, Mistake, Verdict

logger = logging.getLogger(__name__)

# A kind of mistake becomes a pattern of the student once it shows up in this many different questions.
MIN_QUESTIONS_FOR_PATTERN = 2

SOURCE_ANALYZED = "analyzed"
SOURCE_BLANK = "blank"
SOURCE_FAILED = "failed"


class AnalyzerUnavailableError(Exception):
    pass


class AnalysisFailedError(Exception):
    pass


@dataclass
class Item:
    """One student's answer to one question; starts as "not analyzed" until a verdict arrives."""

    student_id: int
    question: Question
    answer: StudentAnswer | None
    verdict: Verdict | None = None
    source: str = SOURCE_FAILED
    status: str = st.UNKNOWN
    code: str | None = None
    evidence: str = "This answer could not be analyzed in this run."
    explanation: str = "No interpretation is available yet."
    recommendation: str = "Run the analysis again to complete it."

    @property
    def label(self) -> str:
        return f"Q{self.question.order}"

    @property
    def work(self) -> str:
        return "" if self.answer is None else (self.answer.reasoning or self.answer.answer or "").strip()


def _mark_blank(it: Item) -> None:
    it.source, it.status = SOURCE_BLANK, st.UNKNOWN
    it.evidence = "The answer was left blank."
    it.explanation = "There is no answer or reasoning to interpret."
    it.recommendation = "Ask the student to try the question again and explain their thinking aloud."


def _apply_verdict(it: Item, v: Verdict) -> None:
    it.verdict, it.source = v, SOURCE_ANALYZED
    final = v.final_answer or "(none)"
    if v.is_correct:
        it.status = st.NO_ISSUE
        it.evidence = f"Final answer: {final}"
        it.explanation = "The answer matches the correct answer."
        it.recommendation = "No additional intervention needed for this question."
    else:
        it.status = st.FOLLOWUP  # becomes a likely misconception once its kind of mistake is known
        it.evidence = f"“{v.wrong_step}”" if v.wrong_step else f"Final answer: {final}"
        it.explanation = v.what_went_wrong or f"The final answer {final} does not match the correct answer."
        it.recommendation = "Ask the student to explain their solution aloud."


def _solve_unanswered(db: Session, questions: list[Question], context: Context, notes: list[str], phase) -> None:
    unanswered = [q for q in questions if not q.correct_answer.strip()]
    if not unanswered:
        return
    phase("solving")
    try:
        answers, _ = answer_solver.solve(
            [q.question_text for q in unanswered], subject=context.subject, topic=context.topic, grade=context.grade
        )
    except gemini.GeminiError as exc:
        logger.warning("Gemini could not solve the questions: %s", exc)
        notes.append(f"Gemini could not find the correct answers ({exc}).")
        return
    for q, answer in zip(unanswered, answers):
        if answer:
            q.correct_answer = answer
    db.commit()


def _collect_items(db: Session, assessment: Assessment, questions: list[Question]) -> list[Item]:
    rows = db.scalars(select(StudentAnswer).where(StudentAnswer.question_id.in_([q.id for q in questions]))).all()
    by_student: dict[int, dict[int, StudentAnswer]] = defaultdict(dict)
    for a in rows:
        by_student[a.student_id][a.question_id] = a
    return [
        Item(s.id, q, by_student[s.id].get(q.id))
        for q in questions
        for s in assessment.school_class.students
        if s.id in by_student
    ]


def _check_question(q: Question, items: list[Item], context: Context, notes: list[str]) -> None:
    to_check = []
    for it in items:
        if it.work:
            to_check.append(it)
        else:
            _mark_blank(it)
    if not to_check:
        return
    if not q.correct_answer.strip():
        notes.append(f"Q{q.order} has no correct answer, so its answers were not checked. Run the analysis again to let Gemini solve it.")
        return
    try:
        verdicts = answer_analysis.check_answers(q.question_text, q.correct_answer, [it.work for it in to_check], context)
    except gemini.GeminiError as exc:
        logger.warning("Gemini could not check Q%s: %s", q.order, exc)
        notes.append(f"The answers to Q{q.order} could not be checked ({exc}).")
        return
    for it, v in zip(to_check, verdicts):
        if v is not None:
            _apply_verdict(it, v)


def _group(items: list[Item], context: Context, notes: list[str], phase) -> list[Category]:
    wrong = [it for it in items if it.verdict is not None and not it.verdict.is_correct]
    if not wrong:
        return []
    phase("grouping")
    mistakes = [
        Mistake(it.label, it.question.question_text, it.question.correct_answer, it.verdict.wrong_step, it.verdict.what_went_wrong)
        for it in wrong
    ]
    try:
        categories, codes = answer_analysis.group_mistakes(mistakes, context)
    except gemini.GeminiError as exc:
        logger.warning("Gemini could not group the mistakes: %s", exc)
        notes.append(f"The mistakes could not be grouped into kinds in this run ({exc}).")
        return []
    kind = {c.code: c.kind for c in categories}
    for it, code in zip(wrong, codes):
        if code:
            it.code = code
            it.status = st.FOLLOWUP if kind[code] == "slip" else st.LIKELY
    try:
        answer_analysis.verify_followups(categories, context)
    except gemini.GeminiError as exc:
        logger.warning("Gemini could not check the follow-up questions: %s", exc)
        notes.append("The answers of the follow-up questions could not be double-checked in this run.")
    return categories


def _mark_patterns(items: list[Item]) -> None:
    by_kind: dict[tuple[int, str], list[Item]] = defaultdict(list)
    for it in items:
        if it.code:
            by_kind[(it.student_id, it.code)].append(it)
    for group in by_kind.values():
        if len({it.question.id for it in group}) >= MIN_QUESTIONS_FOR_PATTERN:
            for it in group:
                it.status = st.CONFIRMED


def _save(db: Session, assessment: Assessment, items: list[Item], categories: list[Category]) -> None:
    for it in items:
        if it.answer is not None and it.verdict is not None:
            it.answer.is_correct = it.verdict.is_correct
            if it.verdict.final_answer:
                it.answer.answer = it.verdict.final_answer
    q_ids = [q.id for q in assessment.questions]
    db.execute(delete(Diagnosis).where(Diagnosis.question_id.in_(q_ids)))
    db.execute(delete(ErrorCategory).where(ErrorCategory.assessment_id == assessment.id))
    db.add_all(
        ErrorCategory(
            assessment_id=assessment.id, code=c.code, name=c.name, description=c.description, kind=c.kind, activity=c.activity
        )
        for c in categories
    )
    db.add_all(
        Diagnosis(
            student_id=it.student_id,
            question_id=it.question.id,
            misconception_code=it.code,
            evidence=it.evidence,
            explanation=it.explanation,
            status=it.status,
            recommendation=it.recommendation,
            source=it.source,
        )
        for it in items
    )
    db.commit()
    db.expire(assessment, ["categories"])


def run_assessment_diagnosis(
    db: Session,
    assessment: Assessment,
    progress: Callable[[int, int], None] | None = None,
    phase: Callable[[str], None] | None = None,
) -> dict:
    if not gemini.enabled():
        raise AnalyzerUnavailableError(
            "Answer analysis needs Gemini: set GEMINI_API_KEY in backend/.env. "
            "The papers are saved and can be analyzed once it is set."
        )
    progress = progress or (lambda done, total: None)
    phase = phase or (lambda name: None)
    notes: list[str] = []
    context = Context(assessment.subject, assessment.topic, assessment.school_class.grade)
    questions = list(assessment.questions)

    _solve_unanswered(db, questions, context, notes, phase)
    items = _collect_items(db, assessment, questions)
    by_question: dict[int, list[Item]] = defaultdict(list)
    for it in items:
        by_question[it.question.id].append(it)

    done = 0
    progress(done, len(items))
    for q in questions:
        _check_question(q, by_question[q.id], context, notes)
        done += len(by_question[q.id])
        progress(done, len(items))

    categories = _group(items, context, notes, phase)
    _mark_patterns(items)

    analyzed = sum(1 for it in items if it.source == SOURCE_ANALYZED)
    failed = sum(1 for it in items if it.source == SOURCE_FAILED)
    if analyzed == 0 and failed:
        raise AnalysisFailedError(
            "No answer could be analyzed, so the previous results were kept. "
            + (" ".join(notes) or "Check the backend logs, or try again.")
        )
    _save(db, assessment, items, categories)

    return {
        "assessment_id": assessment.id,
        "analyzed_students": len({it.student_id for it in items}),
        "diagnoses_created": len(items),
        "categories_created": len(categories),
        "analyzed": analyzed,
        "not_analyzed": failed,
        "engine": gemini.models()[0],
        "notes": notes,
    }
