"""Rule-based (deterministic) diagnosis engine.

For each question:
1. The answer is compared with the correct answer (equivalent fractions count as correct).
2. A wrong answer is matched against known wrong-answer patterns specific to the question (answer pattern).
3. The student's reasoning is scanned with English keyword rules (reasoning signals).
4. The status is set according to the strength of the evidence:
   - pattern + supporting reasoning  -> likely_misconception
   - reasoning only                  -> likely_misconception (lower confidence)
   - answer pattern only             -> needs_followup (a single wrong answer is not conclusive evidence)
   - correct answer + flawed reasoning -> needs_followup (may be "correct by luck")
   - no evidence at all              -> unknown

Confidence values are rule-based heuristic scores; they are NOT measured diagnostic accuracy.
Produces one diagnosis per question; patterns repeated across questions are merged in diagnosis_engine.
"""

import math
import re
from dataclasses import dataclass, field
from fractions import Fraction
from typing import Any

from ..data.misconceptions import MISCONCEPTIONS
from .fraction_utils import find_fractions, fmt, normalize_text, parse_fraction, standalone_integers

# Status values (PRD 4.3)
CONFIRMED = "confirmed_pattern"
LIKELY = "likely_misconception"
FOLLOWUP = "needs_followup"
NO_ISSUE = "no_issue_detected"
UNKNOWN = "unknown"
STATUSES = (CONFIRMED, LIKELY, FOLLOWUP, NO_ISSUE, UNKNOWN)

# Rule-based heuristic confidence scores
CONF_PATTERN_AND_REASON = 0.8
CONF_REASON_ONLY = 0.65
CONF_PATTERN_ONLY = 0.55
CONF_STRATEGY_SLIP = 0.6
CONF_LUCKY = 0.45
CONF_WEAK = 0.4
CONF_GUESS = 0.3
CONF_UNKNOWN = 0.2
CONF_CORRECT = 0.9


@dataclass
class RuleDiagnosis:
    is_correct: bool
    status: str
    misconception_code: str | None
    confidence: float | None
    evidence: str
    explanation: str
    recommendation: str
    signals: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Reasoning signals — operate on normalized text
# ---------------------------------------------------------------------------
_CMP = r"(bigger|larger|greater|smaller|more|less|fewer|>|<)"
_NUM = r"(numerators?|top numbers?|tops?)"
_DEN = r"(denominators?|bottom numbers?|bottoms?)"
RE_NUMERATOR_CMP = re.compile(rf"\b{_NUM}\b[^.]{{0,30}}?{_CMP}|\b{_CMP}\s+(\w+\s+)?{_NUM}\b")
RE_DENOMINATOR_CMP = re.compile(rf"(?<!common )\b{_DEN}\b[^.]{{0,30}}?{_CMP}|\b{_CMP}\s+(\w+\s+)?{_DEN}\b")
RE_PIECE_COUNT = re.compile(r"(more|greater number of|lots of) (pieces|parts)|number of (pieces|parts)|(pieces|parts) (is |are )?(more|greater)")
RE_PIECE_SIZE = re.compile(r"\b(pieces?|parts?)\b[^.]{0,30}?\b(bigger|larger|smaller)|\b(bigger|larger|smaller) (pieces?|parts?)\b")
RE_COMPARE_STRATEGY = re.compile(
    r"common denominator|expand|equivalent|decimal|half|1/2|cross[- ]?multipl|"
    r"missing|short|from (a |the )?whole|number line|0[.,]\d"
)
RE_ADD_ACROSS = re.compile(
    rf"\badd(ed|ing)?\b[^.]{{0,40}}?\b{_DEN}\b|"
    rf"\b{_DEN}\s+(too|as well|also)\b|"
    rf"\b{_NUM}\s+and\s+(the\s+)?{_DEN}\s+separately"
)
RE_NO_CONVERT = re.compile(
    rf"\b(didnt|did not|without|not)\s+(change|changing|multiply|multiplying|expand|expanding|scale|scaling)\s+"
    rf"(the\s+|its\s+|their\s+)?{_NUM}|"
    rf"\b{_NUM}\s+(stayed |remained |the )?(same|unchanged|as (it|they) (was|were))|"
    rf"\bmultipl(y|ied|ying)\s+(the\s+)?{_DEN}|only (changed )?the denominator"
)
RE_ADD_STRATEGY = re.compile(
    r"common denominator|expand|equivalent|make (the |both )?denominators? (equal|the same)|\d+/\d+\s*\+\s*\d+/\d+"
)
RE_SLIP = re.compile(
    r"wrote (it |the result |the answer )?wrong|wrong(ly)? (wrote|calculated|added|multiplied)|"
    r"miscalculat|calculation (error|mistake)|careless|rushed|mixed (it |them )?up|typo|made a mistake"
)
RE_GUESS = re.compile(r"dont know|do not know|guess|not sure|no idea|didnt understand|did not understand")
RE_MAGNITUDE = re.compile(
    r"\bboth\b|no difference|equal|\bsame\b|close to (a |the )?whole|missing one piece|one piece (is )?missing"
)
RE_EQUAL_ANSWER = re.compile(r"equal|\bsame\b|=|no difference|\bboth\b")
RE_UNSHADED = re.compile(r"unshaded|not shaded|uncolou?red|blank|white|empty")


def _quote(reasoning: str | None) -> str:
    return f" Reasoning: “{reasoning.strip()}”" if reasoning and reasoning.strip() else " No reasoning written."


def _intervention(code: str | None) -> str:
    return MISCONCEPTIONS[code]["intervention"] if code in MISCONCEPTIONS else ""


def _followup(q: dict[str, Any]) -> str:
    fq = q.get("followup_question")
    return f"Suggested follow-up question: {fq}" if fq else "Ask the student to explain their solution verbally."


def _result(
    q: dict[str, Any],
    *,
    is_correct: bool,
    status: str,
    code: str | None,
    confidence: float | None,
    evidence: str,
    explanation: str,
    signals: list[str],
) -> RuleDiagnosis:
    if status == NO_ISSUE:
        rec = "No additional intervention needed for this question."
    elif status in (FOLLOWUP, UNKNOWN):
        rec = _followup(q)
    else:
        rec = _intervention(code)
    return RuleDiagnosis(is_correct, status, code, confidence, evidence, explanation, rec, signals)


def _empty_or_unparsed(q: dict[str, Any], answer: str, reasoning: str | None, text: str, empty: bool) -> RuleDiagnosis:
    if RE_GUESS.search(text):
        return _result(
            q, is_correct=False, status=FOLLOWUP, code="M06", confidence=CONF_GUESS,
            evidence=f"The student said they were unsure / guessed. Answer: “{answer}”.{_quote(reasoning)}",
            explanation="Guess-based answers do not reveal the thinking process, so they cannot be linked to a misconception.",
            signals=["GUESS"],
        )
    return _result(
        q, is_correct=False, status=UNKNOWN, code="M06", confidence=CONF_UNKNOWN if not empty else None,
        evidence="The answer was left blank." if empty else f"The answer “{answer}” could not be interpreted as a fraction.{_quote(reasoning)}",
        explanation="The cause of the error cannot be interpreted from the available data.",
        signals=["EMPTY" if empty else "UNPARSED"],
    )


# ---------------------------------------------------------------------------
# Question type: compare (pick the larger of two fractions)
# ---------------------------------------------------------------------------
def _compare_signals(q: dict[str, Any], r: str) -> set[str]:
    sig: set[str] = set()
    if not r:
        return sig
    (n1, d1), (n2, d2) = q["options"]
    nums, dens = {n1, n2}, {d1, d2}
    ints = standalone_integers(r)
    has_cmp = re.search(_CMP, r) is not None
    if RE_NUMERATOR_CMP.search(r) or (has_cmp and ints == nums and ints != dens):
        sig.add("COMPARE_NUMERATOR")
    if RE_DENOMINATOR_CMP.search(r) or (has_cmp and ints == dens and ints != nums):
        sig.add("COMPARE_DENOMINATOR")
    if RE_PIECE_COUNT.search(r):
        sig.add("PIECE_COUNT")
    if RE_PIECE_SIZE.search(r) and "PIECE_COUNT" not in sig:
        sig.add("PIECE_SIZE")
    option_set = {(n1, d1), (n2, d2)}
    other_fractions = [f for f in find_fractions(r) if (f.numerator, f.denominator) not in option_set]
    if RE_COMPARE_STRATEGY.search(r) or other_fractions:
        sig.add("VALID_STRATEGY")
    if RE_SLIP.search(r):
        sig.add("SLIP")
    if RE_GUESS.search(r):
        sig.add("GUESS")
    if RE_MAGNITUDE.search(r):
        sig.add("MAGNITUDE")
    return sig


_ONLY_PART_SIGNALS = ("COMPARE_NUMERATOR", "COMPARE_DENOMINATOR", "PIECE_COUNT", "PIECE_SIZE")
_ONLY_PART_TEXT = {
    "COMPARE_NUMERATOR": "compared the fractions by looking only at their numerators",
    "COMPARE_DENOMINATOR": "compared the fractions by looking only at their denominators",
    "PIECE_COUNT": "compared by looking at how many pieces the whole is divided into (the denominator)",
    "PIECE_SIZE": "looked only at the piece size (the denominator) without considering how many pieces were taken (the numerator)",
}


def _diagnose_compare(q: dict[str, Any], answer: str, reasoning: str | None) -> RuleDiagnosis:
    a = normalize_text(answer)
    r = normalize_text(reasoning)
    options = [Fraction(n, d) for n, d in q["options"]]
    correct = options[q["correct_option"]]
    wrong = options[1 - q["correct_option"]]

    chosen: Fraction | str | None = None
    found = [f.value for f in find_fractions(a)]
    parsed = parse_fraction(answer)
    candidates = set(found) | ({parsed.value} if parsed else set())
    matches = [o for o in options if o in candidates]
    if len(matches) == 1:
        chosen = matches[0]
    elif re.search(r"\b(first|left)\b", a):
        chosen = options[0]
    elif re.search(r"\b(second|right)\b", a):
        chosen = options[1]
    elif RE_EQUAL_ANSWER.search(a):
        chosen = "equal"

    if chosen is None:
        return _empty_or_unparsed(q, answer, reasoning, a + " " + r, empty=not a)

    sig = _compare_signals(q, r)
    sig_list = sorted(sig)
    part_sigs = [s for s in _ONLY_PART_SIGNALS if s in sig]

    # --- Correct answer ---
    if chosen == correct:
        if part_sigs and "VALID_STRATEGY" not in sig:
            return _result(
                q, is_correct=True, status=FOLLOWUP, code="M02", confidence=CONF_LUCKY,
                evidence=f"The answer is correct ({fmt(correct)}).{_quote(reasoning)} "
                f"The reasoning shows the student {_ONLY_PART_TEXT[part_sigs[0]]}.",
                explanation="In this question, comparing numerators/denominators happens to lead to the correct result; "
                "the same strategy gives wrong results with other fractions. A correct answer does not guarantee conceptual understanding.",
                signals=sig_list + ["CORRECT_WITH_FLAWED_REASONING"],
            )
        return _result(
            q, is_correct=True, status=NO_ISSUE, code=None, confidence=CONF_CORRECT,
            evidence=f"The answer is correct ({fmt(correct)}).{_quote(reasoning)}",
            explanation="No clear error was detected in this question.",
            signals=sig_list,
        )

    # --- Saying they are equal ---
    if chosen == "equal":
        has_reason = bool(r)
        return _result(
            q, is_correct=False, status=LIKELY if has_reason else FOLLOWUP, code="M03",
            confidence=CONF_PATTERN_AND_REASON - 0.05 if has_reason else CONF_PATTERN_ONLY,
            evidence=f"The student said the two fractions are equal.{_quote(reasoning)}",
            explanation="Seeing fractions of different sizes as equal is consistent with not evaluating a fraction's size "
            "relative to the whole (e.g. 'both are missing one piece').",
            signals=sig_list + ["ANSWER_EQUAL"],
        )

    # --- Wrong option ---
    chosen_num, chosen_den = q["options"][options.index(wrong)]
    other_num, other_den = q["options"][q["correct_option"]]
    if "GUESS" in sig:
        return _result(
            q, is_correct=False, status=FOLLOWUP, code="M06", confidence=CONF_GUESS,
            evidence=f"Answer: {fmt(wrong)} (correct: {fmt(correct)}). The student said they guessed.{_quote(reasoning)}",
            explanation="A guess-based answer cannot be linked to a misconception; follow-up is needed to see the student's strategy.",
            signals=sig_list,
        )
    if part_sigs:
        s = part_sigs[0]
        consistent = (s == "COMPARE_NUMERATOR" and chosen_num > other_num) or (
            s != "COMPARE_NUMERATOR" and chosen_den != other_den
        )
        return _result(
            q, is_correct=False, status=LIKELY, code="M02",
            confidence=CONF_PATTERN_AND_REASON if consistent else CONF_REASON_ONLY,
            evidence=f"Answer: {fmt(wrong)} (correct: {fmt(correct)}).{_quote(reasoning)}",
            explanation=f"The reasoning shows the student {_ONLY_PART_TEXT[s]}. "
            "This is consistent with the misconception of comparing fractions without considering numerator and denominator together.",
            signals=sig_list,
        )
    if "SLIP" in sig or "VALID_STRATEGY" in sig:
        return _result(
            q, is_correct=False, status=LIKELY, code="M05", confidence=CONF_STRATEGY_SLIP,
            evidence=f"Answer: {fmt(wrong)} (correct: {fmt(correct)}).{_quote(reasoning)}",
            explanation="The reasoning contains an appropriate comparison strategy (common denominator, decimal form, benchmark fraction, etc.); "
            "the error appears to be in the calculation step rather than the concept.",
            signals=sig_list,
        )
    if "MAGNITUDE" in sig:
        return _result(
            q, is_correct=False, status=LIKELY, code="M03", confidence=CONF_REASON_ONLY,
            evidence=f"Answer: {fmt(wrong)} (correct: {fmt(correct)}).{_quote(reasoning)}",
            explanation="The reasoning suggests the fractions' size relative to the whole was confused.",
            signals=sig_list,
        )
    code = q.get("default_wrong_code", "M06")
    return _result(
        q, is_correct=False, status=FOLLOWUP, code=code,
        confidence=CONF_PATTERN_ONLY if not r else CONF_WEAK,
        evidence=f"Answer: {fmt(wrong)} (correct: {fmt(correct)}).{_quote(reasoning)}",
        explanation=(q.get("wrong_hint", "") + " ").strip()
        + (" Since there is no reasoning," if not r else " Since the reasoning does not contain a clear strategy,")
        + " this is a hypothesis; it should be confirmed with a follow-up question.",
        signals=sig_list + ["ANSWER_PATTERN"],
    )


# ---------------------------------------------------------------------------
# Question type: add (adding fractions)
# ---------------------------------------------------------------------------
def _add_patterns(q: dict[str, Any]) -> list[tuple[Fraction, str, str]]:
    a, b, c, d = q["operands"]
    correct = Fraction(a, b) + Fraction(c, d)
    lcm = b * d // math.gcd(b, d)
    pats: list[tuple[Fraction, str, str]] = [
        (Fraction(a + c, b + d), "M04", f"added the numerators ({a}+{c}) and the denominators ({b}+{d}) separately"),
        (Fraction(a * c, b * d), "M04", "applied the fraction multiplication rule instead of addition"),
        (Fraction(a + c, b * d), "M01", f"multiplied the denominators ({b}x{d}) but added the numerators without scaling them"),
    ]
    if b != d:
        pats.append((Fraction(a + c, lcm), "M01", f"made the denominator {lcm} but added the numerators without scaling them"))
    seen: set[Fraction] = {correct}
    unique = []
    for value, code, desc in pats:
        if value not in seen:
            seen.add(value)
            unique.append((value, code, desc))
    return unique


def _diagnose_add(q: dict[str, Any], answer: str, reasoning: str | None) -> RuleDiagnosis:
    a_norm = normalize_text(answer)
    r = normalize_text(reasoning)
    a, b, c, d = q["operands"]
    correct = Fraction(a, b) + Fraction(c, d)
    parsed = parse_fraction(answer)
    if parsed is None:
        return _empty_or_unparsed(q, answer, reasoning, a_norm + " " + r, empty=not a_norm)

    sig: set[str] = set()
    if r:
        if RE_ADD_ACROSS.search(r) or re.search(rf"(?<![\d/]){b}\s*\+\s*{d}(?![\d/])", r):
            sig.add("ADD_ACROSS")
        if RE_NO_CONVERT.search(r):
            sig.add("NO_CONVERT")
        if RE_SLIP.search(r):
            sig.add("SLIP")
        if RE_GUESS.search(r):
            sig.add("GUESS")
        if RE_ADD_STRATEGY.search(r):
            sig.add("VALID_STRATEGY")
    sig_list = sorted(sig)
    base_ev = f"Answer: {answer.strip()} (correct: {fmt(correct)})."

    if parsed.value == correct:
        simplified = "" if parsed.denominator in (None, correct.denominator) else f" (equivalent to {fmt(correct)})"
        return _result(
            q, is_correct=True, status=NO_ISSUE, code=None, confidence=CONF_CORRECT,
            evidence=f"The answer is correct: {answer.strip()}{simplified}.{_quote(reasoning)}",
            explanation="No clear error was detected in this question.",
            signals=sig_list,
        )

    pattern = next(((code, desc) for value, code, desc in _add_patterns(q) if value == parsed.value), None)
    # Close to the correct denominator but the numerator is off -> possible calculation error
    if pattern is None and parsed.denominator:
        exp_num = correct * parsed.denominator
        if exp_num.denominator == 1 and abs(parsed.numerator - int(exp_num)) == 1:
            pattern = ("M05", f"found the denominator correctly ({parsed.denominator}) but made a small calculation error in the numerator")

    if "SLIP" in sig:
        return _result(
            q, is_correct=False, status=LIKELY, code="M05",
            confidence=CONF_STRATEGY_SLIP + (0.1 if "VALID_STRATEGY" in sig else 0.0),
            evidence=f"{base_ev}{_quote(reasoning)}",
            explanation="The reasoning shows the correct method; the student states the error happened while calculating/writing. "
            "Although the answer on its own resembles another misconception, the reasoning supports an arithmetic error.",
            signals=sig_list,
        )
    for flag, code, label in (("ADD_ACROSS", "M04", "added the numerators and denominators directly"),
                              ("NO_CONVERT", "M01", "did not scale the numerator accordingly when making/changing the denominator")):
        if flag in sig:
            matches = pattern is not None and pattern[0] == code
            return _result(
                q, is_correct=False, status=LIKELY, code=code,
                confidence=CONF_PATTERN_AND_REASON if matches else CONF_REASON_ONLY,
                evidence=f"{base_ev}{_quote(reasoning)}"
                + (f" Answer pattern: the student {pattern[1]}." if matches else ""),
                explanation=f"The reasoning shows the student {label}"
                + (", and the answer matches this method exactly." if matches else ".")
                + f" This is consistent with the “{MISCONCEPTIONS[code]['name']}” category.",
                signals=sig_list + (["ANSWER_PATTERN"] if matches else []),
            )
    if "GUESS" in sig:
        return _result(
            q, is_correct=False, status=FOLLOWUP, code="M06", confidence=CONF_GUESS,
            evidence=f"{base_ev} The student said they guessed.{_quote(reasoning)}",
            explanation="A guess-based answer cannot be linked to a misconception.",
            signals=sig_list,
        )
    if pattern is not None:
        code, desc = pattern
        return _result(
            q, is_correct=False, status=FOLLOWUP, code=code, confidence=CONF_PATTERN_ONLY,
            evidence=f"{base_ev}{_quote(reasoning)} Answer pattern: the student most likely {desc}.",
            explanation=f"The answer is a known wrong-answer pattern consistent with the “{MISCONCEPTIONS[code]['name']}” category. "
            "However, a single answer is not conclusive evidence; it should be confirmed with reasoning or a follow-up question.",
            signals=sig_list + ["ANSWER_PATTERN"],
        )
    if "VALID_STRATEGY" in sig:
        return _result(
            q, is_correct=False, status=FOLLOWUP, code="M05", confidence=CONF_WEAK,
            evidence=f"{base_ev}{_quote(reasoning)}",
            explanation="The reasoning contains an appropriate strategy (common denominator/scaling) but the result is wrong; "
            "it may be a calculation error. Follow-up is needed to confirm.",
            signals=sig_list,
        )
    return _result(
        q, is_correct=False, status=UNKNOWN, code="M06", confidence=CONF_UNKNOWN,
        evidence=f"{base_ev}{_quote(reasoning)}",
        explanation="The answer did not match a known wrong-answer pattern; the cause of the error cannot be determined from the available data.",
        signals=sig_list,
    )


# ---------------------------------------------------------------------------
# Question type: represent (expressing a fraction from a visual model)
# ---------------------------------------------------------------------------
def _diagnose_represent(q: dict[str, Any], answer: str, reasoning: str | None) -> RuleDiagnosis:
    a_norm = normalize_text(answer)
    r = normalize_text(reasoning)
    parts, shaded = q["parts"], q["shaded"]
    correct = Fraction(shaded, parts)
    parsed = parse_fraction(answer)
    if parsed is None:
        return _empty_or_unparsed(q, answer, reasoning, a_norm + " " + r, empty=not a_norm)

    base_ev = f"Answer: {answer.strip()} (correct: {fmt(correct)})."
    if parsed.value == correct:
        return _result(
            q, is_correct=True, status=NO_ISSUE, code=None, confidence=CONF_CORRECT,
            evidence=f"The answer is correct: {answer.strip()}.{_quote(reasoning)}",
            explanation="No clear error was detected in this question.",
            signals=[],
        )

    patterns: list[tuple[Fraction, str]] = [(Fraction(parts, shaded), "swapped the numerator and the denominator")]
    if parts != shaded:
        patterns.insert(0, (Fraction(parts - shaded, parts), "expressed the unshaded part"))
        patterns.insert(1, (Fraction(shaded, parts - shaded), "compared the shaded pieces with the unshaded pieces instead of the whole (part-part relationship)"))
    pattern = next((desc for value, desc in patterns if value == parsed.value), None)

    if r and RE_GUESS.search(r):
        return _result(
            q, is_correct=False, status=FOLLOWUP, code="M06", confidence=CONF_GUESS,
            evidence=f"{base_ev} The student said they guessed.{_quote(reasoning)}",
            explanation="A guess-based answer cannot be linked to a misconception.",
            signals=["GUESS"],
        )
    if pattern is not None:
        supported = bool(r) and (RE_UNSHADED.search(r) is not None or "shaded" in r or "piece" in r or "part" in r)
        return _result(
            q, is_correct=False, status=LIKELY if supported else FOLLOWUP, code="M03",
            confidence=CONF_PATTERN_AND_REASON if supported else CONF_PATTERN_ONLY,
            evidence=f"{base_ev}{_quote(reasoning)} Answer pattern: the student {pattern}.",
            explanation="This answer is consistent with confusing the fraction's part-whole relationship (the numerator shows the "
            "selected parts, the denominator shows the number of equal parts in the whole)."
            + ("" if supported else " Since there is no reasoning, it should be confirmed with a follow-up question."),
            signals=["ANSWER_PATTERN"] + (["REASON_SUPPORTS"] if supported else []),
        )
    if r and RE_SLIP.search(r):
        return _result(
            q, is_correct=False, status=FOLLOWUP, code="M05", confidence=CONF_WEAK,
            evidence=f"{base_ev}{_quote(reasoning)}",
            explanation="The student states they made a calculation/writing error; follow-up is needed to confirm.",
            signals=["SLIP"],
        )
    return _result(
        q, is_correct=False, status=UNKNOWN, code="M06", confidence=CONF_UNKNOWN,
        evidence=f"{base_ev}{_quote(reasoning)}",
        explanation="The answer did not match a known pattern; the cause of the error cannot be determined.",
        signals=[],
    )


_HANDLERS = {"compare": _diagnose_compare, "add": _diagnose_add, "represent": _diagnose_represent}


def diagnose_answer(question_def: dict[str, Any], answer: str | None, reasoning: str | None) -> RuleDiagnosis:
    """Diagnoses a single student answer with rules, based on the question definition."""
    handler = _HANDLERS[question_def["kind"]]
    return handler(question_def, answer or "", reasoning)


def is_answer_correct(question_def: dict[str, Any], answer: str | None) -> bool:
    return diagnose_answer(question_def, answer, None).is_correct
