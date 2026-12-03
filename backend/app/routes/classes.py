from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import SchoolClass, Student
from ..schemas import ClassCreate, ClassOut, ClassUpdate, StudentOut

router = APIRouter(prefix="/api/classes", tags=["classes"])


def _to_out(c: SchoolClass, count: int) -> ClassOut:
    return ClassOut(id=c.id, name=c.name, grade=c.grade, created_at=c.created_at, student_count=count)


def _get_or_404(db: Session, class_id: int) -> SchoolClass:
    c = db.get(SchoolClass, class_id)
    if c is None:
        raise HTTPException(404, "Class not found")
    return c


@router.get("", response_model=list[ClassOut])
def list_classes(db: Session = Depends(get_db)):
    counts = dict(db.execute(select(Student.class_id, func.count(Student.id)).group_by(Student.class_id)).all())
    classes = db.scalars(select(SchoolClass).order_by(SchoolClass.name)).all()
    return [_to_out(c, counts.get(c.id, 0)) for c in classes]


@router.post("", response_model=ClassOut, status_code=201)
def create_class(payload: ClassCreate, db: Session = Depends(get_db)):
    c = SchoolClass(name=payload.name.strip(), grade=payload.grade)
    db.add(c)
    db.commit()
    db.refresh(c)
    return _to_out(c, 0)


@router.patch("/{class_id}", response_model=ClassOut)
def update_class(class_id: int, payload: ClassUpdate, db: Session = Depends(get_db)):
    """Changes the class name and/or grade (only the fields that are sent)."""
    c = _get_or_404(db, class_id)
    if payload.name is not None:
        if not payload.name.strip():
            raise HTTPException(400, "The class name cannot be empty")
        c.name = payload.name.strip()
    if payload.grade is not None:
        c.grade = payload.grade
    db.commit()
    db.refresh(c)
    return _to_out(c, len(c.students))


@router.delete("/{class_id}", status_code=204)
def delete_class(class_id: int, db: Session = Depends(get_db)):
    """Deletes the class together with its students, assessments, questions, answers, analyses and categories."""
    db.delete(_get_or_404(db, class_id))
    db.commit()
    return Response(status_code=204)


@router.get("/{class_id}/students", response_model=list[StudentOut])
def list_students(class_id: int, db: Session = Depends(get_db)):
    return _get_or_404(db, class_id).students
