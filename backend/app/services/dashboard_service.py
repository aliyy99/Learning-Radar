"""Data aggregation for the diagnosis dashboard (PRD Screens 4 and 6)."""

from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Assessment, Diagnosis, StudentAnswer
from . import statuses as ST
from .grouping_service import NEEDS_INFO_KEY, build_groups, strongest_status_by_code, students_needing_info
from .statuses import STATUS_RANK
from .recommendation_service import build_recommendations

DISCLAIMERS = [
    "Diagnoses are hypotheses about possible misconceptions, not definitive judgments. The final decision belongs to the teacher.",
    "Error categories and confidence scores are produced by AI for this assessment; they are estimates, not measured diagnostic accuracy.",
    "Groups are not a permanent trait of the student; they only show the learning need in this assessment.",
]

_STATUS_KEY = {ST.CONFIRMED: "confirmed", ST.LIKELY: "likely", ST.FOLLOWUP: "followup"}


def diagnosis_rows(db: Session, assessment: Assessment) -> list[Diagnosis]:
    q_ids = [q.id for q in assessment.questions]
    return list(db.scalars(select(Diagnosis).where(Diagnosis.question_id.in_(q_ids))).all())


def build_dashboard(db: Session, assessment: Assessment) -> dict:
    questions = list(assessment.questions)
    q_by_id = {q.id: q for q in questions}
    students = [{"id": s.id, "name": s.name, "student_code": s.student_code} for s in assessment.school_class.students]
    s_by_id = {s["id"]: s for s in students}

    rows = diagnosis_rows(db, assessment)
    categories = [
        {"code": c.code, "name": c.name, "description": c.description, "activity": c.activity or {}}
        for c in assessment.categories
    ]
    cat_name = {c["code"]: c["name"] for c in categories}
    answers = db.scalars(select(StudentAnswer).where(StudentAnswer.question_id.in_(q_by_id.keys()))).all()
    answered_students = {a.student_id for a in answers}

    diag_dicts = [
        {
            "student_id": r.student_id,
            "question_id": r.question_id,
            "misconception_code": r.misconception_code,
            "status": r.status,
            "confidence": r.confidence,
            "source": r.source,
        }
        for r in rows
    ]
    analyzed = sorted({d["student_id"] for d in diag_dicts})
    analyzed_set = set(analyzed)
    strongest = strongest_status_by_code(diag_dicts)
    unclear = students_needing_info(diag_dicts)

    # Misconception distribution — at the student level, by strongest status
    dist: dict[str, dict[str, int]] = {c: {"confirmed": 0, "likely": 0, "followup": 0, "unknown": 0, "total": 0} for c in cat_name}
    for codes in strongest.values():
        for code, st in codes.items():
            if code not in dist:
                continue
            key = _STATUS_KEY.get(st, "unknown")
            dist[code][key] += 1
            dist[code]["total"] += 1
    distribution = [{"code": c, "name": cat_name[c], **dist[c]} for c in cat_name]

    # Success map per question / concept
    by_q: dict[int, list[dict]] = defaultdict(list)
    for d in diag_dicts:
        by_q[d["question_id"]].append(d)
    correct_set = {(a.student_id, a.question_id) for a in answers if a.is_correct}
    correct_by_q: dict[int, int] = defaultdict(int)
    for a in answers:
        if a.is_correct and a.student_id in analyzed_set:
            correct_by_q[a.question_id] += 1
    question_stats = []
    for q in questions:
        ds = by_q.get(q.id, [])
        code_counts: dict[str, int] = defaultdict(int)
        for d in ds:
            if d["misconception_code"] and d["status"] != ST.NO_ISSUE:
                code_counts[d["misconception_code"]] += 1
        total = len(ds)
        question_stats.append(
            {
                "question_id": q.id,
                "label": f"Q{q.order}",
                "question_text": q.question_text,
                "concept": q.concept,
                "correct_answer": q.correct_answer,
                "total": total,
                "correct": correct_by_q.get(q.id, 0),
                "success_rate": round(correct_by_q.get(q.id, 0) / total, 3) if total else None,
                "flagged_correct": sum(1 for d in ds if d["status"] != ST.NO_ISSUE and (d["student_id"], d["question_id"]) in correct_set),
                "misconceptions": [
                    {"code": c, "name": cat_name.get(c, c), "count": n}
                    for c, n in sorted(code_counts.items(), key=lambda kv: -kv[1])
                ],
            }
        )

    # Student × question matrix
    matrix: dict[int, dict[int, dict]] = defaultdict(dict)
    for r in rows:
        matrix[r.student_id][r.question_id] = {
            "diagnosis_id": r.id,
            "status": r.status,
            "misconception_code": r.misconception_code,
            "confidence": r.confidence,
        }
    student_rows = []
    for sid in analyzed:
        s = s_by_id.get(sid)
        if not s:
            continue
        cells = []
        for q in questions:
            cell = matrix[sid].get(q.id, {"status": ST.UNKNOWN, "misconception_code": None, "confidence": None})
            cells.append({"question_id": q.id, "is_correct": (sid, q.id) in correct_set, **cell})
        codes = strongest.get(sid, {})
        candidates = list(codes.values()) + ([unclear[sid]] if sid in unclear else [])
        top = max(candidates, key=STATUS_RANK.__getitem__) if candidates else ST.NO_ISSUE
        student_rows.append(
            {
                **s,
                "correct_count": sum(1 for c in cells if c["is_correct"]),
                "question_count": len(questions),
                "overall_status": top,
                "findings": [
                    {"code": c, "name": cat_name.get(c, c), "status": st}
                    for c, st in sorted(codes.items(), key=lambda kv: -STATUS_RANK[kv[1]])
                ],
                "cells": cells,
            }
        )

    groups = build_groups(students, diag_dicts, categories)
    no_issue_count = next(g["count"] for g in groups if g["key"] == "no_issue")
    unclear_count = next(g["count"] for g in groups if g["key"] == NEEDS_INFO_KEY)
    followup_students = {d["student_id"] for d in diag_dicts if d["status"] in (ST.FOLLOWUP, ST.UNKNOWN)}
    total_answers = len(answers)
    total_correct = sum(1 for a in answers if a.is_correct)
    not_analyzed = sum(1 for d in diag_dicts if d["source"] == "failed")
    last = max((r.created_at for r in rows), default=None)

    return {
        "assessment": {
            "id": assessment.id,
            "title": assessment.title,
            "subject": assessment.subject,
            "topic": assessment.topic,
            "learning_objective": assessment.learning_objective,
            "class_id": assessment.class_id,
            "class_name": assessment.school_class.name,
        },
        "has_results": bool(rows),
        "summary": {
            "class_size": len(students),
            "students_with_answers": len(answered_students),
            "analyzed_students": len(analyzed),
            "no_issue_students": no_issue_count,
            "students_with_findings": len(strongest),
            "students_unclear": unclear_count,
            "not_analyzed_answers": not_analyzed,
            "students_needing_followup": len(followup_students),
            "overall_success_rate": round(total_correct / total_answers, 3) if total_answers else None,
            "analysis_mode": "llm",
            "analyzed_at": last.isoformat() if last else None,
        },
        "distribution": distribution,
        "question_stats": question_stats,
        "groups": groups,
        "students": student_rows,
        "categories": categories,
        "recommendations": build_recommendations(dist, categories, assessment.school_class.name),
        "disclaimers": DISCLAIMERS,
    }

