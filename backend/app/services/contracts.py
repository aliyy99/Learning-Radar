from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, Field, field_validator


def _clip(limit: int):
    def clip(v):
        return "" if v is None else str(v).strip()[:limit]

    return clip


def _str_list(v):
    if v is None:
        return []
    if isinstance(v, str):
        return [v] if v.strip() else []
    return [str(x).strip() for x in v if str(x).strip()]


# Same limits as schemas.QuestionIn / AnswerIn
_QUESTION_TEXT_MAX, _CORRECT_ANSWER_MAX, _CONCEPT_MAX = 2000, 200, 200
_ANSWER_MAX, _REASONING_MAX = 500, 2000


class ExtractedQuestion(BaseModel):
    question_text: str = Field(min_length=1)
    correct_answer: str = ""
    # on_page: in the document · solved: worked out, teacher must check · unknown: teacher fills it in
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


# Never "confirmed_pattern": diagnosis_engine assigns it when a category recurs across questions.
AnswerStatus = Literal["likely_misconception", "needs_followup", "no_issue_detected", "unknown"]


@dataclass
class AnswerItem:
    student_id: str  # anonymous reference like "A07", never the student's name or code
    answer: str
    reasoning: str = ""


@dataclass
class QuestionAnalysisRequest:
    question_id: str
    question_text: str
    correct_answer: str
    answers: list[AnswerItem]
    concept: str = ""
    subject: str = ""
    topic: str = ""
    grade: int | None = None
    existing_categories: list[dict] = field(default_factory=list)
    next_category_code: str = "C1"


class NewCategory(BaseModel):
    code: str = Field(min_length=1)
    name: str = Field(min_length=1)
    description: str = Field(min_length=1)
    activity_title: str = Field(min_length=1)
    method: str = ""
    duration_minutes: int = Field(default=15, ge=1, le=180)
    materials: list[str] = Field(default_factory=list)
    steps: list[str] = Field(min_length=1)
    followup_questions: list[str] = Field(default_factory=list)

    _lists = field_validator("materials", "steps", "followup_questions", mode="before")(_str_list)


class AnswerVerdict(BaseModel):
    student_id: str
    is_correct: bool
    status: AnswerStatus
    category_code: str | None = None
    evidence: str = Field(min_length=1)
    explanation: str = Field(min_length=1)
    confidence: float = Field(ge=0.0, le=1.0)
    recommended_intervention: str = ""

    @field_validator("category_code", mode="before")
    @classmethod
    def _empty_code_to_none(cls, v):
        if v is None:
            return None
        v = str(v).strip()
        return None if v.lower() in ("", "null", "none") else v


class QuestionAnalysis(BaseModel):
    question_id: str = ""
    new_categories: list[NewCategory] = Field(default_factory=list)
    diagnoses: list[AnswerVerdict] = Field(min_length=1)
