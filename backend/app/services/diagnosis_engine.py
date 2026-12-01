"""Diagnosis engine: rule engine + (optional) LLM layer + student-level pattern aggregation.

Flow:
1. rule_engine.diagnose_answer for every answer (deterministic, always runs).
2. AIService.analyze (if the LLM is enabled) for answers that have reasoning and where the rule engine is uncertain.
   If the LLM fails or is invalid, the rule result is kept.
3. If the same misconception code is supported in ≥2 different questions for the same student -> confirmed_pattern.
4. Results are written to the database.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..data.misconceptions import MISCONCEPTIONS
from ..data.question_bank import QUESTION_BANK_BY_KEY
from ..models import Assessment, Diagnosis, Question, StudentAnswer
from . import rule_engine as re_
from .ai_service import AIRequest, AIService

logger = logging.getLogger(__name__)

MIN_INDEPENDENT_EVIDENCE = 2
_AGGREGATABLE = (re_.LIKELY, re_.FOLLOWUP)


@dataclass
class DiagnosisInput:
    student_ref: Any  # DB id or any key for tests
    question_ref: Any
    question_label: str
    question_def: dict[str, Any]
    answer: str
    reasoning: str | None
    learning_objective: str = ""


@dataclass
class ItemDiagnosis:
    student_ref: Any
    question_ref: Any
    question_label: str
    is_correct: bool
    status: str
    misconception_code: str | None
    confidence: float | None
    evidence: str
    explanation: str
    recommendation: str
    source: str = "rule"
    signals: list[str] = field(default_factory=list)


def _should_ask_llm(inp: DiagnosisInput, rule: re_.RuleDiagnosis) -> bool:
    """The LLM is used only when there is student reasoning and the rule engine is uncertain."""
    return bool(inp.reasoning and inp.reasoning.strip()) and rule.status in (re_.FOLLOWUP, re_.UNKNOWN)


def _merge_llm(item: ItemDiagnosis, llm, rule: re_.RuleDiagnosis, model: str | None = None) -> None:
    """Safely merges the LLM interpretation with the rule result.

    Safeguards (the LLM cannot erase evidence detected by the rules):
    - A definite misconception cannot be attributed to a correct answer (follow-up at most).
    - A wrong answer cannot become "no issue".
    - A "correct answer + flawed reasoning" finding caught by the rules cannot be turned into "no issue".
    - A status that reports a problem cannot have an empty code: if the LLM gives no code, the rule code (or M06) is kept.
    """
    status = llm.status
    if item.is_correct and status == re_.LIKELY:
        status = re_.FOLLOWUP
    if not item.is_correct and status == re_.NO_ISSUE:
        status = re_.FOLLOWUP
    if status == re_.NO_ISSUE and rule.status != re_.NO_ISSUE:
        status = re_.FOLLOWUP
    code = None
    if status != re_.NO_ISSUE:
        code = llm.misconception_code or rule.misconception_code or "M06"
    item.status = status
    item.misconception_code = code
    item.confidence = llm.confidence
    item.evidence = f"{rule.evidence} AI interpretation{f' ({model})' if model else ''}: {llm.evidence}"
    item.explanation = llm.explanation
    item.recommendation = llm.recommended_intervention or rule.recommendation
    item.source = "llm"


def aggregate_patterns(items: list[ItemDiagnosis]) -> None:
    """Per student: upgrades to confirmed_pattern if the same code appears in ≥2 independent questions (in place)."""
    by_student: dict[Any, list[ItemDiagnosis]] = defaultdict(list)
    for it in items:
        by_student[it.student_ref].append(it)
    for student_items in by_student.values():
        by_code: dict[str, list[ItemDiagnosis]] = defaultdict(list)
        for it in student_items:
            if it.misconception_code and it.misconception_code != "M06" and it.status in _AGGREGATABLE:
                by_code[it.misconception_code].append(it)
        for code, group in by_code.items():
            questions = {g.question_ref for g in group}
            if len(questions) < MIN_INDEPENDENT_EVIDENCE:
                continue
            labels = ", ".join(sorted(g.question_label for g in group))
            top = max((g.confidence or 0.0) for g in group)
            for g in group:
                g.status = re_.CONFIRMED
                g.confidence = round(min(0.95, top + 0.1), 2)
                g.evidence = f"{g.evidence} The same pattern was seen in {len(questions)} different questions ({labels})."
                g.recommendation = MISCONCEPTIONS[code]["intervention"]
                if "CROSS_QUESTION_PATTERN" not in g.signals:
                    g.signals.append("CROSS_QUESTION_PATTERN")


def diagnose_items(inputs: list[DiagnosisInput], ai: AIService | None = None) -> list[ItemDiagnosis]:
    """Pure (DB-free) diagnosis function — the testable core."""
    anon: dict[Any, str] = {}
    results: list[ItemDiagnosis] = []
    for inp in inputs:
        rule = re_.diagnose_answer(inp.question_def, inp.answer, inp.reasoning)
        item = ItemDiagnosis(
            student_ref=inp.student_ref,
            question_ref=inp.question_ref,
            question_label=inp.question_label,
            is_correct=rule.is_correct,
            status=rule.status,
            misconception_code=rule.misconception_code,
            confidence=rule.confidence,
            evidence=rule.evidence,
            explanation=rule.explanation,
            recommendation=rule.recommendation,
            signals=list(rule.signals),
        )
        if ai is not None and ai.enabled and _should_ask_llm(inp, rule):
            ref = anon.setdefault(inp.student_ref, f"A{len(anon) + 1:02d}")
            llm = ai.analyze(
                AIRequest(
                    anon_student_ref=ref,
                    question_id=inp.question_label,
                    question_text=inp.question_def["question_text"],
                    correct_answer=inp.question_def["correct_answer"],
                    student_answer=inp.answer,
                    reasoning=inp.reasoning or "",
                    learning_objective=inp.learning_objective,
                    target_codes=list(inp.question_def["target_misconception_codes"]),
                    rule_hypothesis=f"{rule.misconception_code or '-'} / {rule.status}",
                )
            )
            if llm is not None:
                _merge_llm(item, llm, rule, ai.last_model)
        results.append(item)
    aggregate_patterns(results)
    return results


def run_assessment_diagnosis(db: Session, assessment: Assessment, ai: AIService | None = None) -> dict:
    """Analyzes all answers of an assessment and writes the diagnoses to the database."""
    ai = ai or AIService()
    questions: list[Question] = list(assessment.questions)
    q_by_id = {q.id: q for q in questions}
    students = list(assessment.school_class.students)

    answers = db.scalars(
        select(StudentAnswer).where(StudentAnswer.question_id.in_(q_by_id.keys()))
    ).all()
    by_student: dict[int, dict[int, StudentAnswer]] = defaultdict(dict)
    for a in answers:
        by_student[a.student_id][a.question_id] = a

    inputs: list[DiagnosisInput] = []
    for s in students:
        student_answers = by_student.get(s.id)
        if not student_answers:
            continue  # students with no answers are not analyzed
        for q in questions:
            qdef = QUESTION_BANK_BY_KEY.get(q.bank_key)
            if qdef is None:
                logger.warning("Skipped a question with no definition in the question bank: %s", q.bank_key)
                continue
            ans = student_answers.get(q.id)
            inputs.append(
                DiagnosisInput(
                    student_ref=s.id,
                    question_ref=q.id,
                    question_label=qdef["label"],
                    question_def=qdef,
                    answer=ans.answer if ans else "",
                    reasoning=ans.reasoning if ans else None,
                    learning_objective=assessment.learning_objective,
                )
            )

    items = diagnose_items(inputs, ai)

    # Write correctness back to the answers, delete old diagnoses and save the new ones.
    for it in items:
        ans = by_student.get(it.student_ref, {}).get(it.question_ref)
        if ans is not None:
            ans.is_correct = it.is_correct
    db.execute(delete(Diagnosis).where(Diagnosis.question_id.in_(q_by_id.keys())))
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

    return {
        "assessment_id": assessment.id,
        "analyzed_students": len({it.student_ref for it in items}),
        "diagnoses_created": len(items),
        # The mode is based on the diagnoses actually produced (consistent with the dashboard)
        "analysis_mode": "hybrid" if any(it.source == "llm" for it in items) else "rule_based",
        "llm_enabled": ai.enabled,
        "llm_provider": ai.provider.name,
        "llm_calls": ai.stats.calls,
        "llm_successes": ai.stats.successes,
        "llm_failures": ai.stats.failures,
        "llm_cache_hits": ai.stats.cache_hits,
        "llm_skipped": ai.stats.skipped,
        "llm_used_for": sum(1 for it in items if it.source == "llm"),
        "llm_unavailable": ai.stats.unavailable,
        "llm_models_used": ai.stats.models_used,
        "llm_notes": ai.stats.notes,
    }
