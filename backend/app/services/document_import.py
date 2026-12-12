from __future__ import annotations

import logging

from . import answer_solver, gemini
from .contracts import QuestionsOutput
from .documents import DocumentContent, DocumentError
from .engines import JOB_LABELS, get_question_reader

logger = logging.getLogger(__name__)


def _not_ready(job: str) -> DocumentError:
    return DocumentError(f"{JOB_LABELS[job]} is not set up yet — this part of Learning Radar is being rebuilt.", 503)


def extract_questions(
    content: DocumentContent, *, subject: str = "", topic: str = "", grade: int | None = None
) -> tuple[QuestionsOutput, str | None]:
    reader = get_question_reader()
    if reader is None:
        raise _not_ready("question_reading")
    try:
        out = reader.read_questions(content, subject=subject, topic=topic, grade=grade)
    except DocumentError:
        raise
    except Exception as exc:
        logger.exception("Question reading failed (%s): %s", reader.name, exc)
        raise DocumentError("The questions could not be read from the document. Try again.", 502) from None
    if not out.questions:
        raise DocumentError("No questions were found in the document. Check the file, or upload a sharper scan.", 422)
    _solve_missing(out, subject=subject, topic=topic, grade=grade)
    return out, reader.name


def _solve_missing(out: QuestionsOutput, *, subject: str, topic: str, grade: int | None) -> None:
    missing = [q for q in out.questions if not q.correct_answer]
    if not missing:
        return
    try:
        answers, _ = answer_solver.solve([q.question_text for q in missing], subject=subject, topic=topic, grade=grade)
    except gemini.GeminiError as exc:
        logger.warning("Gemini could not solve the questions: %s", exc)
        out.notes = f"{out.notes} Gemini could not find the answers now; it tries again when the analysis runs.".strip()
        return
    for q, answer in zip(missing, answers):
        if answer:
            q.correct_answer, q.answer_source = answer, "solved"
