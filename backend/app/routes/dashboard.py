from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..data.misconceptions import MISCONCEPTIONS
from ..database import get_db
from ..services.dashboard_service import build_dashboard
from .assessments import get_assessment_or_404

router = APIRouter(prefix="/api", tags=["dashboard"])


@router.get("/dashboard/{assessment_id}")
def dashboard(assessment_id: int, db: Session = Depends(get_db)):
    return build_dashboard(db, get_assessment_or_404(db, assessment_id))


@router.get("/misconceptions")
def misconceptions():
    return list(MISCONCEPTIONS.values())
