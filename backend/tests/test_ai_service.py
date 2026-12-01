import json

from app.services.ai_service import AIRequest, AIService, LLMProvider, NullProvider, build_user_prompt, parse_llm_output

VALID = {
    "student_id": "A01",
    "question_id": "Q2",
    "misconception_code": "M04",
    "evidence": "The student added the numerator and denominator directly.",
    "explanation": "This answer is consistent with misapplying the fraction addition rule.",
    "confidence": 0.85,
    "status": "likely_misconception",
    "recommended_intervention": "Visual addition activity using fraction strips.",
}


def test_parse_valid_json():
    out = parse_llm_output(json.dumps(VALID, ensure_ascii=False))
    assert out is not None and out.misconception_code == "M04" and out.confidence == 0.85


def test_parse_fenced_json_with_surrounding_text():
    raw = "Here is the result:\n```json\n" + json.dumps(VALID) + "\n```"
    assert parse_llm_output(raw) is not None


def test_parse_rejects_invalid_json():
    assert parse_llm_output("{not json") is None
    assert parse_llm_output("no json at all") is None
    assert parse_llm_output("") is None


def test_parse_rejects_schema_violations():
    assert parse_llm_output(json.dumps({**VALID, "confidence": 1.7})) is None
    assert parse_llm_output(json.dumps({**VALID, "misconception_code": "M99"})) is None
    # The LLM cannot produce confirmed_pattern from a single question
    assert parse_llm_output(json.dumps({**VALID, "status": "confirmed_pattern"})) is None
    assert parse_llm_output(json.dumps({**VALID, "evidence": ""})) is None


def test_null_provider_makes_no_calls():
    svc = AIService(NullProvider())
    assert not svc.enabled
    assert svc.analyze(AIRequest("A01", "Q1", "q", "3/5", "4/9", "r", "obj")) is None
    assert svc.stats.calls == 0


class Boom(LLMProvider):
    name = "boom"

    def complete_json(self, s, u, deadline=None):
        raise TimeoutError("network error")


def test_provider_exception_is_contained():
    svc = AIService(Boom())
    assert svc.analyze(AIRequest("A01", "Q1", "q", "3/5", "4/9", "r", "obj")) is None
    assert svc.stats.failures == 1


def test_prompt_is_anonymized():
    prompt = build_user_prompt(AIRequest("A07", "Q1", "question", "3/5", "4/9", "reasoning", "objective"))
    assert "A07" in prompt and "student_code" not in prompt
