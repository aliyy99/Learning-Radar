from __future__ import annotations

from typing import Protocol

from . import gemini
from .contracts import QuestionsOutput
from .documents import DocumentContent


class QuestionReader(Protocol):
    name: str

    def read_questions(
        self, content: DocumentContent, *, subject: str, topic: str, grade: int | None
    ) -> QuestionsOutput: ...


def get_question_reader() -> QuestionReader | None:
    from .question_reader import RuleQuestionReader

    return RuleQuestionReader()


JOB_LABELS = {
    "question_reading": "Reading questions from documents",
    "answer_solving": "Finding the correct answers of the questions",
    "answer_analysis": "Checking the answers and finding the mistakes",
    "mistake_grouping": "Naming and grouping the kinds of mistakes",
}


def engine_status() -> dict[str, dict]:
    reader = get_question_reader()
    model = gemini.models()[0] if gemini.enabled() and gemini.models() else None
    engines = {"question_reading": getattr(reader, "name", None)} | {
        job: model for job in ("answer_solving", "answer_analysis", "mistake_grouping")
    }
    return {job: {"ready": name is not None, "engine": name, "label": JOB_LABELS[job]} for job, name in engines.items()}
