from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator


def _clip(limit: int):
    def clip(v):
        return "" if v is None else str(v).strip()[:limit]

    return clip


# Same limits as schemas.QuestionIn / AnswerIn
_QUESTION_TEXT_MAX, _CORRECT_ANSWER_MAX, _CONCEPT_MAX = 2000, 200, 200


class ExtractedQuestion(BaseModel):
    question_text: str = Field(min_length=1)
    correct_answer: str = ""
    # on_page: in the document · solved: by Gemini, teacher should check · unknown: Gemini solves it later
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

    _notes = field_validator("notes", mode="before")(_clip(1000))

