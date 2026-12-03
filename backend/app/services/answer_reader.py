from __future__ import annotations

import re
from difflib import SequenceMatcher

from .contracts import ExtractedAnswer, StudentPaperOutput
from .documents import DocumentContent
from .ocr import page_texts
from .worksheet_text import ANSWER_LINE, fold, segment, squash

_CODE_WORDS = r"(?:okul\s*no|[öo][gğ]renci\s*no|numara(?:s[ıi])?|no|number|s[ıi]n[ıi]f[ıi]?|class)"
_NAME = re.compile(
    r"\b(?:ad[ıi]?(?:\s*-?\s*soyad[ıi]?)?|isim|[öo][gğ]renci(?:nin)?\s*ad[ıi]?|name)\s*[:\-]\s*(.+)", re.I
)
_CODE = re.compile(r"\b(?:okul\s*no|[öo][gğ]renci\s*no|numara(?:s[ıi])?|no|number)\s*[:.\-]?\s*([A-Za-z]{0,3}\d{1,8})\b", re.I)


def _header(lines: list[str]) -> tuple[str, str]:
    name = code = ""
    for line in lines:
        if not name and (m := _NAME.search(line)):
            name = re.split(rf"\s+{_CODE_WORDS}\b", m.group(1), maxsplit=1, flags=re.I)[0]
            name = re.sub(r"[.…_]{2,}", " ", name).strip(" .:-")
            if not re.search(r"[^\W\d_]{2}", name):
                name = ""
        if not code and (m := _CODE.search(line)):
            code = m.group(1)
    return name, code


def _remove_printed(line: str, question_lines: list[str]) -> str:
    """The student's part of a line: "" if it is printed question text, the rest if it starts with it."""
    f = fold(line)
    for q in question_lines:
        if len(f) >= 8 and f in q:
            return ""
        blocks = [b for b in SequenceMatcher(None, f, q, autojunk=False).get_matching_blocks() if b.size]
        if not blocks or blocks[0].a > 2:
            continue
        if sum(b.size for b in blocks) >= max(6, 0.7 * len(q.rstrip(" =?_."))):
            end = blocks[-1].a + blocks[-1].size
            return line[end:].strip(" =?:_.")
    return line


def _final_answer(work: list[str]) -> tuple[str, str]:
    for i, line in enumerate(work):
        if m := ANSWER_LINE.match(line):
            return m.group(1), " ; ".join(work[:i] + work[i + 1 :])
    if len(work) == 1 and "=" not in work[0]:
        return work[0], ""
    last = work[-1]
    answer = last.rsplit("=", 1)[1].strip() if "=" in last else last
    return answer or last, " ; ".join(work)


def parse_student_paper(text: str, questions: list[dict]) -> StudentPaperOutput:
    texts = {q["question_id"]: q.get("question", "") for q in questions}
    seg = segment(text)
    blocks = [(b.number, b.lines) for b in seg.blocks]
    notes = []
    if not blocks and len(questions) == 1:
        blocks = [(1, seg.preamble[1:] if len(seg.preamble) > 1 else seg.preamble)]
    elif not blocks:
        notes.append("No question numbers were found on the paper.")
    name, code = _header(seg.preamble[:8] or text.splitlines()[:5])

    answers = []
    for number, lines in blocks:
        qid = f"Q{number}"
        if qid not in texts:
            continue
        question_lines = [fold(squash(x)) for x in texts[qid].splitlines() if x.strip()]
        work = [w for w in (_remove_printed(squash(line), question_lines) for line in lines) if w]
        if not work:
            continue
        answer, reasoning = _final_answer(work)
        answers.append(ExtractedAnswer(question_id=qid, answer=answer, reasoning=reasoning))
    return StudentPaperOutput(student_name=name, student_code=code, answers=answers, notes=" ".join(notes))


class RuleAnswerReader:
    name = "rules+ocr"

    def read_answers(
        self, content: DocumentContent, questions: list[dict], *, subject: str, topic: str, grade: int | None
    ) -> StudentPaperOutput:
        out = parse_student_paper("\n".join(page_texts(content)), questions)
        if content.image_pages:
            out.notes = " ".join(filter(None, [out.notes, "Handwriting was read with OCR; check the answers."]))
        return out
