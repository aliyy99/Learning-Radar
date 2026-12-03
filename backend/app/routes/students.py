from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import SchoolClass, Student
from ..schemas import (
    ImportedStudentOut, StudentBulkIn, StudentBulkOut, StudentCreate, StudentImportIn, StudentImportOut, StudentOut,
    StudentUpdate,
)
from ..services import documents
from ..services.documents import DocumentError
from ..services.ocr import page_texts
from ..services.roster_import import parse_roster

router = APIRouter(prefix="/api/students", tags=["students"])

_IMPORT_BODY_LIMIT = documents.MAX_UPLOAD_BYTES * 4 // 3 + 1024 * 1024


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
    db.delete(_get_or_404(db, student_id))
    db.commit()
    return Response(status_code=204)


def _class_or_404(db: Session, class_id: int) -> SchoolClass:
    c = db.get(SchoolClass, class_id)
    if c is None:
        raise HTTPException(404, "Class not found")
    return c


@router.post("/import", response_model=StudentImportOut, max_body_size=_IMPORT_BODY_LIMIT)
def preview_import(payload: StudentImportIn, db: Session = Depends(get_db)):
    c = _class_or_404(db, payload.class_id)
    try:
        content = documents.read_documents(documents.decode_uploads([(f.name, f.data) for f in payload.files]))
        entries = parse_roster("\n".join(page_texts(content)))
    except DocumentError as exc:
        raise HTTPException(exc.status_code, exc.message) from None
    notes = list(content.notes)
    if content.image_pages:
        notes.append("The list was read with OCR; check the names and numbers.")
    if not entries:
        notes.append("No students were found in the file.")

    existing = {s.student_code.casefold() for s in c.students}
    taken = existing | {e.student_code.casefold() for e in entries if e.student_code}
    counter = 0

    def next_code() -> str:
        nonlocal counter
        while True:
            counter += 1
            code = f"S{counter:03d}"
            if code.casefold() not in taken:
                taken.add(code.casefold())
                return code

    students = [
        ImportedStudentOut(
            name=e.name,
            student_code=e.student_code or next_code(),
            code_generated=not e.student_code,
            exists=bool(e.student_code) and e.student_code.casefold() in existing,
        )
        for e in entries
    ]
    if any(s.code_generated for s in students):
        notes.append("Students without a number in the file got a generated code (S001, S002, ...).")
    return StudentImportOut(students=students, notes=notes)


@router.post("/bulk", response_model=StudentBulkOut, status_code=201)
def create_bulk(payload: StudentBulkIn, db: Session = Depends(get_db)):
    c = _class_or_404(db, payload.class_id)
    taken = {s.student_code.casefold() for s in c.students}
    created, skipped = 0, []
    for draft in payload.students:
        code, name = draft.student_code.strip(), draft.name.strip()
        if not code or not name or code.casefold() in taken:
            skipped.append(code or name)
            continue
        taken.add(code.casefold())
        db.add(Student(class_id=c.id, name=name, student_code=code))
        created += 1
    db.commit()
    return StudentBulkOut(created=created, skipped=skipped)
