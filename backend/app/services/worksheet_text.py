from __future__ import annotations

import re
from dataclasses import dataclass, field

# "1)12+7" is question 1 (OCR often drops the space), but "1.5", "1-2" and "1:3" are numbers, not questions.
_NUMBERED = re.compile(r"^\s*\(?\s*(?:s\s*)?(\d{1,2})\s*(?:\)|[.\-:](?![\d/]))\s*(.*)$", re.I)
_SORU = re.compile(r"^\s*(?:soru|question)\s*(\d{1,2})\b\s*[.):\-]?\s*(.*)$", re.I)
_SORU_BARE = re.compile(r"^\s*(?:soru|question)\s*[:.\-]\s*(.*)$", re.I)
_KEY_HEADER = re.compile(r"^\s*(?:cevap\s*anahtar[ıi]|cevaplar|yan[ıi]tlar|answer\s*key|answers)\b\s*:?\s*(.*)$", re.I)
_KEY_PAIR = re.compile(r"(\d{1,2})\s*[.)\-:=]\s*([^\s,;]+)")
ANSWER_LINE = re.compile(r"^\s*(?:do[gğ]ru\s+)?(?:cevap|yan[ıi]t|sonu[cç]|answer|c)\s*[:=]\s*(.+?)\s*$", re.I)
INLINE_ANSWER = re.compile(r"\(\s*(?:cevap|yan[ıi]t|answer)\s*:\s*([^)]+?)\s*\)\s*$", re.I)


def fold(s: str) -> str:
    """Turkish-aware lowercase that keeps string length, so indexes still match the original."""
    return s.replace("İ", "i").replace("I", "ı").lower()


def squash(s: str) -> str:
    return " ".join(s.split())


@dataclass
class Block:
    number: int
    lines: list[str] = field(default_factory=list)


@dataclass
class Segmented:
    preamble: list[str]
    blocks: list[Block]
    answer_key: dict[int, str]


def question_start(line: str, last: int | None) -> tuple[int, str] | None:
    m = _SORU.match(line) or _NUMBERED.match(line)
    if m:
        return int(m.group(1)), m.group(2).strip()
    m = _SORU_BARE.match(line)
    return ((last or 0) + 1, m.group(1).strip()) if m else None


def follows(number: int, last: int | None) -> bool:
    # Numbers must go up (a skipped one is tolerated): "3." inside question 5 is data, not a new question.
    return number <= 3 if last is None else last < number <= last + 2


def segment(text: str) -> Segmented:
    preamble: list[str] = []
    blocks: list[Block] = []
    key_lines: list[str] = []
    in_key = False
    for raw in text.splitlines():
        line = squash(raw)
        if not line:
            continue
        if in_key:
            key_lines.append(line)
            continue
        key = _KEY_HEADER.match(line)
        if key:
            in_key = True
            key_lines.append(key.group(1))
            continue
        last = blocks[-1].number if blocks else None
        start = question_start(line, last)
        if start and follows(start[0], last):
            blocks.append(Block(start[0], [start[1]] if start[1] else []))
        elif blocks:
            blocks[-1].lines.append(line)
        else:
            preamble.append(line)
    answer_key: dict[int, str] = {}
    for m in _KEY_PAIR.finditer(" ".join(key_lines)):
        answer_key.setdefault(int(m.group(1)), m.group(2).strip(".,;"))
    return Segmented(preamble, blocks, answer_key)
