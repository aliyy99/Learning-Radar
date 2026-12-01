"""Ready-made question templates (PRD Section 5).

These are only convenient starting points: teachers can also write their own questions. Analysis does
not depend on this file — every answer, whichever question it belongs to, is analyzed by the LLM.
"""

from typing import Any

TOPIC = "Fractions"
SUBJECT = "Mathematics"
GRADE = 7
LEARNING_OBJECTIVES = [
    "Comparing fractions and adding fractions.",
]

QUESTION_BANK: list[dict[str, Any]] = [
    {
        "bank_key": "FRAC_Q1_COMPARE",
        "question_text": "Which fraction is larger: 3/5 or 4/9?",
        "correct_answer": "3/5",
        "concept": "Comparing fractions",
    },
    {
        "bank_key": "FRAC_Q2_ADD_SAME",
        "question_text": "What is the result of 3/5 + 1/5?",
        "correct_answer": "4/5",
        "concept": "Adding fractions with like denominators",
    },
    {
        "bank_key": "FRAC_Q3_ADD_DIFF",
        "question_text": "Solve 1/2 + 1/4 by finding a common denominator.",
        "correct_answer": "3/4",
        "concept": "Adding with a common denominator",
    },
    {
        "bank_key": "FRAC_Q4_MAGNITUDE",
        "question_text": "Which is larger: 3/4 of a whole or 2/3 of it? Why?",
        "correct_answer": "3/4",
        "concept": "Fraction magnitude",
    },
    {
        "bank_key": "FRAC_Q5_VISUAL",
        "question_text": (
            "A whole is divided into four equal parts and three of those parts are shaded. "
            "Express the shaded part as a fraction."
        ),
        "correct_answer": "3/4",
        "concept": "Expressing a fraction from a visual model",
    },
]

QUESTION_BANK_BY_KEY: dict[str, dict[str, Any]] = {q["bank_key"]: q for q in QUESTION_BANK}
