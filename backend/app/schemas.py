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


class ClassUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=50)
    grade: int | None = Field(default=None, ge=1, le=12)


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


class StudentUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    student_code: str | None = Field(default=None, min_length=1, max_length=20)


class StudentOut(ORM):
    id: int
    class_id: int
    name: str
    student_code: str


# --- Assessment ---
class QuestionIn(BaseModel):
    """A question of the assessment, read by the AI from the teacher's worksheet (photo, PDF, Word, ...)."""

    question_text: str = Field(min_length=1, max_length=2000)
    correct_answer: str = Field(min_length=1, max_length=200)
    concept: str = Field(default="", max_length=200)


class AssessmentCreate(BaseModel):
    class_id: int
    subject: str = Field(min_length=1, max_length=100)
    topic: str = Field(min_length=1, max_length=100)
    questions: list[QuestionIn] = Field(default_factory=list, max_length=50)


class QuestionOut(ORM):
    id: int
    order: int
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


# --- Document import (reading worksheets with AI) ---
# Files are sent as base64 strings (a data: URL prefix is accepted); 25 MB of file ≈ 34 MB of base64.
FileData = Annotated[str, Field(min_length=1, max_length=36_000_000)]


class UploadedFile(BaseModel):
    """Any document: photo, scan, PDF, Word, ... The type is detected on the server from the content."""

    name: str = Field(default="", max_length=255)
    data: FileData


class QuestionDocumentIn(BaseModel):
    files: list[UploadedFile] = Field(min_length=1, max_length=10)
    subject: str = Field(default="", max_length=100)
    topic: str = Field(default="", max_length=100)
    grade: int | None = Field(default=None, ge=1, le=12)


class DocumentQuestionOut(BaseModel):
    question_text: str
    correct_answer: str
    concept: str
    # on_page = read from the document; solved = worked out by AI (check it); unknown = fill it in
    answer_source: str


class QuestionDocumentOut(BaseModel):
    questions: list[DocumentQuestionOut]
    notes: str = ""
    model: str | None = None


class AnswerDocumentIn(BaseModel):
    files: list[UploadedFile] = Field(min_length=1, max_length=10)
    # Whose paper this is. If omitted, the name/number written on the paper is matched to the class roster.
    student_id: int | None = None


class DocumentAnswerOut(BaseModel):
    question_id: int
    label: str
    answer: str
    reasoning: str


class AnswerDocumentOut(BaseModel):
    assessment_id: int
    # None when the student was not given and could not be recognized from the paper — the teacher picks one.
    student_id: int | None
    student_detected: bool = False
    name_on_paper: str = ""
    answers: list[DocumentAnswerOut]
    notes: list[str] = []
    model: str | None = None
