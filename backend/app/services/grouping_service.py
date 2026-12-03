from collections import defaultdict
from typing import Any, Iterable

from . import statuses as st
from .statuses import STATUS_RANK

NEEDS_INFO_KEY = "needs_info"
NO_ISSUE_KEY = "no_issue"


def strongest_status_by_code(diagnoses: Iterable[dict]) -> dict[Any, dict[str, str]]:
    out: dict[Any, dict[str, str]] = defaultdict(dict)
    for d in diagnoses:
        code = d.get("misconception_code")
        if not code or d["status"] == st.NO_ISSUE:
            continue
        cur = out[d["student_id"]].get(code)
        if cur is None or STATUS_RANK[d["status"]] > STATUS_RANK[cur]:
            out[d["student_id"]][code] = d["status"]
    return out


def students_needing_info(diagnoses: Iterable[dict]) -> dict[Any, str]:
    out: dict[Any, str] = {}
    for d in diagnoses:
        if d.get("misconception_code") or d["status"] == st.NO_ISSUE:
            continue
        cur = out.get(d["student_id"])
        if cur is None or STATUS_RANK[d["status"]] > STATUS_RANK[cur]:
            out[d["student_id"]] = d["status"]
    return out


def build_groups(students: list[dict], diagnoses: list[dict], categories: list[dict]) -> list[dict]:
    analyzed_ids = {d["student_id"] for d in diagnoses}
    strongest = strongest_status_by_code(diagnoses)
    unclear = students_needing_info(diagnoses)
    by_id = {s["id"]: s for s in students}

    def member(sid, status, codes):
        return {**by_id.get(sid, {"id": sid, "name": "?", "student_code": "?"}), "status": status, "codes": codes}

    def finish(key, title, codes, members):
        members.sort(key=lambda m: (-STATUS_RANK[m["status"]], m["student_code"]))
        return {"key": key, "title": title, "codes": codes, "students": members, "count": len(members)}

    groups = []
    for c in categories:
        members = [member(sid, codes[c["code"]], [c["code"]]) for sid, codes in strongest.items() if c["code"] in codes]
        groups.append(finish(c["code"], c["name"], [c["code"]], members))
    groups.append(
        finish(
            NEEDS_INFO_KEY,
            "More information needed (cause undetermined)",
            [],
            [member(sid, status, []) for sid, status in unclear.items()],
        )
    )
    no_issue = [
        member(sid, st.NO_ISSUE, [])
        for sid in analyzed_ids
        if sid in by_id and sid not in strongest and sid not in unclear
    ]
    groups.append(finish(NO_ISSUE_KEY, "No clear error detected", [], no_issue))
    return groups
