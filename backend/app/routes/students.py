from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import SchoolClass, Student
from ..schemas import StudentCreate, StudentOut, StudentUpdate

router = APIRouter(prefix="/api/students", tags=["students"])


def _get_or_404(db: Session, student_id: int) -> Student:
    s = db.get(Student, student_id)
    if s is None:
        raise HTTPException(404, "Student not found")
    return s


def _check_code_free(db: Session, class_id: int, code: str, student_id: int | None = None) -> None:
    other = db.scalar(select(Student).where(Student.class_id == class_id, Student.student_code == code))
    if other is not None and other.id != student_id:
        raise HTTPException(409, f"A student with code {code} already exists in this class")


@router.post("", response_model=StudentOut, status_code=201)
def create_student(payload: StudentCreate, db: Session = Depends(get_db)):
    if db.get(SchoolClass, payload.class_id) is None:
        raise HTTPException(404, "Class not found")
    code = payload.student_code.strip()
    _check_code_free(db, payload.class_id, code)
    s = Student(class_id=payload.class_id, name=payload.name.strip(), student_code=code)
    db.add(s)
    db.commit()
    db.refresh(s)
    return s


@router.patch("/{student_id}", response_model=StudentOut)
def update_student(student_id: int, payload: StudentUpdate, db: Session = Depends(get_db)):
    """Changes the student's name and/or code (only the fields that are sent)."""
    s = _get_or_404(db, student_id)
    if any(v is not None and not v.strip() for v in (payload.name, payload.student_code)):
        raise HTTPException(400, "The name and the student code cannot be empty")
    if payload.student_code is not None:
        code = payload.student_code.strip()
        _check_code_free(db, s.class_id, code, s.id)
        s.student_code = code
    if payload.name is not None:
        s.name = payload.name.strip()
    db.commit()
    db.refresh(s)
    return s


@router.delete("/{student_id}", status_code=204)
def delete_student(student_id: int, db: Session = Depends(get_db)):
    """Deletes the student together with all their answers and analysis results."""
    db.delete(_get_or_404(db, student_id))
    db.commit()
    return Response(status_code=204)
