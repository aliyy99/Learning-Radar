from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..data.question_bank import QUESTION_BANK_BY_KEY
from ..database import get_db
from ..models import StudentAnswer
from ..schemas import BulkAnswersIn, BulkAnswersOut
from ..services.rule_engine import is_answer_correct
from .assessments import get_assessment_or_404

router = APIRouter(prefix="/api/answers", tags=["answers"])


@router.post("/bulk", response_model=BulkAnswersOut)
def save_bulk(payload: BulkAnswersIn, db: Session = Depends(get_db)):
    """Saves answers in bulk (updates existing ones). Records with an empty answer and reasoning are deleted."""
    a = get_assessment_or_404(db, payload.assessment_id)
    q_by_id = {q.id: q for q in a.questions}
    student_ids = {s.id for s in a.school_class.students}

    bad_q = sorted({x.question_id for x in payload.answers} - q_by_id.keys())
    bad_s = sorted({x.student_id for x in payload.answers} - student_ids)
    if bad_q:
        raise HTTPException(400, f"Question IDs that do not belong to this assessment: {bad_q}")
    if bad_s:
        raise HTTPException(400, f"Student IDs that do not belong to this class: {bad_s}")

    existing = {
        (x.student_id, x.question_id): x
        for x in db.scalars(select(StudentAnswer).where(StudentAnswer.question_id.in_(q_by_id.keys()))).all()
    }
    saved = removed = correct = 0
    for item in payload.answers:
        key = (item.student_id, item.question_id)
        answer = (item.answer or "").strip()
        reasoning = (item.reasoning or "").strip() or None
        row = existing.get(key)
        if not answer and not reasoning:
            if row is not None:
                db.delete(row)
                existing.pop(key)
                removed += 1
            continue
        qdef = QUESTION_BANK_BY_KEY[q_by_id[item.question_id].bank_key]
        ok = is_answer_correct(qdef, answer)
        if row is None:
            row = StudentAnswer(student_id=item.student_id, question_id=item.question_id)
            db.add(row)
            existing[key] = row
        row.answer, row.reasoning, row.is_correct = answer, reasoning, ok
        saved += 1
        correct += int(ok)
    db.commit()
    return BulkAnswersOut(assessment_id=a.id, saved=saved, removed=removed, correct=correct)
