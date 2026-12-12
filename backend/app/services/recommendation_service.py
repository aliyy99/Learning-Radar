from collections import defaultdict

from ..models import Diagnosis, StudentAnswer
from . import statuses as st


def _followups(rows: list) -> list[dict]:
    """Activities saved before follow-up questions carried answers hold plain strings."""
    return [r if isinstance(r, dict) else {"question": str(r), "answer": "", "error_answer": ""} for r in rows or []]


def _message(kind: str, students: int, recurring: int, title: str) -> str:
    who = "1 student" if students == 1 else f"{students} students"
    if kind == "slip":
        return (
            f"{who} made this as a careless error, not a misunderstanding. "
            f"No reteaching is needed; the “{title}” routine helps them catch it in their own work."
        )
    if recurring == students:
        seen = f"{who} made this mistake in more than one question"
    elif recurring:
        seen = f"{who} made this mistake, {recurring} of them in more than one question"
    else:
        seen = f"{who} made this mistake"
    return f"{seen}. Work through “{title}” with them, then check with the follow-up questions."


def build_recommendations(
    categories: list[dict],
    rows: list[Diagnosis],
    answers: list[StudentAnswer],
    students: dict[int, dict],
    question_labels: dict[int, str],
) -> list[dict]:
    answer_of = {(a.student_id, a.question_id): a.answer for a in answers}
    by_code: dict[str, dict[int, list[Diagnosis]]] = defaultdict(lambda: defaultdict(list))
    for r in rows:
        if r.misconception_code and r.student_id in students:
            by_code[r.misconception_code][r.student_id].append(r)

    position = {qid: n for n, qid in enumerate(question_labels)}
    out = []
    for cat in categories:
        members = []
        for sid, diags in by_code[cat["code"]].items():
            diags.sort(key=lambda d: position.get(d.question_id, 0))
            members.append({
                **students[sid],
                "status": st.CONFIRMED if any(d.status == st.CONFIRMED for d in diags) else diags[0].status,
                "questions": [question_labels.get(d.question_id, "?") for d in diags],
                "example": diags[0].evidence,
                "example_answer": answer_of.get((sid, diags[0].question_id), ""),
            })
        if not members:
            continue
        members.sort(key=lambda m: (-st.STATUS_RANK[m["status"]], m["student_code"]))
        recurring = sum(1 for m in members if m["status"] == st.CONFIRMED)
        act = cat.get("activity") or {}
        title = act.get("title") or cat["name"]
        out.append({
            "misconception_code": cat["code"],
            "misconception_name": cat["name"],
            "description": cat.get("description", ""),
            "kind": cat.get("kind", "misconception"),
            "student_count": len(members),
            "recurring_count": recurring,
            "message": _message(cat.get("kind", "misconception"), len(members), recurring, title),
            "title": title,
            "method": act.get("method", ""),
            "duration_minutes": act.get("duration_minutes"),
            "materials": act.get("materials") or [],
            "steps": act.get("steps") or [],
            "followup_questions": _followups(act.get("followup_questions")),
            "students": members,
        })
    out.sort(key=lambda r: (r["kind"] == "slip", -r["recurring_count"], -r["student_count"]))
    return out
