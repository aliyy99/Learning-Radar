"""Diagnostic question bank (PRD Section 5).

Each question's `kind` field determines which analysis method the rule engine uses:
- compare:   pick the larger of two fractions (options = [(numerator, denominator), (numerator, denominator)])
- add:       sum of two fractions (operands = (a, b, c, d) -> a/b + c/d)
- represent: express a visual model as a fraction (parts = number of parts in the whole, shaded = shaded parts)

`target_misconception_codes` are possible error HYPOTHESES; a wrong answer alone does not prove a misconception.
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
        "label": "Q1",
        "question_text": "Which fraction is larger: 3/5 or 4/9?",
        "correct_answer": "3/5",
        "concept": "Comparing fractions",
        "target_misconception_codes": ["M02", "M03"],
        "kind": "compare",
        "options": [(3, 5), (4, 9)],
        "correct_option": 0,
        "default_wrong_code": "M02",
        "wrong_hint": "The chosen 4/9 has both a larger numerator and a larger denominator; this choice is consistent with a strategy of comparing fractions by looking only at the numerator or the denominator.",
        "followup_question": "Can you compare 2/5 and 3/10? Explain how you decided.",
    },
    {
        "bank_key": "FRAC_Q2_ADD_SAME",
        "label": "Q2",
        "question_text": "What is the result of 3/5 + 1/5?",
        "correct_answer": "4/5",
        "concept": "Adding fractions with like denominators",
        "target_misconception_codes": ["M04"],
        "kind": "add",
        "operands": (3, 5, 1, 5),
        "followup_question": "Can you show 2/7 + 3/7 by drawing a fraction strip?",
    },
    {
        "bank_key": "FRAC_Q3_ADD_DIFF",
        "label": "Q3",
        "question_text": "Solve 1/2 + 1/4 by finding a common denominator.",
        "correct_answer": "3/4",
        "concept": "Adding with a common denominator",
        "target_misconception_codes": ["M01", "M04"],
        "kind": "add",
        "operands": (1, 2, 1, 4),
        "followup_question": "Solve 1/3 + 1/6. Write down what you did to the numerator when making the denominators equal.",
    },
    {
        "bank_key": "FRAC_Q4_MAGNITUDE",
        "label": "Q4",
        "question_text": "Which is larger: 3/4 of a whole or 2/3 of it? Why?",
        "correct_answer": "3/4",
        "concept": "Fraction magnitude",
        "target_misconception_codes": ["M02", "M03"],
        "kind": "compare",
        "options": [(3, 4), (2, 3)],
        "correct_option": 0,
        "default_wrong_code": "M03",
        "wrong_hint": "Choosing 2/3 may suggest that the fraction's size relative to the whole (the part missing from the whole) was not taken into account.",
        "followup_question": "Which is larger, 5/6 or 4/5? Explain by thinking about how much each one is short of a whole.",
    },
    {
        "bank_key": "FRAC_Q5_VISUAL",
        "label": "Q5",
        "question_text": (
            "A whole is divided into four equal parts and three of those parts are shaded. "
            "Express the shaded part as a fraction."
        ),
        "correct_answer": "3/4",
        "concept": "Expressing a fraction from a visual model",
        "target_misconception_codes": ["M03"],
        "kind": "represent",
        "parts": 4,
        "shaded": 3,
        "followup_question": "Can you express a shape with two of six equal parts shaded as a fraction? What do the numerator and denominator show?",
    },
]

QUESTION_BANK_BY_KEY: dict[str, dict[str, Any]] = {q["bank_key"]: q for q in QUESTION_BANK}


def public_question(q: dict[str, Any]) -> dict[str, Any]:
    """JSON-compatible question definition returned by the API."""
    return {
        "bank_key": q["bank_key"],
        "label": q["label"],
        "question_text": q["question_text"],
        "correct_answer": q["correct_answer"],
        "concept": q["concept"],
        "target_misconception_codes": q["target_misconception_codes"],
        "kind": q["kind"],
    }
