"""Adding questions and student answers from photos (read by the AI). Nothing is saved here: the drafts go back
to the teacher for review and are saved with the normal assessment / answer endpoints."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..database import get_db
from ..schemas import AnswerPhotoIn, AnswerPhotoOut, PhotoAnswerOut, PhotoQuestionOut, QuestionPhotoIn, QuestionPhotoOut
from ..services import photo_import
from ..services.photo_import import PhotoImportError
from .assessments import get_assessment_or_404

router = APIRouter(prefix="/api", tags=["photo-import"])

# base64 makes the photos ~4/3 larger; leave room for the JSON around them
_BODY_LIMIT = photo_import.MAX_TOTAL_BYTES * 4 // 3 + 1024 * 1024


def _fail(exc: PhotoImportError):
    return HTTPException(exc.status_code, exc.message)


@router.post("/photo-import/questions", response_model=QuestionPhotoOut, max_body_size=_BODY_LIMIT)
def questions_from_photo(payload: QuestionPhotoIn):
    """Reads the questions (and the correct answers, if written on the page) from photos of a worksheet."""
    try:
        images = photo_import.decode_images(payload.images)
        out, model = photo_import.extract_questions(
            images, subject=payload.subject.strip(), topic=payload.topic.strip(), grade=payload.grade
        )
    except PhotoImportError as exc:
        raise _fail(exc) from None
    return QuestionPhotoOut(
        questions=[PhotoQuestionOut(**q.model_dump()) for q in out.questions], notes=out.notes, model=model
    )


@router.post("/assessments/{assessment_id}/photo-answers", response_model=AnswerPhotoOut, max_body_size=_BODY_LIMIT)
def answers_from_photo(assessment_id: int, payload: AnswerPhotoIn, db: Session = Depends(get_db)):
    """Reads one student's answers and working steps from photos of their paper (does not save)."""
    a = get_assessment_or_404(db, assessment_id)
    students = list(a.school_class.students)
    chosen = None
    if payload.student_id is not None:
        chosen = next((s for s in students if s.id == payload.student_id), None)
        if chosen is None:
            raise HTTPException(400, "This student is not in the assessment's class")
    labels = {f"Q{q.order}": q for q in a.questions}
    try:
        images = photo_import.decode_images(payload.images)
        out, model = photo_import.extract_student_answers(
            images,
            [{"question_id": label, "question": q.question_text} for label, q in labels.items()],
            subject=a.subject,
            topic=a.topic,
            grade=a.school_class.grade,
        )
    except PhotoImportError as exc:
        raise _fail(exc) from None

    notes = [out.notes] if out.notes else []
    detected = photo_import.match_student(students, out.student_name, out.student_code)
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
        answers.append(PhotoAnswerOut(question_id=q.id, label=f"Q{q.order}", answer=item.answer, reasoning=item.reasoning))
    answers.sort(key=lambda x: int(x.label[1:]))
    if unknown:
        notes.append(f"Work that matches no question of this assessment was skipped ({', '.join(unknown[:5])}).")
    if not answers:
        notes.append("No answers were found on the paper.")

    return AnswerPhotoOut(
        assessment_id=a.id,
        student_id=student.id if student else None,
        student_detected=chosen is None and detected is not None,
        name_on_paper=out.student_name,
        answers=answers,
        notes=notes,
        model=model,
    )
