from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import SchoolClass, Student
from ..schemas import ClassCreate, ClassOut, StudentOut

router = APIRouter(prefix="/api/classes", tags=["classes"])


def _to_out(c: SchoolClass, count: int) -> ClassOut:
    return ClassOut(id=c.id, name=c.name, grade=c.grade, created_at=c.created_at, student_count=count)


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


@router.get("/{class_id}/students", response_model=list[StudentOut])
def list_students(class_id: int, db: Session = Depends(get_db)):
    c = db.get(SchoolClass, class_id)
    if c is None:
        raise HTTPException(404, "Class not found")
    return c.students
