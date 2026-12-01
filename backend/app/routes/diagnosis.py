from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..data.misconceptions import misconception_name
from ..data.question_bank import QUESTION_BANK_BY_KEY
from ..database import get_db
from ..models import Diagnosis, StudentAnswer
from ..schemas import DiagnosisOut
from ..services.diagnosis_engine import run_assessment_diagnosis
from .assessments import get_assessment_or_404

router = APIRouter(prefix="/api/diagnosis", tags=["diagnosis"])


@router.post("/{assessment_id}")
def start_diagnosis(assessment_id: int, db: Session = Depends(get_db)):
    """Starts the analysis. LLM errors fall back to the rule-based result; the request does not fail."""
    a = get_assessment_or_404(db, assessment_id)
    q_ids = [q.id for q in a.questions]
    has_answers = db.scalar(select(StudentAnswer.id).where(StudentAnswer.question_id.in_(q_ids)).limit(1))
    if not has_answers:
        raise HTTPException(400, "Save student answers before running the analysis")
    return run_assessment_diagnosis(db, a)


@router.get("/{assessment_id}", response_model=list[DiagnosisOut])
def get_diagnoses(assessment_id: int, student_id: int | None = None, db: Session = Depends(get_db)):
    a = get_assessment_or_404(db, assessment_id)
    q_by_id = {q.id: q for q in a.questions}
    s_by_id = {s.id: s for s in a.school_class.students}
    stmt = select(Diagnosis).where(Diagnosis.question_id.in_(q_by_id.keys()))
    if student_id is not None:
        if student_id not in s_by_id:
            raise HTTPException(404, "Student not found in this class")
        stmt = stmt.where(Diagnosis.student_id == student_id)
    rows = db.scalars(stmt).all()
    answers = {
        (x.student_id, x.question_id): x
        for x in db.scalars(select(StudentAnswer).where(StudentAnswer.question_id.in_(q_by_id.keys()))).all()
    }
    out = []
    for r in rows:
        q, s, ans = q_by_id[r.question_id], s_by_id.get(r.student_id), answers.get((r.student_id, r.question_id))
        out.append(
            DiagnosisOut.model_validate(r).model_copy(
                update={
                    "student_name": s.name if s else "",
                    "student_code": s.student_code if s else "",
                    "question_label": QUESTION_BANK_BY_KEY.get(q.bank_key, {}).get("label", f"Q{q.order}"),
                    "question_text": q.question_text,
                    "correct_answer": q.correct_answer,
                    "student_answer": ans.answer if ans else "",
                    "reasoning": ans.reasoning if ans else None,
                    "is_correct": ans.is_correct if ans else False,
                    "misconception_name": misconception_name(r.misconception_code) if r.misconception_code else "",
                }
            )
        )
    out.sort(key=lambda d: (d.student_code, d.question_label))
    return out
