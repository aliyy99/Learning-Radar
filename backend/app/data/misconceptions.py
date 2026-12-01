"""Misconception categories (PRD 4.2)."""

MISCONCEPTIONS: dict[str, dict[str, str]] = {
    "M01": {
        "code": "M01",
        "name": "Denominator Error",
        "description": "Applying common denominators incorrectly (e.g. scaling the denominator without changing the numerator).",
        "intervention": "Build equivalent fractions with fraction strips: show visually that when the denominator is scaled, the numerator is multiplied by the same number.",
    },
    "M02": {
        "code": "M02",
        "name": "Fraction Comparison Error",
        "description": "Comparing fractions by looking only at the numerator or only at the denominator.",
        "intervention": "Activity placing fractions on a number line and comparing them against the 1/2 benchmark.",
    },
    "M03": {
        "code": "M03",
        "name": "Fraction Magnitude Error",
        "description": "Not grasping a fraction's size relative to the whole; confusing the part-whole relationship.",
        "intervention": "Activity making the part-whole relationship concrete with fraction circles and area models.",
    },
    "M04": {
        "code": "M04",
        "name": "Addition Rule Error",
        "description": "Adding numerators and denominators directly when adding fractions.",
        "intervention": "Addition with fraction strips: show that same-sized pieces are counted and the piece size (the denominator) does not change.",
    },
    "M05": {
        "code": "M05",
        "name": "Arithmetic Error",
        "description": "An error in basic arithmetic even though the strategy appears appropriate.",
        "intervention": "Habit of checking calculation steps: ask the student to compare the result with an estimate.",
    },
    "M06": {
        "code": "M06",
        "name": "Unknown Error",
        "description": "The cause of the error could not be determined from the available data.",
        "intervention": "Hold a short one-on-one conversation and ask the student to think aloud.",
    },
}

MISCONCEPTION_CODES = tuple(MISCONCEPTIONS)


def misconception_name(code: str | None) -> str:
    if code is None:
        return "—"
    return MISCONCEPTIONS.get(code, {}).get("name", code)
