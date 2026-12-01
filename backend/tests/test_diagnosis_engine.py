import json

from app.data.demo_answers import DEMO_STUDENTS
from app.data.question_bank import QUESTION_BANK
from app.services import statuses as st
from app.services.ai_service import AIService, LLMUnavailable
from app.services.diagnosis_engine import AnalysisContext, DiagnosisInput, diagnose_items
from app.services.grouping_service import build_groups
from tests.fakes import Fixed, KeywordLLM, batch_payload, category, diag


def svc(provider, **kw):
    return AIService(provider, min_interval=0, **kw)


def inp(student, q_label, answer, reasoning=None, correct="4/5", text="3/5 + 1/5 = ?"):
    return DiagnosisInput(student, q_label, q_label, text, correct, answer, reasoning)


def demo_inputs():
    out = []
    for i, q in enumerate(QUESTION_BANK, start=1):
        for s in DEMO_STUDENTS:
            a, r = s["answers"][q["bank_key"]]
            out.append(DiagnosisInput(s["student_code"], q["bank_key"], f"Q{i}", q["question_text"], q["correct_answer"], a, r))
    return out


# --- Every answer is analyzed by the LLM; categories are created on the fly
def test_every_answer_goes_to_llm_one_call_per_question():
    llm = KeywordLLM()
    res = diagnose_items(demo_inputs(), svc(llm), AnalysisContext(subject="Mathematics", topic="Fractions", grade=7))
    assert len(llm.prompts) == len(QUESTION_BANK)  # 30 students fit in one batch
    assert len(res.items) == len(DEMO_STUDENTS) * len(QUESTION_BANK)
    assert all(it.source in ("llm", "blank") for it in res.items)
    assert all(it.evidence and it.explanation and it.status in st.STATUSES for it in res.items)
    assert res.categories and all(c.code.startswith("C") and c.activity["steps"] for c in res.categories)
    first = json.loads(llm.prompts[0])
    assert first["topic"] == "Fractions" and first["grade"] == 7


def test_categories_are_passed_on_and_reused_across_questions():
    llm = KeywordLLM()
    items = [
        inp("S1", "Q1", "4/10", "I added the bottoms too"),
        inp("S1", "Q2", "2/6", "added the denominators", correct="3/4", text="1/2 + 1/4 = ?"),
    ]
    res = diagnose_items(items, svc(llm))
    second = json.loads(llm.prompts[1])
    assert [c["code"] for c in second["existing_categories"]] == ["C1"] and second["next_category_code"] == "C2"
    assert [c.code for c in res.categories] == ["C1"]
    # The same category in two questions -> recurring pattern
    assert all(it.misconception_code == "C1" and it.status == st.CONFIRMED for it in res.items)
    assert "2 different questions" in res.items[0].evidence


def test_single_question_pattern_is_not_confirmed():
    res = diagnose_items([inp("S1", "Q1", "4/10", "added the bottoms"), inp("S1", "Q2", "1/2", "", correct="1/2")], svc(KeywordLLM()))
    assert res.items[0].status == st.LIKELY and res.items[1].status == st.NO_ISSUE


def test_batches_respect_batch_size():
    llm = KeywordLLM()
    items = [inp(f"S{i}", "Q1", "4/5") for i in range(5)]
    res = diagnose_items(items, svc(llm), batch_size=2)
    assert len(llm.prompts) == 3
    assert all(it.is_correct and it.status == st.NO_ISSUE for it in res.items)


def test_student_names_are_not_sent():
    llm = KeywordLLM()
    diagnose_items([inp("Jane RealName", "Q1", "4/10", "That's what I got.")], svc(llm))
    assert "Jane" not in llm.prompts[0] and '"A01"' in llm.prompts[0]


def test_blank_answers_are_not_sent_to_llm():
    llm = KeywordLLM()
    res = diagnose_items([inp("S1", "Q1", "", None), inp("S2", "Q1", "4/5")], svc(llm))
    assert res.items[0].source == "blank" and res.items[0].status == st.UNKNOWN
    assert len(json.loads(llm.prompts[0])["student_answers"]) == 1


def test_llm_failure_marks_answers_not_analyzed():
    class Down(KeywordLLM):
        def complete_json(self, s, u, deadline=None):
            raise LLMUnavailable("503")

    res = diagnose_items([inp("S1", "Q1", "4/10")], svc(Down()))
    it = res.items[0]
    assert it.source == "failed" and it.status == st.UNKNOWN and it.is_correct is None
    assert res.categories == []


def test_invalid_output_marks_answers_not_analyzed():
    res = diagnose_items([inp("S1", "Q1", "4/10")], svc(Fixed("broken output")))
    assert res.items[0].source == "failed"


def test_student_missing_from_llm_output_is_not_analyzed():
    payload = batch_payload([diag(student_id="A01")], new_categories=[category()])
    res = diagnose_items([inp("S1", "Q1", "4/10"), inp("S2", "Q1", "4/10")], svc(Fixed(payload)))
    assert [it.source for it in res.items] == ["llm", "failed"]


# --- Consistency guards on the LLM's statuses
def test_wrong_answer_cannot_be_no_issue():
    payload = batch_payload([diag(status="no_issue_detected", category_code=None)])
    it = diagnose_items([inp("S1", "Q1", "4/10")], svc(Fixed(payload))).items[0]
    assert it.status == st.FOLLOWUP


def test_correct_answer_is_at_most_followup():
    payload = batch_payload([diag(is_correct=True)], new_categories=[category()])
    it = diagnose_items([inp("S1", "Q1", "4/5", "bigger numerator")], svc(Fixed(payload))).items[0]
    assert it.is_correct and it.status == st.FOLLOWUP and it.misconception_code == "C1"
    assert "CORRECT_WITH_FLAWED_REASONING" in it.signals


def test_likely_without_known_category_is_downgraded():
    payload = batch_payload([diag(category_code="C9")])  # the category was never defined
    it = diagnose_items([inp("S1", "Q1", "4/10")], svc(Fixed(payload))).items[0]
    assert it.misconception_code is None and it.status == st.FOLLOWUP


def test_colliding_and_duplicate_categories_are_normalized():
    llm = KeywordLLM()
    res1 = diagnose_items([inp("S1", "Q1", "4/10", "added the bottoms")], svc(llm))
    assert res1.categories[0].code == "C1"

    # A second question where the model reuses "C1" for a NEW category, and repeats an existing name
    class Clashing(KeywordLLM):
        def complete_json(self, s, u, deadline=None):
            self.prompts.append(u)
            if len(self.prompts) == 1:
                return batch_payload([diag(category_code="C1")], new_categories=[category(code="C1", name="First")])
            return batch_payload(
                [diag(category_code="C1"), diag(student_id="A02", category_code="C2")],
                new_categories=[category(code="C1", name="Second"), category(code="C2", name="first")],
            )

    res = diagnose_items(
        [inp("S1", "Q1", "x"), inp("S1", "Q2", "y"), inp("S2", "Q2", "z")], svc(Clashing())
    )
    codes = {c.code: c.name for c in res.categories}
    assert codes == {"C1": "First", "C2": "Second"}
    s1_q1, s1_q2, s2_q2 = res.items
    assert s1_q1.misconception_code == "C1" and s1_q2.misconception_code == "C2"
    assert s2_q2.misconception_code == "C1"  # "first" was merged into the existing "First"


def test_groups_follow_the_generated_categories():
    res = diagnose_items(demo_inputs(), svc(KeywordLLM()))
    students = [{"id": s["student_code"], "name": s["name"], "student_code": s["student_code"]} for s in DEMO_STUDENTS]
    diags = [{"student_id": i.student_ref, "misconception_code": i.misconception_code, "status": i.status} for i in res.items]
    cats = [{"code": c.code, "name": c.name} for c in res.categories]
    groups = build_groups(students, diags, cats)
    keys = [g["key"] for g in groups]
    assert keys == [c.code for c in res.categories] + ["needs_info", "no_issue"]
    in_any = {m["id"] for g in groups for m in g["students"]}
    assert in_any == {s["student_code"] for s in DEMO_STUDENTS}
