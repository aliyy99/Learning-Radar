"""Deterministic stand-ins for the LLM (no network calls)."""

import json
import re

from app.services.ai_service import LLMProvider

# Reasoning keyword -> category name the fake "LLM" assigns
KEYWORD_CATEGORIES = [
    (re.compile(r"denominator|bottom", re.I), "Adds or compares only the denominators"),
    (re.compile(r"numerator|top", re.I), "Compares only the numerators"),
]
GENERAL = "Unclear strategy"


def _norm(s: str) -> str:
    return re.sub(r"\s+", "", s or "").lower()


def keyword_response(user_prompt: str) -> dict:
    """Builds a valid LLM response for a batch: correct if the answer equals the correct answer; wrong answers are
    categorized by reasoning keywords. Existing categories are reused by name, new ones get next_category_code+."""
    req = json.loads(user_prompt)
    existing = {c["name"]: c["code"] for c in req["existing_categories"]}
    next_n = int(req["next_category_code"][1:])
    new_categories, diagnoses = [], []

    def code_for(name):
        nonlocal next_n
        if name not in existing:
            existing[name] = f"C{next_n}"
            next_n += 1
            new_categories.append({
                "code": existing[name], "name": name, "description": f"{name} (description)",
                "activity_title": f"Activity for {name}", "method": "Concrete models", "duration_minutes": 15,
                "materials": ["Fraction strips"], "steps": ["Step 1", "Step 2", "Step 3"],
                "followup_questions": ["Follow-up question?"],
            })
        return existing[name]

    for a in req["student_answers"]:
        correct = _norm(a["answer"]) == _norm(req["correct_answer"])
        reasoning = a["reasoning"]
        if correct:
            d = {"is_correct": True, "status": "no_issue_detected", "category_code": None}
        else:
            name = next((n for rx, n in KEYWORD_CATEGORIES if rx.search(reasoning)), None)
            if name:
                d = {"is_correct": False, "status": "likely_misconception", "category_code": code_for(name)}
            else:
                d = {"is_correct": False, "status": "needs_followup", "category_code": code_for(GENERAL)}
        diagnoses.append({
            "student_id": a["student_id"], **d,
            "evidence": f"Answer: {a['answer']}.", "explanation": "Fake explanation.",
            "confidence": 0.7, "recommended_intervention": "Fake recommendation.",
        })
    return {"question_id": req["question_id"], "new_categories": new_categories, "diagnoses": diagnoses}


class KeywordLLM(LLMProvider):
    name = "fake"

    def __init__(self):
        self.prompts: list[str] = []

    def complete_json(self, system_prompt, user_prompt, deadline=None):
        self.prompts.append(user_prompt)
        return json.dumps(keyword_response(user_prompt))


class Fixed(LLMProvider):
    """Always returns the same text."""

    name = "fixed"

    def __init__(self, payload: str):
        self.payload = payload
        self.calls = 0
        self.prompts: list[str] = []

    def complete_json(self, system_prompt, user_prompt, deadline=None):
        self.calls += 1
        self.prompts.append(user_prompt)
        return self.payload


def batch_payload(diagnoses=None, new_categories=None, question_id="Q1") -> str:
    """A valid one-answer response, with overridable diagnoses/categories."""
    if diagnoses is None:
        diagnoses = [diag()]
    return json.dumps({"question_id": question_id, "new_categories": new_categories or [], "diagnoses": diagnoses})


def diag(**over) -> dict:
    base = {
        "student_id": "A01", "is_correct": False, "status": "likely_misconception", "category_code": "C1",
        "evidence": "The student added the denominators.", "explanation": "Possible confusion about the addition rule.",
        "confidence": 0.7, "recommended_intervention": "Fraction strips.",
    }
    base.update(over)
    return base


def category(**over) -> dict:
    base = {
        "code": "C1", "name": "Adds denominators", "description": "Adds numerators and denominators separately.",
        "activity_title": "Fraction strips", "method": "Concrete models", "duration_minutes": 20,
        "materials": ["Strips"], "steps": ["a", "b", "c"], "followup_questions": ["2/7 + 3/7 = ?"],
    }
    base.update(over)
    return base
