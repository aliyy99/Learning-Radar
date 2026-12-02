"""API request/response schemas (Pydantic v2)."""

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# --- Class / student ---
class ClassCreate(BaseModel):
    name: str = Field(min_length=1, max_length=50)
    grade: int = Field(ge=1, le=12)


class ClassOut(ORM):
    id: int
    name: str
    grade: int
    created_at: datetime
    student_count: int = 0


class StudentCreate(BaseModel):
    class_id: int
    name: str = Field(min_length=1, max_length=100)
    student_code: str = Field(min_length=1, max_length=20)


class StudentOut(ORM):
    id: int
    class_id: int
    name: str
    student_code: str


# --- Assessment ---
class CustomQuestionIn(BaseModel):
    """A question written by the teacher; the LLM analyzes its answers like any other question."""

    question_text: str = Field(min_length=1, max_length=2000)
    correct_answer: str = Field(min_length=1, max_length=200)
    concept: str = Field(default="", max_length=200)


class AssessmentCreate(BaseModel):
    class_id: int
    title: str | None = Field(default=None, max_length=200)
    subject: str = Field(default="Mathematics", min_length=1, max_length=100)
    topic: str = Field(default="Fractions", min_length=1, max_length=100)
    learning_objective: str = Field(min_length=1)
    # Ready-made questions from the bank (used only by the demo scenario; the teacher's form sends none).
    question_keys: list[str] | None = None
    # Teacher-written questions (typed or read from a photo), added after any bank questions.
    custom_questions: list[CustomQuestionIn] = Field(default_factory=list, max_length=50)


class QuestionOut(ORM):
    id: int
    order: int
    bank_key: str
    question_text: str
    correct_answer: str
    concept: str
    label: str = ""


class AssessmentOut(ORM):
    id: int
    class_id: int
    class_name: str = ""
    title: str
    subject: str
    topic: str
    learning_objective: str
    created_at: datetime
    questions: list[QuestionOut] = []
    answer_count: int = 0
    diagnosis_count: int = 0


# --- Answers ---
class AnswerIn(BaseModel):
    student_id: int
    question_id: int
    answer: str = Field(default="", max_length=500)
    reasoning: str | None = Field(default=None, max_length=2000)


class BulkAnswersIn(BaseModel):
    assessment_id: int
    answers: list[AnswerIn]


class AnswerOut(ORM):
    id: int
    student_id: int
    question_id: int
    answer: str
    reasoning: str | None
    is_correct: bool


class BulkAnswersOut(BaseModel):
    assessment_id: int
    saved: int
    removed: int


# --- Diagnosis ---
class DiagnosisOut(ORM):
    id: int
    student_id: int
    student_name: str = ""
    student_code: str = ""
    question_id: int
    question_label: str = ""
    question_text: str = ""
    correct_answer: str = ""
    student_answer: str = ""
    reasoning: str | None = None
    is_correct: bool = False
    misconception_code: str | None
    misconception_name: str = ""
    evidence: str
    explanation: str
    confidence: float | None
    status: str
    recommendation: str
    source: str
    created_at: datetime


# --- Photo import (reading worksheets with AI) ---
# Photos are sent as base64 strings (a data: URL prefix is accepted); ~8 MB of image ≈ 11 MB of base64.
PhotoData = Annotated[str, Field(min_length=1, max_length=12_000_000)]


class QuestionPhotoIn(BaseModel):
    images: list[PhotoData] = Field(min_length=1, max_length=6)
    subject: str = Field(default="", max_length=100)
    topic: str = Field(default="", max_length=100)
    grade: int | None = Field(default=None, ge=1, le=12)


class PhotoQuestionOut(BaseModel):
    question_text: str
    correct_answer: str
    concept: str
    # on_page = read from the photo; solved = worked out by AI (check it); unknown = fill it in
    answer_source: str


class QuestionPhotoOut(BaseModel):
    questions: list[PhotoQuestionOut]
    notes: str = ""
    model: str | None = None


class AnswerPhotoIn(BaseModel):
    images: list[PhotoData] = Field(min_length=1, max_length=6)
    # Whose paper this is. If omitted, the name/number written on the paper is matched to the class roster.
    student_id: int | None = None


class PhotoAnswerOut(BaseModel):
    question_id: int
    label: str
    answer: str
    reasoning: str


class AnswerPhotoOut(BaseModel):
    assessment_id: int
    # None when the student was not given and could not be recognized from the paper — the teacher picks one.
    student_id: int | None
    student_detected: bool = False
    name_on_paper: str = ""
    answers: list[PhotoAnswerOut]
    notes: list[str] = []
    model: str | None = None
