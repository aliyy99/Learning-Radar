import pytest

from app.data.question_bank import QUESTION_BANK_BY_KEY as QB
from app.services import rule_engine as re_
from app.services.fraction_utils import parse_fraction, standalone_integers

Q1, Q2, Q3, Q4, Q5 = (QB[k] for k in (
    "FRAC_Q1_COMPARE", "FRAC_Q2_ADD_SAME", "FRAC_Q3_ADD_DIFF", "FRAC_Q4_MAGNITUDE", "FRAC_Q5_VISUAL"))


def d(q, answer, reasoning=None):
    return re_.diagnose_answer(q, answer, reasoning)


# --- Helpers ---
@pytest.mark.parametrize("raw,expected", [
    ("3/5", (3, 5)), (" 3 / 5 ", (3, 5)), ("4/10", (4, 10)), ("1 and 1/2", (3, 2)), ("1 1/2", (3, 2)),
])
def test_parse_fraction(raw, expected):
    p = parse_fraction(raw)
    assert (p.numerator, p.denominator) == expected


def test_parse_decimal_and_invalid():
    assert float(parse_fraction("0.6").value) == 0.6
    assert float(parse_fraction("0,6").value) == 0.6
    assert parse_fraction("I don't know") is None
    assert parse_fraction("3/0") is None
    assert parse_fraction("") is None


def test_standalone_integers_ignores_fractions_and_decimals():
    assert standalone_integers("4 is bigger than 3, so 4/9 is bigger") == {4, 3}
    assert standalone_integers("0.6 and 0.8") == set()


# --- Correct answers ---
@pytest.mark.parametrize("q,answer", [(Q1, "3/5"), (Q2, "4/5"), (Q3, "3/4"), (Q3, "6/8"), (Q4, "3/4"), (Q5, "3/4"), (Q2, "8/10")])
def test_correct_answers(q, answer):
    r = d(q, answer)
    assert r.is_correct and r.status == re_.NO_ISSUE and r.misconception_code is None


def test_compare_accepts_answer_in_sentence():
    assert d(Q1, "3/5 is bigger").is_correct


# --- M04: adding numerators and denominators ---
def test_add_across_without_reasoning_is_only_followup():
    r = d(Q2, "4/10")
    assert r.misconception_code == "M04"
    assert r.status == re_.FOLLOWUP  # a single wrong answer is not conclusive evidence


def test_add_across_with_reasoning_is_likely():
    r = d(Q2, "4/10", "I added the numerators, and I also added the denominators.")
    assert (r.misconception_code, r.status) == ("M04", re_.LIKELY)
    assert r.confidence == re_.CONF_PATTERN_AND_REASON
    assert "I added the numerators" in r.evidence


def test_add_across_detected_from_arithmetic_steps():
    r = d(Q3, "2/6", "1+1=2, 2+4=6.")
    assert (r.misconception_code, r.status) == ("M04", re_.LIKELY)


# --- M01: common denominators ---
def test_no_convert_numerator_is_m01():
    r = d(Q3, "2/4", "I made the denominator 4, I didn't change the numerator.")
    assert (r.misconception_code, r.status) == ("M01", re_.LIKELY)


def test_multiplied_denominators_is_m01():
    r = d(Q3, "2/8", "I multiplied the denominators 2x4=8, added the numerators.")
    assert r.misconception_code == "M01" and r.status == re_.LIKELY


# --- Same wrong answer, different reasoning -> different diagnosis (demo highlight) ---
def test_same_wrong_answer_different_reasoning_gives_different_diagnoses():
    a = d(Q3, "2/4", "I made the denominator 4, I didn't change the numerator.")
    b = d(Q3, "2/4")
    c = d(Q3, "2/4", "I made 1/2 into 2/4, 2/4 + 1/4 would be 3/4 but I wrote it wrong.")
    assert (a.misconception_code, a.status) == ("M01", re_.LIKELY)
    assert (b.misconception_code, b.status) == ("M01", re_.FOLLOWUP)
    assert (c.misconception_code, c.status) == ("M05", re_.LIKELY)


# --- M02: comparison ---
def test_numerator_comparison_with_digits():
    r = d(Q1, "4/9", "4 is bigger than 3, so 4/9 is bigger.")
    assert (r.misconception_code, r.status) == ("M02", re_.LIKELY)
    assert "COMPARE_NUMERATOR" in r.signals


def test_denominator_comparison_keyword():
    r = d(Q1, "4/9", "The fraction with the bigger denominator is bigger.")
    assert r.misconception_code == "M02" and "COMPARE_DENOMINATOR" in r.signals


def test_correct_answer_with_flawed_reasoning_needs_followup():
    r = d(Q4, "3/4", "Its numerator is bigger.")
    assert r.is_correct
    assert (r.misconception_code, r.status) == ("M02", re_.FOLLOWUP)
    assert "CORRECT_WITH_FLAWED_REASONING" in r.signals


def test_correct_answer_with_valid_strategy_is_no_issue():
    r = d(Q4, "3/4", "Common denominator 12: 9/12 and 8/12, 9/12 is bigger.")
    assert r.status == re_.NO_ISSUE


def test_valid_strategy_with_calc_error_is_arithmetic():
    r = d(Q1, "4/9", "I converted them to decimals: 3/5 = 0.6 and I got 4/9 = 0.8.")
    assert r.misconception_code == "M05"


# --- M03: magnitude / part-whole ---
def test_equal_answer_is_magnitude():
    r = d(Q4, "equal", "Both are missing one piece.")
    assert (r.misconception_code, r.status) == ("M03", re_.LIKELY)


@pytest.mark.parametrize("answer", ["1/4", "3/1", "4/3"])
def test_visual_patterns_are_m03(answer):
    assert d(Q5, answer).misconception_code == "M03"


def test_visual_unshaded_with_reasoning_is_likely():
    r = d(Q5, "1/4", "The unshaded part is 1 piece.")
    assert r.status == re_.LIKELY


# --- Uncertainty ---
def test_empty_answer_is_unknown():
    r = d(Q2, "")
    assert r.status == re_.UNKNOWN and r.misconception_code == "M06"


def test_guess_is_followup_not_misconception():
    r = d(Q1, "4/9", "I don't know, I guessed.")
    assert (r.misconception_code, r.status) == ("M06", re_.FOLLOWUP)


def test_unmatched_wrong_answer_is_unknown():
    r = d(Q2, "7/9")
    assert r.status == re_.UNKNOWN and r.misconception_code == "M06"


def test_every_diagnosis_has_evidence_and_recommendation():
    for q, a, rs in [(Q1, "4/9", None), (Q2, "4/10", None), (Q5, "1/4", "x"), (Q3, "abc", None)]:
        r = d(q, a, rs)
        assert r.evidence and r.explanation and r.recommendation
        assert r.status in re_.STATUSES
