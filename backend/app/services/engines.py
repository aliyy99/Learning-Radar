"""Engine slots for the three jobs; a job is unavailable while its get_* function returns None."""

from __future__ import annotations

from typing import Protocol

from .contracts import QuestionAnalysis, QuestionAnalysisRequest, QuestionsOutput
from .documents import DocumentContent


class QuestionReader(Protocol):
    name: str

    def read_questions(
        self, content: DocumentContent, *, subject: str, topic: str, grade: int | None
    ) -> QuestionsOutput: ...


class AnswerAnalyzer(Protocol):
    name: str

    def analyze(self, req: QuestionAnalysisRequest) -> QuestionAnalysis | None:
        """None or an exception: the batch is saved as "not analyzed"."""
        ...


def get_question_reader() -> QuestionReader | None:
    from .question_reader import RuleQuestionReader

    return RuleQuestionReader()


def get_answer_analyzer() -> AnswerAnalyzer | None:
    from . import handwriting
    from .answer_analysis import ModelAnalyzer

    return ModelAnalyzer() if handwriting.enabled() else None


JOB_LABELS = {
    "question_reading": "Reading questions from documents",
    "answer_solving": "Finding the correct answers of the questions",
    "answer_analysis": "Analyzing answers",
    "mistake_grouping": "Naming and grouping the kinds of mistakes",
}


def engine_status() -> dict[str, dict]:
    engines = {
        "question_reading": get_question_reader(),
        "answer_analysis": get_answer_analyzer(),
    }
    out = {
        job: {"ready": e is not None, "engine": getattr(e, "name", None), "label": JOB_LABELS[job]}
        for job, e in engines.items()
    }
    from . import gemini

    grouping = gemini.models()[0] if gemini.enabled() and gemini.models() else getattr(engines["answer_analysis"], "name", None)
    out["answer_solving"] = {
        "ready": gemini.enabled(), "engine": gemini.models()[0] if gemini.enabled() and gemini.models() else None,
        "label": JOB_LABELS["answer_solving"],
    }
    out["mistake_grouping"] = {"ready": grouping is not None, "engine": grouping, "label": JOB_LABELS["mistake_grouping"]}
    return out
