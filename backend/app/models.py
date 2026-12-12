from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base


def _now() -> datetime:
    return datetime.now(timezone.utc)


class SchoolClass(Base):
    __tablename__ = "classes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(50))
    grade: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    students: Mapped[list["Student"]] = relationship(
        back_populates="school_class", cascade="all, delete-orphan", order_by="Student.student_code"
    )
    assessments: Mapped[list["Assessment"]] = relationship(
        back_populates="school_class", cascade="all, delete-orphan"
    )


class Student(Base):
    __tablename__ = "students"
    __table_args__ = (UniqueConstraint("class_id", "student_code"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    class_id: Mapped[int] = mapped_column(ForeignKey("classes.id"))
    name: Mapped[str] = mapped_column(String(100))
    student_code: Mapped[str] = mapped_column(String(20))

    school_class: Mapped[SchoolClass] = relationship(back_populates="students")
    answers: Mapped[list["StudentAnswer"]] = relationship(
        back_populates="student", cascade="all, delete-orphan"
    )
    diagnoses: Mapped[list["Diagnosis"]] = relationship(
        back_populates="student", cascade="all, delete-orphan"
    )
    answer_sheets: Mapped[list["AnswerSheet"]] = relationship(
        back_populates="student", cascade="all, delete-orphan"
    )


class Assessment(Base):
    __tablename__ = "assessments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    class_id: Mapped[int] = mapped_column(ForeignKey("classes.id"))
    title: Mapped[str] = mapped_column(String(200))
    subject: Mapped[str] = mapped_column(String(100))
    topic: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    school_class: Mapped[SchoolClass] = relationship(back_populates="assessments")
    questions: Mapped[list["Question"]] = relationship(
        back_populates="assessment", cascade="all, delete-orphan", order_by="Question.order"
    )
    categories: Mapped[list["ErrorCategory"]] = relationship(
        back_populates="assessment", cascade="all, delete-orphan", order_by="ErrorCategory.id"
    )
    answer_sheets: Mapped[list["AnswerSheet"]] = relationship(
        back_populates="assessment", cascade="all, delete-orphan"
    )


class Question(Base):
    __tablename__ = "questions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    assessment_id: Mapped[int] = mapped_column(ForeignKey("assessments.id"))
    order: Mapped[int] = mapped_column(Integer, default=0)
    question_text: Mapped[str] = mapped_column(Text)
    correct_answer: Mapped[str] = mapped_column(String(200))
    concept: Mapped[str] = mapped_column(String(200), default="")

    assessment: Mapped[Assessment] = relationship(back_populates="questions")
    answers: Mapped[list["StudentAnswer"]] = relationship(
        back_populates="question", cascade="all, delete-orphan"
    )
    diagnoses: Mapped[list["Diagnosis"]] = relationship(
        back_populates="question", cascade="all, delete-orphan"
    )
    crops: Mapped[list["SolutionCrop"]] = relationship(
        back_populates="question", cascade="all, delete-orphan"
    )


class StudentAnswer(Base):
    __tablename__ = "student_answers"
    __table_args__ = (UniqueConstraint("student_id", "question_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id"))
    question_id: Mapped[int] = mapped_column(ForeignKey("questions.id"))
    answer: Mapped[str] = mapped_column(Text, default="")
    reasoning: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_correct: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    student: Mapped[Student] = relationship(back_populates="answers")
    question: Mapped[Question] = relationship(back_populates="answers")


class AnswerSheet(Base):
    __tablename__ = "answer_sheets"
    # Ids name the folder and the image URLs, so they must never be reused after a delete.
    __table_args__ = {"sqlite_autoincrement": True}

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    assessment_id: Mapped[int] = mapped_column(ForeignKey("assessments.id"))
    student_id: Mapped[int | None] = mapped_column(ForeignKey("students.id"), nullable=True)
    name_on_paper: Mapped[str] = mapped_column(String(200), default="")
    # [{question_id, answer, reasoning}] as read, written to student_answers once the student is known
    extracted: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    assessment: Mapped[Assessment] = relationship(back_populates="answer_sheets")
    student: Mapped[Student | None] = relationship(back_populates="answer_sheets")
    pages: Mapped[list["AnswerSheetPage"]] = relationship(
        back_populates="sheet", cascade="all, delete-orphan", order_by="AnswerSheetPage.index"
    )
    crops: Mapped[list["SolutionCrop"]] = relationship(
        back_populates="sheet", cascade="all, delete-orphan", order_by="SolutionCrop.seq"
    )


class AnswerSheetPage(Base):
    __tablename__ = "answer_sheet_pages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    sheet_id: Mapped[int] = mapped_column(ForeignKey("answer_sheets.id"))
    index: Mapped[int] = mapped_column(Integer)
    path: Mapped[str | None] = mapped_column(String(100), nullable=True)  # None: the page had no picture (e.g. Word)
    width: Mapped[int] = mapped_column(Integer, default=0)
    height: Mapped[int] = mapped_column(Integer, default=0)

    sheet: Mapped[AnswerSheet] = relationship(back_populates="pages")


class SolutionCrop(Base):
    __tablename__ = "solution_crops"
    __table_args__ = {"sqlite_autoincrement": True}

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    sheet_id: Mapped[int] = mapped_column(ForeignKey("answer_sheets.id"))
    question_id: Mapped[int] = mapped_column(ForeignKey("questions.id"))
    page_index: Mapped[int] = mapped_column(Integer)
    seq: Mapped[int] = mapped_column(Integer, default=0)
    top: Mapped[int] = mapped_column(Integer)
    bottom: Mapped[int] = mapped_column(Integer)
    path: Mapped[str] = mapped_column(String(100))
    method: Mapped[str] = mapped_column(String(10))

    sheet: Mapped[AnswerSheet] = relationship(back_populates="crops")
    question: Mapped[Question] = relationship(back_populates="crops")


class Diagnosis(Base):
    __tablename__ = "diagnoses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    student_id: Mapped[int] = mapped_column(ForeignKey("students.id"))
    question_id: Mapped[int] = mapped_column(ForeignKey("questions.id"))
    misconception_code: Mapped[str | None] = mapped_column(String(10), nullable=True)
    evidence: Mapped[str] = mapped_column(Text, default="")
    explanation: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(30))
    recommendation: Mapped[str] = mapped_column(Text, default="")
    # analyzed | blank | failed | llm (results of the removed cloud LLM)
    source: Mapped[str] = mapped_column(String(10), default="analyzed")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    student: Mapped[Student] = relationship(back_populates="diagnoses")
    question: Mapped[Question] = relationship(back_populates="diagnoses")


class ErrorCategory(Base):
    __tablename__ = "error_categories"
    __table_args__ = (UniqueConstraint("assessment_id", "code"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    assessment_id: Mapped[int] = mapped_column(ForeignKey("assessments.id"))
    code: Mapped[str] = mapped_column(String(10))
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    kind: Mapped[str] = mapped_column(String(20), default="misconception")  # misconception | slip
    # {title, method, duration_minutes, materials[], steps[], followup_questions[{question, answer, error_answer}]}
    activity: Mapped[dict] = mapped_column(JSON, default=dict)

    assessment: Mapped[Assessment] = relationship(back_populates="categories")
