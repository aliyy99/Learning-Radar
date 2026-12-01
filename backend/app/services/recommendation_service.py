"""Actionable teaching activities per error category (PRD Screen 6).

The activity for each category is written by the LLM when it creates the category during the analysis.
"""


def build_recommendations(
    student_counts: dict[str, dict[str, int]], categories: list[dict], class_name: str
) -> list[dict]:
    """student_counts: {code: {"confirmed": n, "likely": n, "followup": n, "total": n}}
    categories: [{code, name, description, activity: {title, method, duration_minutes, materials, steps, followup_questions}}]"""
    by_code = {c["code"]: c for c in categories}
    out = []
    for code, counts in sorted(student_counts.items(), key=lambda kv: -kv[1].get("total", 0)):
        total = counts.get("total", 0)
        cat = by_code.get(code)
        if total == 0 or cat is None:
            continue
        act = cat.get("activity") or {}
        title = act.get("title") or cat["name"]
        strong = counts.get("confirmed", 0) + counts.get("likely", 0)
        if strong:
            msg = (
                f"In class {class_name}, {strong} student(s) show a possible pattern consistent with “{cat['name']}”"
                + (f" (additional follow-up is recommended for {counts['followup']} student(s))" if counts.get("followup") else "")
                + f". The “{title}” activity is recommended for these students."
            )
        else:
            msg = (
                f"In class {class_name}, the answers of {total} student(s) point to a possible “{cat['name']}”, "
                "but the evidence is not yet sufficient. Confirming with follow-up questions first is recommended."
            )
        out.append(
            {
                "misconception_code": code,
                "misconception_name": cat["name"],
                "description": cat.get("description", ""),
                "student_count": total,
                "strong_evidence_count": strong,
                "followup_count": counts.get("followup", 0),
                "message": msg,
                "title": title,
                "method": act.get("method", ""),
                "duration_minutes": act.get("duration_minutes"),
                "materials": act.get("materials") or [],
                "steps": act.get("steps") or [],
                "followup_questions": act.get("followup_questions") or [],
            }
        )
    return out
