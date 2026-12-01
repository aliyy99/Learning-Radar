"""API request/response schemas (Pydantic v2)."""

from datetime import datetime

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
    # Ready-made questions from the bank. If both this and custom_questions are left out, all bank questions are used.
    question_keys: list[str] | None = None
    # Teacher-written questions, added after the bank questions.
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
