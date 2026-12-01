import json

from app.data.demo_answers import DEMO_STUDENTS
from app.data.question_bank import QUESTION_BANK
from app.services import rule_engine as re_
from app.services.ai_service import AIService, LLMProvider
from app.services.diagnosis_engine import DiagnosisInput, diagnose_items
from app.services.grouping_service import build_groups


def demo_inputs():
    out = []
    for s in DEMO_STUDENTS:
        for q in QUESTION_BANK:
            a, r = s["answers"][q["bank_key"]]
            out.append(DiagnosisInput(s["student_code"], q["bank_key"], q["label"], q, a, r))
    return out


def by_student(items):
    res = {}
    for it in items:
        res.setdefault(it.student_ref, []).append(it)
    return res


def test_cross_question_pattern_is_confirmed():
    items = by_student(diagnose_items(demo_inputs()))
    s012 = [i for i in items["S012"] if i.misconception_code == "M04"]
    assert len(s012) == 2 and all(i.status == re_.CONFIRMED for i in s012)
    assert "2 different questions" in s012[0].evidence


def test_single_question_pattern_is_not_confirmed():
    items = by_student(diagnose_items(demo_inputs()))
    s014 = [i for i in items["S014"] if i.misconception_code]
    assert [i.status for i in s014] == [re_.FOLLOWUP]


def test_m06_never_confirmed():
    items = diagnose_items(demo_inputs())
    assert not any(i.misconception_code == "M06" and i.status == re_.CONFIRMED for i in items)


def test_demo_dataset_matches_design_targets():
    """Verifies the DESIGN targets of the demo dataset (PRD Section 13) — not a claim about real analysis."""
    items = diagnose_items(demo_inputs())
    students = [{"id": s["student_code"], "name": s["name"], "student_code": s["student_code"]} for s in DEMO_STUDENTS]
    diags = [{"student_id": i.student_ref, "misconception_code": i.misconception_code, "status": i.status} for i in items]
    groups = {g["key"]: g for g in build_groups(students, diags)}
    assert groups["no_issue"]["count"] == 10
    assert groups["addition"]["count"] == 8
    assert groups["comparison"]["count"] == 7
    assert groups["magnitude"]["count"] == 5
    # A student can be in more than one group (S025: comparison + arithmetic error)
    assert "S025" in {m["id"] for m in groups["arithmetic"]["students"]}
    assert "S025" in {m["id"] for m in groups["comparison"]["students"]}


def test_all_demo_diagnoses_have_evidence():
    for it in diagnose_items(demo_inputs()):
        assert it.evidence and it.explanation and it.status in re_.STATUSES
        assert it.source == "rule"


# --- LLM layer integration ---
class FakeLLM(LLMProvider):
    name = "fake"

    def __init__(self, payload):
        self.payload = payload
        self.prompts = []

    def complete_json(self, system_prompt, user_prompt, deadline=None):
        self.prompts.append(user_prompt)
        return self.payload


def _one(q_index, answer, reasoning):
    q = QUESTION_BANK[q_index]
    return [DiagnosisInput("Jane RealName", q["bank_key"], q["label"], q, answer, reasoning)]


def test_llm_refines_uncertain_rule_result():
    payload = json.dumps({
        "student_id": "A01", "question_id": "Q2", "misconception_code": "M04",
        "evidence": "Somehow combined the denominators as well.", "explanation": "Possible confusion about the addition rule.",
        "confidence": 0.6, "status": "likely_misconception", "recommended_intervention": "Fraction strips.",
    })
    llm = FakeLLM(payload)
    items = diagnose_items(_one(1, "4/10", "That's what I got."), AIService(llm))
    assert items[0].source == "llm" and items[0].status == re_.LIKELY
    assert "AI interpretation" in items[0].evidence
    # The student name is not sent to the LLM
    assert "Jane" not in llm.prompts[0]


def test_llm_invalid_output_falls_back_to_rules():
    items = diagnose_items(_one(1, "4/10", "That's what I got."), AIService(FakeLLM("broken output")))
    assert items[0].source == "rule" and items[0].misconception_code == "M04"


def test_llm_not_called_without_reasoning_or_for_clear_cases():
    llm = FakeLLM("{}")
    diagnose_items(_one(1, "4/10", None) + _one(1, "4/5", "I added the numerators."), AIService(llm))
    assert llm.prompts == []


def test_llm_cannot_mark_wrong_answer_as_no_issue():
    payload = json.dumps({
        "student_id": "A01", "question_id": "Q2", "misconception_code": None, "evidence": "x",
        "explanation": "y", "confidence": 0.9, "status": "no_issue_detected", "recommended_intervention": "",
    })
    items = diagnose_items(_one(1, "4/10", "That's what I got."), AIService(FakeLLM(payload)))
    assert items[0].status == re_.FOLLOWUP
