"""Synthetic demo data loader.

Usage (in the backend folder):
    python -m app.seed                    # class 7/A + 30 synthetic students (if missing)
    python -m app.seed --reset            # reset the database and reload
    python -m app.seed --with-assessment  # also create a Fractions assessment + demo answers

NO real student data is used; all names are fictional.
"""

import argparse

from sqlalchemy import select
from sqlalchemy.orm import Session

from .data.demo_answers import DEMO_STUDENTS
from .data.question_bank import LEARNING_OBJECTIVES, QUESTION_BANK_BY_KEY
from .database import Base, SessionLocal, engine, init_db
from .models import SchoolClass, Student, StudentAnswer
from .schemas import AssessmentCreate
from .services.rule_engine import is_answer_correct

DEMO_CLASS_NAME = "7/A"


def seed_base(db: Session) -> SchoolClass:
    c = db.scalar(select(SchoolClass).where(SchoolClass.name == DEMO_CLASS_NAME))
    if c is None:
        c = SchoolClass(name=DEMO_CLASS_NAME, grade=7)
        db.add(c)
        db.flush()
    existing = {s.student_code for s in c.students}
    for d in DEMO_STUDENTS:
        if d["student_code"] not in existing:
            c.students.append(Student(name=d["name"], student_code=d["student_code"]))
    db.commit()
    db.refresh(c)
    return c


def seed_assessment_with_answers(db: Session, c: SchoolClass) -> int:
    from .routes.assessments import create_assessment_from_bank

    a = create_assessment_from_bank(
        db, AssessmentCreate(class_id=c.id, learning_objective=LEARNING_OBJECTIVES[0])
    )
    by_code = {s.student_code: s for s in c.students}
    q_by_key = {q.bank_key: q for q in a.questions}
    for d in DEMO_STUDENTS:
        s = by_code[d["student_code"]]
        for key, (answer, reasoning) in d["answers"].items():
            q = q_by_key[key]
            db.add(
                StudentAnswer(
                    student_id=s.id,
                    question_id=q.id,
                    answer=answer,
                    reasoning=reasoning or None,
                    is_correct=is_answer_correct(QUESTION_BANK_BY_KEY[key], answer),
                )
            )
    db.commit()
    return a.id


def seed_if_empty() -> None:
    with SessionLocal() as db:
        if db.scalar(select(SchoolClass.id).limit(1)) is None:
            seed_base(db)


def main() -> None:
    parser = argparse.ArgumentParser(description="Learning Radar synthetic demo data")
    parser.add_argument("--reset", action="store_true", help="Drop all tables and recreate them")
    parser.add_argument("--with-assessment", action="store_true", help="Also create an assessment and demo answers")
    args = parser.parse_args()

    if args.reset:
        Base.metadata.drop_all(bind=engine)
    init_db()
    with SessionLocal() as db:
        c = seed_base(db)
        print(f"Class {c.name}: {len(c.students)} synthetic students")
        if args.with_assessment:
            aid = seed_assessment_with_answers(db, c)
            print(f"Assessment #{aid} created and demo answers loaded (analysis not run yet).")


if __name__ == "__main__":
    main()
