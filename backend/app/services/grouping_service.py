"""Grouping students by their learning needs in this assessment (PRD 4.6).

A group is not a fixed trait of the student; it is ONLY the learning need in this assessment.
A student can appear in more than one group.
"""

from collections import defaultdict
from typing import Any, Iterable

from . import rule_engine as re_

GROUP_DEFS: list[dict[str, Any]] = [
    {"key": "addition", "title": "Adding fractions and common denominators", "codes": ["M01", "M04"]},
    {"key": "comparison", "title": "Comparing fractions", "codes": ["M02"]},
    {"key": "magnitude", "title": "Basic fraction concept and magnitude", "codes": ["M03"]},
    {"key": "arithmetic", "title": "Arithmetic error", "codes": ["M05"]},
    {"key": "needs_info", "title": "More information needed (cause undetermined)", "codes": ["M06"]},
]

# Status order from strongest to weakest
STATUS_RANK = {re_.CONFIRMED: 4, re_.LIKELY: 3, re_.FOLLOWUP: 2, re_.UNKNOWN: 1, re_.NO_ISSUE: 0}


def strongest_status_by_code(diagnoses: Iterable[dict]) -> dict[Any, dict[str, str]]:
    """{student_id: {code: strongest status}} — excluding no_issue rows."""
    out: dict[Any, dict[str, str]] = defaultdict(dict)
    for d in diagnoses:
        code = d.get("misconception_code")
        if not code or d["status"] == re_.NO_ISSUE:
            continue
        cur = out[d["student_id"]].get(code)
        if cur is None or STATUS_RANK[d["status"]] > STATUS_RANK[cur]:
            out[d["student_id"]][code] = d["status"]
    return out


def build_groups(students: list[dict], diagnoses: list[dict]) -> list[dict]:
    """students: [{id, name, student_code}], diagnoses: [{student_id, misconception_code, status}]"""
    analyzed_ids = {d["student_id"] for d in diagnoses}
    strongest = strongest_status_by_code(diagnoses)
    by_id = {s["id"]: s for s in students}

    groups = []
    for g in GROUP_DEFS:
        members = []
        for sid, codes in strongest.items():
            matched = {c: st for c, st in codes.items() if c in g["codes"]}
            if not matched:
                continue
            best = max(matched.values(), key=STATUS_RANK.__getitem__)
            s = by_id.get(sid, {"id": sid, "name": "?", "student_code": "?"})
            members.append({**s, "status": best, "codes": sorted(matched)})
        members.sort(key=lambda m: (-STATUS_RANK[m["status"]], m["student_code"]))
        groups.append({**g, "students": members, "count": len(members)})

    no_issue = [
        {**by_id[sid], "status": re_.NO_ISSUE, "codes": []}
        for sid in sorted(analyzed_ids, key=lambda i: by_id.get(i, {}).get("student_code", ""))
        if sid in by_id and sid not in strongest
    ]
    groups.append(
        {"key": "no_issue", "title": "No clear error detected", "codes": [], "students": no_issue, "count": len(no_issue)}
    )
    return groups
