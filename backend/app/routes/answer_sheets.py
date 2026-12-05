from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import AnswerSheet, SolutionCrop
from ..schemas import AnswerSheetOut, SheetAssignIn, SheetPageOut, SheetSolutionOut, SolutionCropOut
from ..services import answer_sheets
from .assessments import get_assessment_or_404

router = APIRouter(prefix="/api", tags=["answer-sheets"])

_IMAGE_HEADERS = {"Cache-Control": "private, max-age=86400"}


def sheet_out(sheet: AnswerSheet) -> AnswerSheetOut:
    by_question: dict[int, list[SolutionCrop]] = {}
    for c in sheet.crops:
        by_question.setdefault(c.question_id, []).append(c)
    solutions = [
        SheetSolutionOut(
            question_id=q.id,
            label=f"Q{q.order}",
            crops=[
                SolutionCropOut(id=c.id, url=f"/api/solution-crops/{c.id}", page_index=c.page_index, method=c.method)
                for c in sorted(by_question[q.id], key=lambda c: c.seq)
            ],
        )
        for q in sheet.assessment.questions
        if q.id in by_question
    ]
    return AnswerSheetOut(
        id=sheet.id,
        student_id=sheet.student_id,
        name_on_paper=sheet.name_on_paper,
        answer_count=len(sheet.extracted or []),
        created_at=sheet.created_at,
        pages=[
            SheetPageOut(index=p.index, url=f"/api/answer-sheets/{sheet.id}/pages/{p.index}" if p.path else None)
            for p in sheet.pages
        ],
        solutions=solutions,
    )


def _sheet_or_404(db: Session, sheet_id: int) -> AnswerSheet:
    sheet = db.get(AnswerSheet, sheet_id)
    if sheet is None:
        raise HTTPException(404, "Answer sheet not found")
    return sheet


@router.get("/assessments/{assessment_id}/answer-sheets", response_model=list[AnswerSheetOut])
def list_sheets(assessment_id: int, db: Session = Depends(get_db)):
    get_assessment_or_404(db, assessment_id)
    sheets = db.scalars(
        select(AnswerSheet).where(AnswerSheet.assessment_id == assessment_id).order_by(AnswerSheet.id)
    ).all()
    return [sheet_out(s) for s in sheets]


@router.post("/answer-sheets/{sheet_id}/assign", response_model=AnswerSheetOut)
def assign_sheet(sheet_id: int, payload: SheetAssignIn, db: Session = Depends(get_db)):
    sheet = _sheet_or_404(db, sheet_id)
    if sheet.student_id is not None:
        raise HTTPException(409, "This paper already belongs to a student")
    if payload.student_id not in {s.id for s in sheet.assessment.school_class.students}:
        raise HTTPException(400, "This student is not in the assessment's class")
    answer_sheets.assign(db, sheet, payload.student_id)
    db.commit()
    return sheet_out(sheet)


@router.delete("/answer-sheets/{sheet_id}", status_code=204)
def delete_sheet(sheet_id: int, db: Session = Depends(get_db)):
    answer_sheets.remove(db, _sheet_or_404(db, sheet_id))
    db.commit()
    return Response(status_code=204)


@router.get("/answer-sheets/{sheet_id}/pages/{index}")
def page_image(sheet_id: int, index: int, db: Session = Depends(get_db)):
    sheet = _sheet_or_404(db, sheet_id)
    page = next((p for p in sheet.pages if p.index == index), None)
    path = answer_sheets.file_path(sheet.id, page.path) if page else None
    if path is None:
        raise HTTPException(404, "This page has no picture")
    return FileResponse(path, media_type="image/jpeg", headers=_IMAGE_HEADERS)


@router.get("/solution-crops/{crop_id}")
def crop_image(crop_id: int, db: Session = Depends(get_db)):
    crop = db.get(SolutionCrop, crop_id)
    path = answer_sheets.file_path(crop.sheet_id, crop.path) if crop else None
    if path is None:
        raise HTTPException(404, "Solution picture not found")
    return FileResponse(path, media_type="image/jpeg", headers=_IMAGE_HEADERS)
