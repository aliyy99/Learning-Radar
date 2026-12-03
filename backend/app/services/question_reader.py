from __future__ import annotations

from . import arithmetic
from .contracts import ExtractedQuestion, QuestionsOutput
from .documents import DocumentContent
from .ocr import page_texts
from .worksheet_text import ANSWER_LINE, INLINE_ANSWER, segment


def parse_questions(text: str) -> QuestionsOutput:
    seg = segment(text)
    questions = []
    for block in seg.blocks:
        lines, answer = [], ""
        for line in block.lines:
            m = ANSWER_LINE.match(line)
            if m:
                answer = answer or m.group(1)
                continue
            inline = INLINE_ANSWER.search(line)
            if inline:
                answer = answer or inline.group(1)
                line = line[: inline.start()].rstrip()
            if line:
                lines.append(line)
        question_text = "\n".join(lines).strip()
        if not question_text:
            continue
        answer = answer or seg.answer_key.get(block.number, "")
        source = "on_page" if answer else "unknown"
        if not answer:
            solved = arithmetic.solve(question_text)
            if solved:
                answer, source = solved, "solved"
        questions.append(ExtractedQuestion(question_text=question_text, correct_answer=answer, answer_source=source))
    return QuestionsOutput(questions=questions)


class RuleQuestionReader:
    name = "rules+ocr"

    def read_questions(self, content: DocumentContent, *, subject: str, topic: str, grade: int | None) -> QuestionsOutput:
        out = parse_questions("\n".join(page_texts(content)))
        notes = []
        if content.image_pages:
            notes.append("Scanned pages and photos were read with OCR; check the questions.")
        if out.questions and not any(q.answer_source == "on_page" for q in out.questions):
            notes.append("No answer key was found in the document.")
        out.notes = " ".join(notes)
        return out
