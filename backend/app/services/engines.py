"""Engine slots for the three jobs; a job is unavailable while its get_* function returns None."""

from __future__ import annotations

from typing import Protocol

from .contracts import QuestionAnalysis, QuestionAnalysisRequest, QuestionsOutput, StudentPaperOutput
from .documents import DocumentContent


class QuestionReader(Protocol):
    name: str

    def read_questions(
        self, content: DocumentContent, *, subject: str, topic: str, grade: int | None
    ) -> QuestionsOutput: ...


class AnswerReader(Protocol):
    name: str

    def read_answers(
        self, content: DocumentContent, questions: list[dict], *, subject: str, topic: str, grade: int | None
    ) -> StudentPaperOutput:
        ...


class AnswerAnalyzer(Protocol):
    name: str

    def analyze(self, req: QuestionAnalysisRequest) -> QuestionAnalysis | None:
        """None or an exception: the batch is saved as "not analyzed"."""
        ...


def get_question_reader() -> QuestionReader | None:
    from .question_reader import RuleQuestionReader

    return RuleQuestionReader()


def get_answer_reader() -> AnswerReader | None:
    from .answer_reader import RuleAnswerReader

    return RuleAnswerReader()


def get_answer_analyzer() -> AnswerAnalyzer | None:
    return None


JOB_LABELS = {
    "question_reading": "Reading questions from documents",
    "answer_reading": "Reading answers from students' papers",
    "answer_analysis": "Analyzing answers",
}


def engine_status() -> dict[str, dict]:
    engines = {
        "question_reading": get_question_reader(),
        "answer_reading": get_answer_reader(),
        "answer_analysis": get_answer_analyzer(),
    }
    return {
        job: {"ready": e is not None, "engine": getattr(e, "name", None), "label": JOB_LABELS[job]}
        for job, e in engines.items()
    }
