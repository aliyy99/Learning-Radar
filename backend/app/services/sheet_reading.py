"""Reads each solution cut out of the students' papers into the answers the analysis checks."""

from __future__ import annotations

import logging
from collections.abc import Callable

from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import AnswerSheet, Assessment
from . import answer_sheets, handwriting, ocr
from .answer_store import replace_student_answers
from .worksheet_text import ANSWER_LINE, squash

logger = logging.getLogger(__name__)


def unread(assessment: Assessment) -> list[AnswerSheet]:
    """Papers given to a student whose solutions were not read yet (a new paper starts unread)."""
    return [s for s in assessment.answer_sheets if s.student_id is not None and not s.extracted and s.crops]


def solution_count(sheet: AnswerSheet) -> int:
    return len({c.question_id for c in sheet.crops})


def _read_crop(sheet_id: int, name: str, notes: list[str]) -> str:
    path = answer_sheets.file_path(sheet_id, name)
    if path is None:
        return ""
    text, confidence, upright = ocr.read(path.read_bytes())
    if confidence < get_settings().handwriting_fallback_confidence and handwriting.enabled():
        written = handwriting.transcribe(upright)
        if written is None:
            note = "The handwriting model (Ollama) is not running, so hard-to-read solutions were read with OCR only."
            if note not in notes:
                notes.append(note)
        elif written:
            text = written
    return text


def _last_answer(work: str) -> str:
    """A first guess at the answer, shown until the analysis reads the final answer from the work."""
    lines = [squash(x) for x in work.splitlines() if x.strip()]
    for line in reversed(lines):
        if m := ANSWER_LINE.match(line):
            return m.group(1)
    return lines[-1] if lines else ""


def read_sheet(db: Session, sheet: AnswerSheet, notes: list[str], tick: Callable[[], None]) -> None:
    questions = {q.id: q for q in sheet.assessment.questions}
    by_question: dict[int, list] = {}
    for c in sorted(sheet.crops, key=lambda c: c.seq):
        by_question.setdefault(c.question_id, []).append(c)
    items = []
    for qid, crops in by_question.items():
        q = questions.get(qid)
        if q is None:
            continue
        work = "\n".join(t for t in (_read_crop(sheet.id, c.path, notes) for c in crops) if t.strip())
        items.append({"question_id": qid, "answer": _last_answer(work)[:500], "reasoning": work})
        tick()
    sheet.extracted = items
    replace_student_answers(db, sheet.student_id, set(questions), items)
