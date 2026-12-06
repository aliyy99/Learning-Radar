from __future__ import annotations

import shutil
from pathlib import Path

from sqlalchemy import delete, event, inspect, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import AnswerSheet, AnswerSheetPage, Assessment, Diagnosis, SolutionCrop, StudentAnswer
from .answer_store import replace_student_answers
from .ocr import PageRead
from .solution_crops import Crop

_JPEG_QUALITY = 88


def sheet_dir(sheet_id: int) -> Path:
    return Path(get_settings().answer_sheet_dir) / str(int(sheet_id))


def file_path(sheet_id: int, name: str | None) -> Path | None:
    if not name:
        return None
    path = sheet_dir(sheet_id) / Path(name).name
    return path if path.is_file() else None


def _save_jpeg(image, path: Path) -> None:
    from PIL import Image

    Image.fromarray(image).save(path, "JPEG", quality=_JPEG_QUALITY)


def create(
    db: Session,
    assessment: Assessment,
    student_id: int | None,
    name_on_paper: str,
    pages: list[PageRead],
    crops: list[Crop],
    extracted: list[dict],
) -> AnswerSheet:
    sheet = AnswerSheet(assessment_id=assessment.id, name_on_paper=name_on_paper[:200], extracted=extracted)
    db.add(sheet)
    db.flush()
    folder = sheet_dir(sheet.id)
    try:
        folder.mkdir(parents=True, exist_ok=True)
        for i, page in enumerate(pages):
            name, h, w = None, 0, 0
            if page.image is not None:
                name = f"page-{i}.jpg"
                _save_jpeg(page.image, folder / name)
                h, w = page.image.shape[:2]
            sheet.pages.append(AnswerSheetPage(index=i, path=name, width=w, height=h))
        by_number = {q.order: q for q in assessment.questions}
        seqs: dict[int, int] = {}
        for c in sorted(crops, key=lambda c: (c.number, c.page, c.top)):
            q, image = by_number.get(c.number), pages[c.page].image
            if q is None or image is None or c.bottom <= c.top:
                continue
            seq = seqs[c.number] = seqs.get(c.number, -1) + 1
            if c.top == 0 and c.bottom >= image.shape[0]:
                name = sheet.pages[c.page].path
            else:
                name = f"q{c.number}-{seq}.jpg"
                _save_jpeg(image[c.top : c.bottom], folder / name)
            sheet.crops.append(SolutionCrop(
                question_id=q.id, page_index=c.page, seq=seq, top=c.top, bottom=c.bottom, path=name, method=c.method
            ))
        if student_id is not None:
            assign(db, sheet, student_id)
        db.commit()
    except Exception:
        db.rollback()
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return sheet


def assign(db: Session, sheet: AnswerSheet, student_id: int) -> int:
    """Gives the sheet to the student, replacing their earlier sheet and answers for this assessment."""
    older = db.scalars(
        select(AnswerSheet).where(
            AnswerSheet.assessment_id == sheet.assessment_id,
            AnswerSheet.student_id == student_id,
            AnswerSheet.id != sheet.id,
        )
    ).all()
    for old in older:
        db.delete(old)
    sheet.student_id = student_id
    question_ids = {q.id for q in sheet.assessment.questions}
    return replace_student_answers(db, student_id, question_ids, sheet.extracted or [])


def remove(db: Session, sheet: AnswerSheet) -> None:
    """Deletes the sheet with everything read from it: the student's answers and their analysis for this assessment."""
    if sheet.student_id is not None:
        question_ids = [q.id for q in sheet.assessment.questions]
        for model in (StudentAnswer, Diagnosis):
            db.execute(delete(model).where(model.student_id == sheet.student_id, model.question_id.in_(question_ids)))
    db.delete(sheet)


@event.listens_for(AnswerSheet, "after_delete")
def _forget_files(_mapper, _connection, target: AnswerSheet) -> None:
    session = inspect(target).session
    if session is not None:
        session.info.setdefault("removed_sheets", []).append(target.id)


# Files go only once the delete is committed, so a rolled-back delete keeps its pictures.
@event.listens_for(Session, "after_commit")
def _remove_files(session: Session) -> None:
    for sheet_id in session.info.pop("removed_sheets", []):
        shutil.rmtree(sheet_dir(sheet_id), ignore_errors=True)


@event.listens_for(Session, "after_soft_rollback")
def _keep_files(session: Session, _previous) -> None:
    session.info.pop("removed_sheets", None)
