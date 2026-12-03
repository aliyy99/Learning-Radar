from __future__ import annotations

import re
from dataclasses import dataclass

from .worksheet_text import fold, squash

_NAME_KEYS = {
    "ad soyad", "adı soyadı", "adi soyadi", "ad-soyad", "isim", "isim soyisim", "name", "full name",
    "student name", "öğrenci", "öğrenci adı", "öğrenci adı soyadı", "adı ve soyadı",
}
_FIRST_KEYS = {"ad", "adı", "adi", "first name", "isim"}
_SURNAME_KEYS = {"soyad", "soyadı", "soyadi", "soyisim", "surname", "last name"}
_CODE_KEYS = {
    "no", "numara", "numarası", "okul no", "okul numarası", "öğrenci no", "öğrenci numarası", "student no",
    "student number", "number", "code", "kod", "student code", "id",
}
_TITLE_WORDS = {
    "liste", "listesi", "sınıf", "sinif", "okul", "okulu", "müdürlüğü", "valiliği", "kaymakamlığı", "lisesi",
    "ortaokulu", "ilkokulu", "tarih", "sayfa", "page", "toplam", "list",
}
_GENDER_WORDS = {"erkek", "kız", "kiz", "male", "female"}
_CODE_TOKEN = re.compile(r"^[A-Za-z]{0,3}\d{1,8}$")
_NAME_TOKEN = re.compile(r"^[^\W\d_]+(?:['’\-][^\W\d_]+)*\.?$")
_LIST_NUMBER = re.compile(r"^\(?\d{1,3}\s*[.)\-]\s+")


@dataclass
class RosterEntry:
    name: str
    student_code: str


def _key(cell: str) -> str:
    return squash(fold(cell).replace(".", " ").replace(":", " "))


def _tr_title(name: str) -> str:
    def word(w: str) -> str:
        first = {"i": "İ", "ı": "I"}.get(w[0], w[0].upper())
        return first + fold(w[1:])

    def shouting(w: str) -> bool:
        # OCR often reads a capital "İ" as "i", so a mostly-uppercase word counts as uppercase.
        letters = [c for c in w if c.isalpha()]
        return len(letters) >= 2 and sum(c.isupper() for c in letters) >= 0.6 * len(letters)

    return " ".join(word(w) if shouting(w) else w for w in name.split())


def _cells(line: str) -> list[str] | None:
    for sep in ("\t", "|", ";"):
        if sep in line:
            return [c.strip() for c in line.split(sep)]
    if line.count(",") >= 1 and not re.search(r"\d,\d", line):
        return [c.strip() for c in line.split(",")]
    return None


def _header_map(cells: list[str]) -> dict[str, int] | None:
    keys = [_key(c) for c in cells]
    found: dict[str, int] = {}
    for i, k in enumerate(keys):
        if k in _NAME_KEYS and "name" not in found:
            found["name"] = i
        elif k in _SURNAME_KEYS:
            found["surname"] = i
        elif k in _FIRST_KEYS and "first" not in found:
            found["first"] = i
        elif k in _CODE_KEYS and "code" not in found:
            found["code"] = i
    if "first" in found and "surname" not in found and "name" not in found:
        found["name"] = found.pop("first")
    return found if ("name" in found or "first" in found) else None


def _looks_like_header(line: str) -> bool:
    k = " " + _key(line) + " "
    hits = sum(f" {w} " in k for w in _NAME_KEYS | _SURNAME_KEYS | {"öğrenci no", "okul no", "numara", "cinsiyet", "sıra", "s no"})
    return hits >= 2


def _from_tokens(text: str) -> RosterEntry | None:
    text = _LIST_NUMBER.sub("", text.strip())
    tokens = text.replace(",", " ").split()
    codes = [t for t in tokens if _CODE_TOKEN.match(t)]
    names = [t for t in tokens if _NAME_TOKEN.match(t)]
    if len(names) >= 3 and fold(names[-1]) in _GENDER_WORDS:
        names = names[:-1]
    if not names or len(names) > 5 or sum(len(n) for n in names) < 3:
        return None
    if any(fold(n).strip(".") in _TITLE_WORDS for n in names):
        return None
    stray = [t for t in tokens if t not in codes and t not in names and fold(t) not in _GENDER_WORDS]
    if any(re.search(r"[^\W\d_]", t) for t in stray):
        return None
    # A short leading number is usually the row number ("1 1234 Ali Kaya"); the longest number is the student no.
    code = max(reversed(codes), key=len) if codes else ""
    return RosterEntry(_tr_title(" ".join(names))[:100], code[:20])


def parse_roster(text: str) -> list[RosterEntry]:
    entries: list[RosterEntry] = []
    header: dict[str, int] | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        cells = _cells(line)
        if cells is not None and header is None and (h := _header_map(cells)):
            header = h
            continue
        if cells is not None and header is not None:
            def cell(key: str) -> str:
                i = header.get(key)
                return cells[i].strip() if i is not None and i < len(cells) else ""

            name = cell("name") or " ".join(filter(None, [cell("first"), cell("surname")]))
            name = squash(name)
            if name and re.search(r"[^\W\d_]{2}", name):
                entries.append(RosterEntry(_tr_title(name)[:100], cell("code")[:20]))
            continue
        if _looks_like_header(line):
            continue
        entry = _from_tokens(" ".join(cells) if cells else line)
        if entry:
            entries.append(entry)

    unique, seen = [], set()
    for e in entries:
        key = ("code", fold(e.student_code)) if e.student_code else ("name", fold(e.name))
        if key not in seen:
            seen.add(key)
            unique.append(e)
    return unique
