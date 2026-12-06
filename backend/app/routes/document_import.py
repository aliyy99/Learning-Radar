import logging

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..database import get_db
from ..schemas import (
    AnswerDocumentIn, AnswerDocumentOut, DocumentQuestionOut, QuestionDocumentIn, QuestionDocumentOut, UploadedFile,
)
from ..services import answer_sheets, document_import, documents, solution_crops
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
        return pages, solution_crops.locate_solutions(pages, numbers)
    except DocumentError:
        raise
    except Exception:
        logger.exception("Solutions could not be cut out of the paper")
        notes.append("The solutions could not be separated on the paper; only the whole paper can be viewed.")
        return solution_crops.prepare(content, with_layout=False), []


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
    """Saves the paper and cuts out each question's solution; the handwriting itself is not read here."""
    a = get_assessment_or_404(db, assessment_id)
    if payload.student_id is not None and payload.student_id not in {s.id for s in a.school_class.students}:
        raise HTTPException(400, "This student is not in the assessment's class")
    try:
        content = _read(payload.files, keep_previews=True)
        notes = list(content.notes)
        pages, crops = _solution_crops(content, {q.order for q in a.questions}, notes)
    except DocumentError as exc:
        raise HTTPException(exc.status_code, exc.message) from None
    sheet = answer_sheets.create(db, a, payload.student_id, "", pages, crops, [])
    return AnswerDocumentOut(
        assessment_id=a.id, sheet_id=sheet.id, student_id=payload.student_id, answers=[], notes=notes
    )
