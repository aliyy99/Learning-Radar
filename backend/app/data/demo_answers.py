"""SYNTHETIC student and answer data for the 7/A demo class.

This is not real student data. Names are fictional.

Design targets (PRD Section 13 — these are NOT real analysis results):
- S001–S010: 10 students with no expected error pattern
- S011–S018: difficulty with common denominators / adding fractions (M01, M04) — 8 students
- S019–S025: difficulty comparing fractions (M02) — 7 students
- S026–S030: difficulty with the basic fraction concept / magnitude (M03) — 5 students

Demo highlights:
- Same wrong answer "2/4" on Q3: S013 (did not scale the numerator → M01), S014 (no reasoning → follow-up),
  S017 (correct method, slip when writing → M05).
- Same wrong answer "4/9" on Q1: S019 (looked at the numerator), S020 (looked at the denominator), S021 (no reasoning),
  S025 (correct decimal strategy, calculation error → M05).
- Correct answer + flawed reasoning on Q4 (S019, S021, S025): "correct by luck" → follow-up needed.
"""

Q1, Q2, Q3, Q4, Q5 = (
    "FRAC_Q1_COMPARE",
    "FRAC_Q2_ADD_SAME",
    "FRAC_Q3_ADD_DIFF",
    "FRAC_Q4_MAGNITUDE",
    "FRAC_Q5_VISUAL",
)


def _a(answer: str, reasoning: str = "") -> tuple[str, str]:
    return (answer, reasoning)


# Default correct answers (no reasoning)
_OK = {Q1: _a("3/5"), Q2: _a("4/5"), Q3: _a("3/4"), Q4: _a("3/4"), Q5: _a("3/4")}


def _student(code: str, name: str, **overrides: tuple[str, str]) -> dict:
    answers = dict(_OK)
    key_map = {"q1": Q1, "q2": Q2, "q3": Q3, "q4": Q4, "q5": Q5}
    for short, value in overrides.items():
        answers[key_map[short]] = value
    return {"student_code": code, "name": name, "answers": answers}


DEMO_STUDENTS: list[dict] = [
    # --- Students with no expected error ---
    _student("S001", "Ada Y.",
             q1=_a("3/5", "3/5 is more than half, 4/9 is less than half."),
             q3=_a("3/4", "I expanded 1/2 to 2/4, 2/4 + 1/4 = 3/4."),
             q4=_a("3/4", "Common denominator 12: 9/12 and 8/12. 9/12 is bigger.")),
    _student("S002", "Deniz K.",
             q1=_a("3/5", "Common denominator 45: 27/45 and 20/45."),
             q2=_a("4/5", "The denominators are the same, I added the numerators."),
             q4=_a("3/4", "3/4 is missing 1/4, 2/3 is missing 1/3. Since 1/4 is smaller, 3/4 is bigger.")),
    _student("S003", "Emir T.",
             q1=_a("3/5", "I converted them to decimals: 0.6 and 0.44."),
             q5=_a("3/4", "3 of the 4 equal parts are shaded.")),
    _student("S004", "Elif S."),
    _student("S005", "Kerem A.",
             q3=_a("6/8", "I made both denominators 8: 4/8 + 2/8 = 6/8."),
             q4=_a("3/4", "Converting to a common denominator, 9/12 > 8/12.")),
    _student("S006", "Zeynep D.",
             q2=_a("4/5", "3 pieces plus 1 piece makes 4 pieces, and each piece is one fifth.")),
    _student("S007", "Arda B.",
             q1=_a("3/5", "3/5 is more than half, 4/9 is less than half.")),
    _student("S008", "Ela M.",
             q4=_a("3/4", "I looked at how close they are to a whole: 3/4 is 1/4 short, 2/3 is 1/3 short. 1/4 < 1/3.")),
    _student("S009", "Mert C.",
             q3=_a("3/4", "Common denominator 4. 2/4 + 1/4 = 3/4.")),
    _student("S010", "Nil Ö."),

    # --- Difficulty with common denominators / adding fractions (M01, M04) ---
    _student("S011", "Can E.",
             q2=_a("4/10", "I added the numerators and I also added the denominators."),
             q3=_a("2/6", "1+1=2, 2+4=6.")),
    _student("S012", "Defne G.",
             q2=_a("4/10"),
             q3=_a("2/6")),
    _student("S013", "Efe H.",
             q3=_a("2/4", "To make the denominators equal I changed the denominator of 1/2 to 4, I didn't change its numerator. 1+1=2.")),
    _student("S014", "Ece İ.",
             q3=_a("2/4")),
    _student("S015", "Kaan L.",
             q2=_a("4/10", "I added the tops, I added the bottoms."),
             q3=_a("2/6", "I did it the same way.")),
    _student("S016", "Lina N.",
             q2=_a("4/25", "I multiplied the denominators 5x5=25 and added the numerators."),
             q3=_a("2/8", "I multiplied the denominators 2x4=8 and added the numerators 1+1=2.")),
    _student("S017", "Ozan P.",
             q2=_a("4/10"),
             q3=_a("2/4", "I made 1/2 into 2/4, 2/4 + 1/4 should have been 3/4 but I wrote the result wrong.")),
    _student("S018", "Sena R.",
             q2=_a("4/10", "I added the numerator and denominator separately."),
             q3=_a("2/6", "I added the denominators too.")),

    # --- Difficulty comparing fractions (M02) ---
    _student("S019", "Tuna Ş.",
             q1=_a("4/9", "4 is bigger than 3, so 4/9 is bigger."),
             q4=_a("3/4", "3 is bigger than 2.")),
    _student("S020", "Umay U.",
             q1=_a("4/9", "The fraction with the bigger denominator is bigger."),
             q4=_a("3/4", "3/4 is bigger because its denominator is bigger.")),
    _student("S021", "Yağız V.",
             q1=_a("4/9"),
             q4=_a("3/4", "Its numerator is bigger.")),
    _student("S022", "Asya Z.",
             q1=_a("4/9", "4/9 is split into nine pieces, so there are more pieces.")),
    _student("S023", "Berk Ç.",
             q1=_a("4/9", "The one with the bigger numerator is bigger."),
             q4=_a("3/4", "I made the common denominator 12: 9/12 and 8/12.")),
    _student("S024", "Cemre Ğ.",
             q1=_a("4/9"),
             q4=_a("2/3", "Thirds are bigger pieces than fourths, so 2/3 is bigger.")),
    _student("S025", "Doruk İ.",
             q1=_a("4/9", "I converted them to decimals: 3/5 = 0.6 and I got 4/9 = 0.8. 0.8 is bigger."),
             q4=_a("3/4", "The one with the bigger numerator is bigger.")),

    # --- Difficulty with the basic fraction concept / magnitude (M03) ---
    _student("S026", "Eylül O.",
             q4=_a("equal", "Both are missing one piece, so they are equal."),
             q5=_a("1/4", "The unshaded part is 1 piece.")),
    _student("S027", "Fırat S.",
             q1=_a("4/9", "I don't know, I guessed."),
             q5=_a("3/1", "There are 3 shaded pieces and 1 unshaded piece.")),
    _student("S028", "Gece T.",
             q4=_a("2/3"),
             q5=_a("3/1")),
    _student("S029", "Hira U.",
             q4=_a("equal", "Both are very close to a whole."),
             q5=_a("4/3")),
    _student("S030", "Işık Y.",
             q4=_a("2/3", "2/3 takes up more space."),
             q5=_a("1/4")),
]

assert len(DEMO_STUDENTS) == 30
