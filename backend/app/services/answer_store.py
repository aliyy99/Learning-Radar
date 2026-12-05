from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import StudentAnswer


def write_answer(
    db: Session, row: StudentAnswer | None, student_id: int, question_id: int, answer: str, reasoning: str | None
) -> StudentAnswer:
    if row is None:
        row = StudentAnswer(student_id=student_id, question_id=question_id, is_correct=False)
        db.add(row)
    elif row.answer != answer:
        row.is_correct = False  # the previous verdict no longer applies
    row.answer, row.reasoning = answer, reasoning
    return row


def replace_student_answers(db: Session, student_id: int, question_ids: set[int], items: list[dict]) -> int:
    """Makes the student's answers to these questions exactly the given items (a new paper replaces the old one)."""
    existing = {
        r.question_id: r
        for r in db.scalars(
            select(StudentAnswer).where(StudentAnswer.student_id == student_id, StudentAnswer.question_id.in_(question_ids))
        )
    }
    kept = set()
    for item in items:
        qid = item.get("question_id")
        answer = (item.get("answer") or "").strip()
        reasoning = (item.get("reasoning") or "").strip() or None
        if qid not in question_ids or qid in kept or not (answer or reasoning):
            continue
        existing[qid] = write_answer(db, existing.get(qid), student_id, qid, answer, reasoning)
        kept.add(qid)
    for qid, row in existing.items():
        if qid not in kept:
            db.delete(row)
    return len(kept)
