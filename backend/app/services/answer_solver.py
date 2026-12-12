"""Gemini works out the correct answers of questions that came without one."""

from __future__ import annotations

from . import gemini

_PROMPT = """You are an experienced {subject} teacher (grade {grade}, topic: {topic}). Solve each question below and give its correct final answer.
The questions may have been read from a scan with OCR, so small reading errors are possible; solve the question that was clearly meant.

{questions}

Write each answer the way it would appear in an answer key: only the final value, expression or word, with its unit if the question asks for one. For a multiple-choice question give the letter and the option, for example "B) 3/4". Keep the language of the question.
Reply with JSON only, in this shape:
{{"answers": [{{"number": 1, "answer": ""}}]}}"""

_MAX_ANSWER = 200


def solve(questions: list[str], *, subject: str = "", topic: str = "", grade: int | None = None) -> tuple[list[str], str]:
    """The answer of each question ("" where Gemini gave none) and the model that solved them; GeminiError when Gemini cannot be used."""
    if not gemini.enabled():
        raise gemini.GeminiError("Gemini is not set up (GEMINI_API_KEY is empty)")
    listed = "\n\n".join(f"Question {n}:\n{text.strip()[:2000]}" for n, text in enumerate(questions, 1))
    data, model = gemini.ask_json(
        _PROMPT.format(subject=subject or "school", grade=grade or "unknown", topic=topic or "-", questions=listed)
    )
    answers = [""] * len(questions)
    for row in data.get("answers") or []:
        if not isinstance(row, dict):
            continue
        try:
            n = int(row.get("number")) - 1
        except (TypeError, ValueError):
            continue
        if 0 <= n < len(answers):
            answers[n] = str(row.get("answer") or "").strip()[:_MAX_ANSWER]
    return answers, model
