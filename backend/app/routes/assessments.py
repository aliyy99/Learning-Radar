from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Assessment, Diagnosis, Question, SchoolClass, StudentAnswer
from ..schemas import AnswerOut, AssessmentCreate, AssessmentOut, QuestionOut

router = APIRouter(prefix="/api", tags=["assessments"])


def create_assessment(db: Session, payload: AssessmentCreate) -> Assessment:
    school_class = db.get(SchoolClass, payload.class_id)
    if school_class is None:
        raise HTTPException(404, "Class not found")
    if not payload.questions:
        raise HTTPException(400, "Add at least one question")
    if not payload.subject.strip() or not payload.topic.strip():
        raise HTTPException(400, "Subject and topic cannot be empty")
    a = Assessment(
        class_id=school_class.id,
        title=f"{payload.topic.strip()} Diagnostic Assessment",
        subject=payload.subject.strip(),
        topic=payload.topic.strip(),
    )
    for q in payload.questions:
        a.questions.append(
            Question(
                order=len(a.questions) + 1,
                question_text=q.question_text.strip(),
                correct_answer=q.correct_answer.strip(),
                concept=q.concept.strip(),
            )
        )
    db.add(a)
    db.commit()
    db.refresh(a)
    return a


def get_assessment_or_404(db: Session, assessment_id: int) -> Assessment:
    a = db.get(Assessment, assessment_id)
    if a is None:
        raise HTTPException(404, "Assessment not found")
    return a


def assessment_out(db: Session, a: Assessment) -> AssessmentOut:
    q_ids = [q.id for q in a.questions]
    answer_count = db.scalar(select(func.count(StudentAnswer.id)).where(StudentAnswer.question_id.in_(q_ids))) or 0
    diag_count = db.scalar(select(func.count(Diagnosis.id)).where(Diagnosis.question_id.in_(q_ids))) or 0
    questions = [
        QuestionOut.model_validate(q).model_copy(update={"label": f"Q{q.order}"})
        for q in a.questions
    ]
    return AssessmentOut(
        id=a.id,
        class_id=a.class_id,
        class_name=a.school_class.name,
        title=a.title,
        subject=a.subject,
        topic=a.topic,
        created_at=a.created_at,
        questions=questions,
        answer_count=answer_count,
        diagnosis_count=diag_count,
    )


@router.get("/assessments", response_model=list[AssessmentOut])
def list_assessments(class_id: int | None = None, db: Session = Depends(get_db)):
    stmt = select(Assessment).order_by(Assessment.created_at.desc(), Assessment.id.desc())
    if class_id is not None:
        stmt = stmt.where(Assessment.class_id == class_id)
    return [assessment_out(db, a) for a in db.scalars(stmt).all()]


@router.post("/assessments", response_model=AssessmentOut, status_code=201)
def post_assessment(payload: AssessmentCreate, db: Session = Depends(get_db)):
    return assessment_out(db, create_assessment(db, payload))


@router.get("/assessments/{assessment_id}", response_model=AssessmentOut)
def get_assessment(assessment_id: int, db: Session = Depends(get_db)):
    return assessment_out(db, get_assessment_or_404(db, assessment_id))


@router.delete("/assessments/{assessment_id}", status_code=204)
def delete_assessment(assessment_id: int, db: Session = Depends(get_db)):
    db.delete(get_assessment_or_404(db, assessment_id))
    db.commit()
    return Response(status_code=204)


@router.get("/assessments/{assessment_id}/answers", response_model=list[AnswerOut])
def get_answers(assessment_id: int, db: Session = Depends(get_db)):
    a = get_assessment_or_404(db, assessment_id)
    q_ids = [q.id for q in a.questions]
    return db.scalars(select(StudentAnswer).where(StudentAnswer.question_id.in_(q_ids))).all()
