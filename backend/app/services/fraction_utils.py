"""Parsing student answers into fraction values, and text normalization."""

import re
import unicodedata
from dataclasses import dataclass
from fractions import Fraction


def normalize_text(text: str | None) -> str:
    """Lowercases, strips diacritics and apostrophes, collapses whitespace.

    "I didn't change it" -> "i didnt change it"
    """
    if not text:
        return ""
    t = unicodedata.normalize("NFKD", text.lower())
    t = "".join(ch for ch in t if not unicodedata.combining(ch)).replace("ı", "i")
    t = re.sub(r"['’`´]", "", t)
    t = t.replace("×", "x").replace("÷", "/")
    t = re.sub(r"\s+", " ", t)
    return t.strip()


@dataclass(frozen=True)
class ParsedFraction:
    value: Fraction
    numerator: int | None = None  # as the student wrote it (not simplified)
    denominator: int | None = None


_FRACTION_RE = re.compile(r"(?<![\d/])(?<!\d[,.])(\d+)\s*/\s*(\d+)(?![\d/])(?![,.]\d)")
_MIXED_RE = re.compile(r"^(\d+)\s+(?:and\s+)?(\d+)\s*/\s*(\d+)$")
_DECIMAL_RE = re.compile(r"^(\d+)[.,](\d+)$")
_INT_RE = re.compile(r"^\d+$")


def parse_fraction(raw: str | None) -> ParsedFraction | None:
    """Parses a single fraction answer: "3/5", "3 / 5", "0.6", "1 and 1/2", "1 1/2", "2".

    Returns None if it cannot be parsed.
    """
    t = normalize_text(raw).rstrip(".")
    if not t:
        return None
    if m := _MIXED_RE.match(t):
        whole, n, d = (int(x) for x in m.groups())
        if d == 0:
            return None
        return ParsedFraction(Fraction(whole) + Fraction(n, d), whole * d + n, d)
    if m := re.fullmatch(r"(\d+)\s*/\s*(\d+)", t):
        n, d = int(m.group(1)), int(m.group(2))
        if d == 0:
            return None
        return ParsedFraction(Fraction(n, d), n, d)
    if m := _DECIMAL_RE.match(t):
        return ParsedFraction(Fraction(f"{m.group(1)}.{m.group(2)}"))
    if _INT_RE.match(t):
        return ParsedFraction(Fraction(int(t)), int(t), 1)
    return None


def find_fractions(text: str | None) -> list[ParsedFraction]:
    """Finds all a/b fractions occurring in a text (e.g. "3/5 is bigger")."""
    out: list[ParsedFraction] = []
    for m in _FRACTION_RE.finditer(normalize_text(text)):
        n, d = int(m.group(1)), int(m.group(2))
        if d:
            out.append(ParsedFraction(Fraction(n, d), n, d))
    return out


_STANDALONE_INT_RE = re.compile(r"(?<![\d/])(?<!\d[,.])(\d+)(?![\d/])(?![,.]\d)(?!\s*/\s*\d)")


def standalone_integers(text: str | None) -> set[int]:
    """Integers that are not part of a fraction or decimal ("4 is bigger than 3" -> {4, 3})."""
    return {int(x) for x in _STANDALONE_INT_RE.findall(normalize_text(text))}


def fmt(f: Fraction) -> str:
    return str(f.numerator) if f.denominator == 1 else f"{f.numerator}/{f.denominator}"
