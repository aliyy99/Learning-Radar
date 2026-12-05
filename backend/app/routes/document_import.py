import logging

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..database import get_db
from ..schemas import (
    AnswerDocumentIn, AnswerDocumentOut, DocumentAnswerOut, DocumentQuestionOut, QuestionDocumentIn, QuestionDocumentOut,
    UploadedFile,
)
from ..services import answer_sheets, document_import, documents, handwriting, solution_crops
from ..services.documents import DocumentContent, DocumentError
from .assessments import get_assessment_or_404

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["document-import"])

# base64 makes the files ~4/3 larger; leave room for the JSON around them
_BODY_LIMIT = documents.MAX_UPLOAD_BYTES * 4 // 3 + 1024 * 1024


def _read(files: list[UploadedFile], keep_previews: bool = False) -> DocumentContent:
    return documents.read_documents(documents.decode_uploads([(f.name, f.data) for f in files]), keep_previews)


def _solution_crops(content: DocumentContent, numbers: set[int], notes: list[str]):
    try:
        pages = solution_crops.prepare(content, with_layout=len(numbers) > 1)
        locate = handwriting.locate if handwriting.enabled() else None
        return pages, solution_crops.locate_solutions(pages, numbers, locate)
    except DocumentError:
        raise
    except Exception:
        logger.exception("Solutions could not be cut out of the paper")
        notes.append("The solutions could not be separated on the paper; only the whole paper can be viewed.")
        return list(content.reads or []), []


@router.post("/document-import/questions", response_model=QuestionDocumentOut, max_body_size=_BODY_LIMIT)
def questions_from_document(payload: QuestionDocumentIn):
    try:
        content = _read(payload.files)
        out, model = document_import.extract_questions(
            content, subject=payload.subject.strip(), topic=payload.topic.strip(), grade=payload.grade
        )
    except DocumentError as exc:
        raise HTTPException(exc.status_code, exc.message) from None
    notes = " ".join([*content.notes, out.notes]).strip()
    return QuestionDocumentOut(
        questions=[DocumentQuestionOut(**q.model_dump()) for q in out.questions], notes=notes, model=model
    )


@router.post(
    "/assessments/{assessment_id}/document-answers", response_model=AnswerDocumentOut, max_body_size=_BODY_LIMIT
)
def answers_from_document(assessment_id: int, payload: AnswerDocumentIn, db: Session = Depends(get_db)):
    a = get_assessment_or_404(db, assessment_id)
    students = list(a.school_class.students)
    chosen = None
    if payload.student_id is not None:
        chosen = next((s for s in students if s.id == payload.student_id), None)
        if chosen is None:
            raise HTTPException(400, "This student is not in the assessment's class")
    labels = {f"Q{q.order}": q for q in a.questions}
    try:
        content = _read(payload.files, keep_previews=True)
        out, model = document_import.extract_student_answers(
            content,
            [{"question_id": label, "question": q.question_text} for label, q in labels.items()],
            subject=a.subject,
            topic=a.topic,
            grade=a.school_class.grade,
        )
    except DocumentError as exc:
        raise HTTPException(exc.status_code, exc.message) from None

    notes = [*content.notes, *([out.notes] if out.notes else [])]
    detected = document_import.match_student(students, out.student_name, out.student_code)
    if chosen is None and detected is None:
        notes.append("The student could not be recognized from the paper; choose the student.")
    elif chosen is not None and detected is not None and detected.id != chosen.id:
        notes.append(
            f"The paper seems to belong to {detected.student_code} {detected.name}, not the selected student. Check it."
        )
    student = chosen or detected

    answers, seen, unknown = [], set(), []
    for item in out.answers:
        q = labels.get(item.question_id.strip().upper())
        if q is None:
            unknown.append(item.question_id)
            continue
        if q.id in seen or not (item.answer or item.reasoning):
            continue
        seen.add(q.id)
        answers.append(DocumentAnswerOut(question_id=q.id, label=f"Q{q.order}", answer=item.answer, reasoning=item.reasoning))
    answers.sort(key=lambda x: int(x.label[1:]))
    if unknown:
        notes.append(f"Work that matches no question of this assessment was skipped ({', '.join(unknown[:5])}).")
    if not answers:
        notes.append("No answers were found on the paper.")

    try:
        pages, crops = _solution_crops(content, {q.order for q in a.questions}, notes)
    except DocumentError as exc:
        raise HTTPException(exc.status_code, exc.message) from None
    extracted = [{"question_id": x.question_id, "answer": x.answer, "reasoning": x.reasoning} for x in answers]
    sheet = answer_sheets.create(
        db, a, student.id if student else None, out.student_name or "", pages, crops, extracted
    )

    return AnswerDocumentOut(
        assessment_id=a.id,
        sheet_id=sheet.id,
        student_id=student.id if student else None,
        student_detected=chosen is None and detected is not None,
        name_on_paper=out.student_name,
        answers=answers,
        notes=notes,
        model=model,
    )
