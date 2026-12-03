from __future__ import annotations

import logging
import re
import unicodedata

from .contracts import QuestionsOutput, StudentPaperOutput
from .documents import DocumentContent, DocumentError
from .engines import JOB_LABELS, get_answer_reader, get_question_reader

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
    return out, reader.name


def extract_student_answers(
    content: DocumentContent, questions: list[dict], *, subject: str = "", topic: str = "", grade: int | None = None
) -> tuple[StudentPaperOutput, str | None]:
    """Correct answers are deliberately not given to the reader: it only transcribes."""
    reader = get_answer_reader()
    if reader is None:
        raise _not_ready("answer_reading")
    try:
        out = reader.read_answers(content, questions, subject=subject, topic=topic, grade=grade)
    except DocumentError:
        raise
    except Exception as exc:
        logger.exception("Answer reading failed (%s): %s", reader.name, exc)
        raise DocumentError("The answers could not be read from the paper. Try again.", 502) from None
    return out, reader.name


_TR = str.maketrans({"ı": "i", "İ": "i", "ş": "s", "Ş": "s", "ğ": "g", "Ğ": "g", "ç": "c", "Ç": "c",
                     "ö": "o", "Ö": "o", "ü": "u", "Ü": "u"})


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", (s or "").translate(_TR))
    s = "".join(ch for ch in s if not unicodedata.combining(ch)).casefold()
    return re.sub(r"[^a-z0-9 ]+", " ", s).strip()


def _tokens(s: str) -> list[str]:
    return _norm(s).split()


def _name_matches(roster_name: str, paper_name: str) -> bool:
    """"Ada Y." matches "Ada Yılmaz"; the first name must match in full, other parts may be initials."""
    r, p = _tokens(roster_name), _tokens(paper_name)
    if not r or not p:
        return False
    if r == p:
        return True
    if r[0] not in p:
        return False
    rest = list(p)
    rest.remove(r[0])
    for t in r[1:]:
        hit = next((x for x in rest if x.startswith(t) or t.startswith(x)), None)
        if hit is None:
            return False
        rest.remove(hit)
    return True


def match_student(students: list, name_on_paper: str, code_on_paper: str):
    code = re.sub(r"\s+", "", _norm(code_on_paper))
    if code:
        hits = [s for s in students if re.sub(r"\s+", "", _norm(s.student_code)) == code]
        if len(hits) == 1:
            return hits[0]
    if name_on_paper.strip():
        hits = [s for s in students if _name_matches(s.name, name_on_paper)]
        if len(hits) == 1:
            return hits[0]
    return None
