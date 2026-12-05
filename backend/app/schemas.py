from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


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


class QuestionIn(BaseModel):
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


# base64: 25 MB of file ≈ 34 MB of text
FileData = Annotated[str, Field(min_length=1, max_length=36_000_000)]


class UploadedFile(BaseModel):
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
    answer_source: str


class QuestionDocumentOut(BaseModel):
    questions: list[DocumentQuestionOut]
    notes: str = ""
    model: str | None = None


class AnswerDocumentIn(BaseModel):
    files: list[UploadedFile] = Field(min_length=1, max_length=10)
    # None: matched from the name/number on the paper
    student_id: int | None = None


class DocumentAnswerOut(BaseModel):
    question_id: int
    label: str
    answer: str
    reasoning: str


class AnswerDocumentOut(BaseModel):
    assessment_id: int
    sheet_id: int
    student_id: int | None
    student_detected: bool = False
    name_on_paper: str = ""
    answers: list[DocumentAnswerOut]
    notes: list[str] = []
    model: str | None = None


class SheetPageOut(BaseModel):
    index: int
    url: str | None


class SolutionCropOut(BaseModel):
    id: int
    url: str
    page_index: int
    # ocr | model: the solution's own area; page: the area was not found, so the whole page; single: one-question assessment
    method: str


class SheetSolutionOut(BaseModel):
    question_id: int
    label: str
    crops: list[SolutionCropOut]


class AnswerSheetOut(BaseModel):
    id: int
    student_id: int | None
    name_on_paper: str
    answer_count: int
    created_at: datetime
    pages: list[SheetPageOut]
    solutions: list[SheetSolutionOut]


class SheetAssignIn(BaseModel):
    student_id: int


class StudentImportIn(BaseModel):
    class_id: int
    files: list[UploadedFile] = Field(min_length=1, max_length=10)


class ImportedStudentOut(BaseModel):
    name: str
    student_code: str
    code_generated: bool = False
    exists: bool = False


class StudentImportOut(BaseModel):
    students: list[ImportedStudentOut]
    notes: list[str] = []


class StudentDraft(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    student_code: str = Field(min_length=1, max_length=20)


class StudentBulkIn(BaseModel):
    class_id: int
    students: list[StudentDraft] = Field(min_length=1, max_length=500)


class StudentBulkOut(BaseModel):
    created: int
    skipped: list[str] = []
