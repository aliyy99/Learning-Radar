from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import SchoolClass, Student
from ..schemas import StudentCreate, StudentOut

router = APIRouter(prefix="/api/students", tags=["students"])


@router.post("", response_model=StudentOut, status_code=201)
def create_student(payload: StudentCreate, db: Session = Depends(get_db)):
    if db.get(SchoolClass, payload.class_id) is None:
        raise HTTPException(404, "Class not found")
    code = payload.student_code.strip()
    exists = db.scalar(select(Student).where(Student.class_id == payload.class_id, Student.student_code == code))
    if exists:
        raise HTTPException(409, f"A student with code {code} already exists in this class")
    s = Student(class_id=payload.class_id, name=payload.name.strip(), student_code=code)
    db.add(s)
    db.commit()
    db.refresh(s)
    return s
