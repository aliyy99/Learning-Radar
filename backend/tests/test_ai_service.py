import json

from app.services.ai_service import (
    AIRequest, AIService, AnswerItem, LLMProvider, NullProvider, build_user_prompt, parse_llm_output,
)
from tests.fakes import batch_payload, category, diag

VALID = json.loads(batch_payload(new_categories=[category()]))


def req(**over):
    base = dict(question_id="Q1", question_text="3/5 + 1/5 = ?", correct_answer="4/5",
                answers=[AnswerItem("A01", "4/10", "I added them.")])
    base.update(over)
    return AIRequest(**base)


def test_parse_valid_json():
    out = parse_llm_output(json.dumps(VALID, ensure_ascii=False))
    assert out is not None and out.new_categories[0].code == "C1"
    assert out.diagnoses[0].category_code == "C1" and out.diagnoses[0].confidence == 0.7


def test_parse_fenced_json_with_surrounding_text():
    raw = "Here is the result:\n```json\n" + json.dumps(VALID) + "\n```"
    assert parse_llm_output(raw) is not None


def test_parse_rejects_invalid_json():
    assert parse_llm_output("{not json") is None
    assert parse_llm_output("no json at all") is None
    assert parse_llm_output("") is None


def test_parse_rejects_schema_violations():
    assert parse_llm_output(batch_payload([diag(confidence=1.7)])) is None
    # The LLM cannot produce confirmed_pattern from a single question
    assert parse_llm_output(batch_payload([diag(status="confirmed_pattern")])) is None
    assert parse_llm_output(batch_payload([diag(evidence="")])) is None
    assert parse_llm_output(json.dumps({"new_categories": [], "diagnoses": []})) is None
    assert parse_llm_output(batch_payload(new_categories=[category(steps=[])])) is None


def test_parse_is_lenient_on_harmless_variations():
    out = parse_llm_output(batch_payload([diag(category_code="", status="unknown")],
                                         new_categories=[category(materials=None, steps="Only one step")]))
    assert out is not None
    assert out.diagnoses[0].category_code is None
    assert out.new_categories[0].steps == ["Only one step"] and out.new_categories[0].materials == []


def test_null_provider_makes_no_calls():
    svc = AIService(NullProvider())
    assert not svc.enabled
    assert svc.analyze(req()) is None
    assert svc.stats.calls == 0


class Boom(LLMProvider):
    name = "boom"

    def complete_json(self, s, u, deadline=None):
        raise TimeoutError("network error")


def test_provider_exception_is_contained():
    svc = AIService(Boom())
    assert svc.analyze(req()) is None
    assert svc.stats.failures == 1


def test_prompt_is_anonymized_and_carries_categories():
    prompt = json.loads(build_user_prompt(req(
        existing_categories=[{"code": "C1", "name": "Adds denominators", "description": "d"}],
        next_category_code="C2",
    )))
    assert prompt["student_answers"] == [{"student_id": "A01", "answer": "4/10", "reasoning": "I added them."}]
    assert prompt["existing_categories"][0]["code"] == "C1" and prompt["next_category_code"] == "C2"
    assert "student_code" not in json.dumps(prompt)
