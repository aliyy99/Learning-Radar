from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..data.demo_answers import DEMO_STUDENTS
from ..data.question_bank import GRADE, LEARNING_OBJECTIVES, QUESTION_BANK, QUESTION_BANK_BY_KEY, SUBJECT, TOPIC
from ..database import get_db
from ..models import Assessment, Diagnosis, Question, SchoolClass, StudentAnswer
from ..schemas import AnswerOut, AssessmentCreate, AssessmentOut, QuestionOut

router = APIRouter(prefix="/api", tags=["assessments"])


def create_assessment(db: Session, payload: AssessmentCreate) -> Assessment:
    """Creates an assessment from bank questions and/or teacher-written questions."""
    school_class = db.get(SchoolClass, payload.class_id)
    if school_class is None:
        raise HTTPException(404, "Class not found")
    keys = payload.question_keys
    if keys is None:
        keys = [] if payload.custom_questions else [q["bank_key"] for q in QUESTION_BANK]
    if not keys and not payload.custom_questions:
        raise HTTPException(400, "Add at least one question")
    unknown = [k for k in keys if k not in QUESTION_BANK_BY_KEY]
    if unknown:
        raise HTTPException(400, f"Question keys not in the question bank: {', '.join(unknown)}")
    if len(set(keys)) != len(keys):
        raise HTTPException(400, "The same question cannot be selected more than once")
    a = Assessment(
        class_id=school_class.id,
        title=(payload.title or f"{payload.topic} Diagnostic Assessment").strip(),
        subject=payload.subject,
        topic=payload.topic,
        learning_objective=payload.learning_objective,
    )
    for key in keys:
        q = QUESTION_BANK_BY_KEY[key]
        a.questions.append(
            Question(
                order=len(a.questions) + 1,
                bank_key=key,
                question_text=q["question_text"],
                correct_answer=q["correct_answer"],
                concept=q["concept"],
            )
        )
    for cq in payload.custom_questions:
        a.questions.append(
            Question(
                order=len(a.questions) + 1,
                bank_key="",
                question_text=cq.question_text.strip(),
                correct_answer=cq.correct_answer.strip(),
                concept=cq.concept.strip(),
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
        learning_objective=a.learning_objective,
        created_at=a.created_at,
        questions=questions,
        answer_count=answer_count,
        diagnosis_count=diag_count,
    )


@router.get("/question-bank")
def question_bank():
    return {
        "subject": SUBJECT,
        "topic": TOPIC,
        "grade": GRADE,
        "learning_objectives": LEARNING_OBJECTIVES,
        "questions": QUESTION_BANK,
    }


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


@router.get("/assessments/{assessment_id}/answers", response_model=list[AnswerOut])
def get_answers(assessment_id: int, db: Session = Depends(get_db)):
    a = get_assessment_or_404(db, assessment_id)
    q_ids = [q.id for q in a.questions]
    return db.scalars(select(StudentAnswer).where(StudentAnswer.question_id.in_(q_ids))).all()


@router.get("/assessments/{assessment_id}/demo-answers")
def demo_answers(assessment_id: int, db: Session = Depends(get_db)):
    """Returns the synthetic demo answers mapped to this assessment's student/question IDs.

    Does not save — the teacher reviews them on the answer entry screen and saves in bulk.
    """
    a = get_assessment_or_404(db, assessment_id)
    by_code = {s.student_code: s for s in a.school_class.students}
    q_by_key = {q.bank_key: q for q in a.questions if q.bank_key}
    out = []
    for demo in DEMO_STUDENTS:
        s = by_code.get(demo["student_code"])
        if s is None:
            continue
        for key, (answer, reasoning) in demo["answers"].items():
            q = q_by_key.get(key)
            if q is not None:
                out.append({"student_id": s.id, "question_id": q.id, "answer": answer, "reasoning": reasoning or None})
    return {"assessment_id": a.id, "synthetic": True, "answers": out}
