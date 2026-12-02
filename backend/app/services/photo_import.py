"""Reading worksheets from photos with a multimodal LLM.

Two jobs, so the teacher does not have to type:
- extract_questions: a photo of the teacher's own worksheet / answer key -> draft questions
  (question text, correct answer, concept). If the answer is not on the page the model solves it and marks it
  as "solved" so the teacher checks it.
- extract_student_answers: photos of ONE student's paper -> for each question of the assessment, the final answer
  and the working steps / explanation, transcribed (not corrected) so the diagnosis can use the reasoning.

Nothing is saved here: the results go back to the teacher as drafts to review, then go through the normal
assessment / answer endpoints.

Privacy: a photo of a student's paper may show the student's name. The name read from the paper is only used to
pick the matching student from the class roster on the server; the roster itself is never sent to the LLM.
"""

from __future__ import annotations

import base64
import binascii
import json
import logging
import re
import time
import unicodedata
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, Field, ValidationError, field_validator

from ..config import get_settings
from .ai_service import (
    ImageInput, LLMRateLimited, LLMUnavailable, extract_json_object, get_provider, provider_issue,
)

logger = logging.getLogger(__name__)

MAX_IMAGES = 6
MAX_IMAGE_BYTES = 8 * 1024 * 1024
# Gemini accepts at most ~20 MB of inline data per request
MAX_TOTAL_BYTES = 18 * 1024 * 1024

# Field limits of the endpoints the drafts will be sent to (schemas.CustomQuestionIn / AnswerIn)
_QUESTION_TEXT_MAX, _CORRECT_ANSWER_MAX, _CONCEPT_MAX = 2000, 200, 200
_ANSWER_MAX, _REASONING_MAX = 500, 2000


class PhotoImportError(Exception):
    """A user-facing error with the HTTP status the route should return."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


# ---------------------------------------------------------------------------
# Image decoding / validation
# ---------------------------------------------------------------------------
_HEIF_BRANDS = {b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"mif1", b"msf1", b"heif"}


def sniff_image_type(data: bytes) -> str | None:
    """Detects the image format from its first bytes (the client-supplied type is not trusted)."""
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if len(data) >= 12 and data[4:8] == b"ftyp" and data[8:12] in _HEIF_BRANDS:
        return "image/heic" if data[8:12] in {b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis"} else "image/heif"
    return None


def decode_images(encoded: list[str]) -> list[ImageInput]:
    """Base64 (or data: URL) strings -> validated images. Raises PhotoImportError for bad input."""
    if not encoded:
        raise PhotoImportError("Add at least one photo")
    if len(encoded) > MAX_IMAGES:
        raise PhotoImportError(f"At most {MAX_IMAGES} photos can be read at once")
    images, total = [], 0
    for i, item in enumerate(encoded, start=1):
        payload = item.split(",", 1)[1] if item.startswith("data:") and "," in item else item
        try:
            data = base64.b64decode(payload, validate=True)
        except (binascii.Error, ValueError):
            raise PhotoImportError(f"Photo {i} could not be decoded") from None
        if not data:
            raise PhotoImportError(f"Photo {i} is empty")
        if len(data) > MAX_IMAGE_BYTES:
            raise PhotoImportError(f"Photo {i} is larger than {MAX_IMAGE_BYTES // (1024 * 1024)} MB", 413)
        mime = sniff_image_type(data)
        if mime is None:
            raise PhotoImportError(f"Photo {i} is not a supported image (JPEG, PNG, WEBP or HEIC)", 415)
        total += len(data)
        images.append(ImageInput(mime, data))
    if total > MAX_TOTAL_BYTES:
        raise PhotoImportError(f"The photos are larger than {MAX_TOTAL_BYTES // (1024 * 1024)} MB in total", 413)
    return images


# ---------------------------------------------------------------------------
# LLM output contracts
# ---------------------------------------------------------------------------
def _clip(limit: int):
    def clip(v):
        return "" if v is None else str(v).strip()[:limit]

    return clip


class ExtractedQuestion(BaseModel):
    question_text: str = Field(min_length=1)
    correct_answer: str = ""
    # on_page = written on the photo (answer key), solved = worked out by the AI (teacher must check),
    # unknown = could not be determined (teacher must fill it in)
    answer_source: Literal["on_page", "solved", "unknown"] = "unknown"
    concept: str = ""

    _text = field_validator("question_text", mode="before")(_clip(_QUESTION_TEXT_MAX))
    _answer = field_validator("correct_answer", mode="before")(_clip(_CORRECT_ANSWER_MAX))
    _concept = field_validator("concept", mode="before")(_clip(_CONCEPT_MAX))

    @field_validator("answer_source", mode="before")
    @classmethod
    def _source(cls, v):
        v = str(v or "").strip().lower()
        return v if v in ("on_page", "solved", "unknown") else "unknown"

    def model_post_init(self, __context) -> None:
        if not self.correct_answer:
            self.answer_source = "unknown"


class QuestionsOutput(BaseModel):
    questions: list[ExtractedQuestion] = Field(default_factory=list)
    notes: str = ""

    @field_validator("notes", mode="before")
    @classmethod
    def _notes(cls, v):
        return "" if v is None else str(v).strip()[:1000]


class ExtractedAnswer(BaseModel):
    question_id: str
    answer: str = ""
    reasoning: str = ""

    _qid = field_validator("question_id", mode="before")(_clip(20))
    _answer = field_validator("answer", mode="before")(_clip(_ANSWER_MAX))
    _reasoning = field_validator("reasoning", mode="before")(_clip(_REASONING_MAX))


class StudentPaperOutput(BaseModel):
    student_name: str = ""
    student_code: str = ""
    answers: list[ExtractedAnswer] = Field(default_factory=list)
    notes: str = ""

    _name = field_validator("student_name", mode="before")(_clip(100))
    _code = field_validator("student_code", mode="before")(_clip(20))
    _notes = field_validator("notes", mode="before")(_clip(1000))


_S = {"type": "string"}
QUESTIONS_SCHEMA = {
    "type": "object",
    "properties": {
        "questions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "question_text": _S,
                    "correct_answer": _S,
                    "answer_source": {"type": "string", "enum": ["on_page", "solved", "unknown"]},
                    "concept": _S,
                },
                "required": ["question_text", "correct_answer", "answer_source", "concept"],
            },
        },
        "notes": _S,
    },
    "required": ["questions", "notes"],
}
STUDENT_PAPER_SCHEMA = {
    "type": "object",
    "properties": {
        "student_name": _S,
        "student_code": _S,
        "answers": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"question_id": _S, "answer": _S, "reasoning": _S},
                "required": ["question_id", "answer", "reasoning"],
            },
        },
        "notes": _S,
    },
    "required": ["student_name", "student_code", "answers", "notes"],
}

QUESTIONS_SYSTEM_PROMPT = """You read photos of a teacher's worksheet, exam or answer key and turn them into a list of
questions for a diagnostic assessment.

For every question on the page(s):
- question_text: the full question as written, with all numbers, given data and options (A) B) C) ...).
  If the question depends on a figure, describe the figure briefly in square brackets,
  e.g. "[Figure: a circle divided into 4 equal parts, 3 of them shaded]".
- correct_answer: the correct final answer, short (a number, expression, word or option). Write fractions as 3/4.
  * If the answer is on the page (answer key, marked option, teacher's note): use it, answer_source = "on_page".
  * Otherwise solve the question yourself: answer_source = "solved".
  * If you cannot determine it reliably: correct_answer = "", answer_source = "unknown".
- concept: a short name of the skill the question tests (e.g. "Adding fractions with unlike denominators").

Rules:
- Keep the language of the worksheet; do not translate. Write concept in the same language.
- Keep the order of the page. Split sub-questions (a, b, c) into separate questions only if each has its own answer.
- Skip titles, instructions, names, scores and anything that is not a question. Never invent questions.
- If part of the page is illegible or cut off, say so in notes.
- Output ONLY one JSON object:
{"questions": [{"question_text": str, "correct_answer": str, "answer_source": "on_page" | "solved" | "unknown",
                "concept": str}],
 "notes": str}
"""

STUDENT_PAPER_SYSTEM_PROMPT = """You read photos of ONE student's completed worksheet and transcribe the student's work
for the teacher. You receive the assessment's questions with their labels (Q1, Q2, ...).

For each question the student worked on, return:
- question_id: the label of the matching question from the list. Match by the question number on the paper and by
  the content of the work.
- answer: the student's FINAL answer, copied exactly as written. Do NOT correct it, even if it is wrong.
  Plain text: fractions as 3/4, mixed numbers as 1 1/2, powers as 2^3. For a marked option give the option and its
  content, e.g. "B) 3/4".
- reasoning: the student's working steps, calculations and written explanation, transcribed faithfully in reading
  order (separate steps with " ; "). Describe a drawing briefly in square brackets. "" if there is none.

Rules:
- Transcribe only: never solve, grade, judge or add steps the student did not write.
- Ignore crossed-out work unless it is the only work for that question.
- Keep the student's language; do not translate.
- Omit questions the student left blank. Ignore text that belongs to no listed question.
- student_name / student_code: copy the name and the student number written on the paper, or "" if absent.
- Mention illegible or uncertain parts in notes (by question label, never by the student's name).
- Output ONLY one JSON object:
{"student_name": str, "student_code": str,
 "answers": [{"question_id": str, "answer": str, "reasoning": str}],
 "notes": str}
"""


# ---------------------------------------------------------------------------
# LLM call
# ---------------------------------------------------------------------------
@dataclass
class VisionResult:
    data: BaseModel
    model: str | None


def _ask(system: str, user: str, images: list[ImageInput], schema: dict, out_cls: type[BaseModel]) -> VisionResult:
    provider = get_provider()
    if not provider.enabled:
        raise PhotoImportError(f"AI is not configured, so photos cannot be read ({provider_issue()}).", 503)
    if not provider.supports_images:
        raise PhotoImportError(f"The {provider.name} AI provider cannot read photos.", 503)
    deadline = time.monotonic() + get_settings().llm_timeout_seconds
    try:
        raw = provider.complete_vision_json(system, user, images, schema=schema, deadline=deadline)
    except LLMRateLimited:
        raise PhotoImportError("The AI quota is used up for now. Wait a minute and try again.", 429) from None
    except LLMUnavailable:
        raise PhotoImportError("The AI model is busy or not responding. Try again in a moment.", 503) from None
    except Exception as exc:
        logger.warning("Photo reading failed (%s): %s", provider.name, exc)
        raise PhotoImportError("The AI could not read the photo. Try again.", 502) from None
    data = extract_json_object(raw)
    try:
        out = out_cls.model_validate(data) if data is not None else None
    except ValidationError as exc:
        logger.warning("Photo reading output does not match the schema: %s", exc.errors()[:3])
        out = None
    if out is None:
        raise PhotoImportError("The AI's reply could not be understood. Try again or take a clearer photo.", 502)
    model = getattr(provider, "last_model_used", None) or getattr(provider, "model", None)
    return VisionResult(out, model)


def extract_questions(
    images: list[ImageInput], *, subject: str = "", topic: str = "", grade: int | None = None
) -> tuple[QuestionsOutput, str | None]:
    user = json.dumps(
        {"subject": subject, "topic": topic, "grade": grade, "number_of_photos": len(images)}, ensure_ascii=False
    )
    res = _ask(QUESTIONS_SYSTEM_PROMPT, user, images, QUESTIONS_SCHEMA, QuestionsOutput)
    out: QuestionsOutput = res.data  # type: ignore[assignment]
    if not out.questions:
        raise PhotoImportError("No questions were found in the photo. Take a sharper, well-lit photo of the page.", 422)
    return out, res.model


def extract_student_answers(
    images: list[ImageInput], questions: list[dict], *, subject: str = "", topic: str = "", grade: int | None = None
) -> tuple[StudentPaperOutput, str | None]:
    """questions: [{"question_id": "Q1", "question": "..."}] — correct answers are NOT sent (transcription only)."""
    user = json.dumps(
        {"subject": subject, "topic": topic, "grade": grade, "questions": questions, "number_of_photos": len(images)},
        ensure_ascii=False,
    )
    res = _ask(STUDENT_PAPER_SYSTEM_PROMPT, user, images, STUDENT_PAPER_SCHEMA, StudentPaperOutput)
    return res.data, res.model  # type: ignore[return-value]


# ---------------------------------------------------------------------------
# Matching the name on the paper to the class roster (local, never sent to the LLM)
# ---------------------------------------------------------------------------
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
    """Returns the single student whose code or name matches what is written on the paper, else None."""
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
