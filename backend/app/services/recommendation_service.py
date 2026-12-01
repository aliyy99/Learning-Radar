"""Actionable teaching activities by error category (PRD Screen 6)."""

from ..data.misconceptions import MISCONCEPTIONS

ACTIVITY_CATALOG: dict[str, dict] = {
    "M01": {
        "title": "Equivalent Fractions and Common Denominators with Fraction Strips",
        "method": "Concrete model → visual model → symbolic notation (CPA approach)",
        "duration_minutes": 20,
        "materials": ["Fraction strips (1/2, 1/4, 1/8)", "Colored pencils", "Worksheet"],
        "steps": [
            "Students place two 1/4 strips under the 1/2 strip and see that 1/2 = 2/4.",
            "Discuss how doubling the denominator makes the pieces smaller, so the numerator must also double to cover the same area.",
            "Model 1/2 + 1/4 with the strips, then have students write it symbolically.",
            "At every step, ask students to answer aloud: 'What did I multiply the denominator by, and what did I multiply the numerator by?'",
        ],
        "followup_questions": ["1/3 + 1/6 = ?", "2/5 + 1/10 = ?", "Rewrite 3/4 with a denominator of 12."],
    },
    "M02": {
        "title": "Comparing Fractions on a Number Line",
        "method": "Benchmark (0, 1/2, 1) strategy and the number line model",
        "duration_minutes": 25,
        "materials": ["A 0–1 number line drawn on the board", "Fraction cards", "Clothespins or sticky notes"],
        "steps": [
            "Run an activity placing fraction cards (3/5, 4/9, 2/3, 3/4, 5/8...) on the number line.",
            "Ask students to decide whether each fraction is greater or less than 1/2 by comparing the numerator with half the denominator.",
            "Discuss a counterexample where the rule 'the bigger numerator wins' gives the wrong result (4/9 < 3/5).",
            "Have students verify comparisons made with a common denominator against positions on the number line.",
        ],
        "followup_questions": ["Which is larger, 2/5 or 3/10? How did you decide?", "Compare 5/8 and 3/7 with 1/2."],
    },
    "M03": {
        "title": "Part–Whole Relationship: Fraction Circles and Area Models",
        "method": "Building the part-whole relationship with concrete manipulatives",
        "duration_minutes": 20,
        "materials": ["Fraction circles", "Grid paper", "Colored pencils"],
        "steps": [
            "Divide a whole into equal parts and shade some of them; discuss 'What does the denominator show, and what does the numerator show?'",
            "Have students express the shaded and unshaded parts as separate fractions (3/4 and 1/4) and show that together they make the whole.",
            "Shade 3/4 and 2/3 on two same-sized wholes and compare which covers more area.",
            "Discuss each fraction's distance from 1 with the question 'How much is missing from the whole?'",
        ],
        "followup_questions": ["Express a shape with two of six equal parts shaded as a fraction.", "Which is closer to a whole, 5/6 or 4/5?"],
    },
    "M04": {
        "title": "Adding with Fraction Strips: The Piece Size Does Not Change",
        "method": "Adding with models and questioning the faulty rule with a counterexample",
        "duration_minutes": 20,
        "materials": ["Fraction strips", "Pizza/chocolate bar visuals", "Worksheet"],
        "steps": [
            "Model 3/5 + 1/5 with strips: 3 one-fifth pieces plus 1 piece = 4 one-fifth pieces.",
            "Test the suggestion 'If we add the denominators we get 4/10' with the model: 4/10 is even smaller than 3/5 — does that make sense?",
            "Create a class rule emphasizing that the denominator shows the piece size and the numerator shows the number of pieces.",
            "Reinforce with 3–4 like-denominator examples before moving on to unlike denominators (1/2 + 1/4).",
        ],
        "followup_questions": ["2/7 + 3/7 = ?", "Show 1/4 + 2/4 by drawing a shape.", "Is 1/2 + 1/2 = 2/4 correct? Why?"],
    },
    "M05": {
        "title": "Checking Calculations and the Estimation Habit",
        "method": "Self-monitoring: comparing the result with an estimate",
        "duration_minutes": 10,
        "materials": ["Checklist card", "Worksheet"],
        "steps": [
            "Before calculating, have students estimate the approximate result (e.g. 1/2 + 1/4 is 'less than one').",
            "After calculating, ask them to compare the result with their estimate.",
            "Have pairs check each other's decimal conversion or common denominator steps.",
        ],
        "followup_questions": ["Write 4/9 as a decimal and compare it with 3/5.", "Estimate the result of 1/2 + 1/4, then calculate it."],
    },
    "M06": {
        "title": "One-on-One Interview: Thinking Aloud",
        "method": "Diagnostic interview (think-aloud)",
        "duration_minutes": 5,
        "materials": ["Short interview form"],
        "steps": [
            "Ask the student to say each step aloud while solving the same question.",
            "Note down their strategy before correcting the answer.",
            "Choose the appropriate activity based on the interview.",
        ],
        "followup_questions": ["Can you explain step by step how you solved this question?"],
    },
}


def build_recommendations(student_counts: dict[str, dict[str, int]], class_name: str) -> list[dict]:
    """student_counts: {code: {"confirmed": n, "likely": n, "followup": n, "total": n}}"""
    out = []
    for code, counts in sorted(student_counts.items(), key=lambda kv: -kv[1].get("total", 0)):
        total = counts.get("total", 0)
        if total == 0 or code not in ACTIVITY_CATALOG:
            continue
        m = MISCONCEPTIONS[code]
        act = ACTIVITY_CATALOG[code]
        strong = counts.get("confirmed", 0) + counts.get("likely", 0)
        if strong:
            msg = (
                f"In class {class_name}, {strong} student(s) show a possible pattern consistent with “{m['name']}”"
                + (f" (additional follow-up is recommended for {counts['followup']} student(s))" if counts.get("followup") else "")
                + f". The “{act['title']}” activity is recommended for these students."
            )
        else:
            msg = (
                f"In class {class_name}, the answers of {total} student(s) point to a possible “{m['name']}”, "
                "but the evidence is not yet sufficient. Confirming with follow-up questions first is recommended."
            )
        out.append(
            {
                "misconception_code": code,
                "misconception_name": m["name"],
                "student_count": total,
                "strong_evidence_count": strong,
                "followup_count": counts.get("followup", 0),
                "message": msg,
                **act,
            }
        )
    return out
