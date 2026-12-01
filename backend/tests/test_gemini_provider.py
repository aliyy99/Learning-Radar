"""Gemini provider and free tier protections — makes NO real network calls (httpx.MockTransport)."""

import json

import httpx
import pytest

from app.services.ai_service import (
    AIRequest, AIService, GeminiProvider, LLMProvider, LLMRateLimited, LLMUnavailable,
)

FAKE_KEY = "test-key-123"
VALID = {
    "student_id": "A01", "question_id": "Q2", "misconception_code": "M04",
    "evidence": "Numerators and denominators were added.", "explanation": "Possible confusion about the addition rule.",
    "confidence": 0.7, "status": "likely_misconception", "recommended_intervention": "Fraction strips.",
}


def gemini(handler, fallbacks=()):
    return GeminiProvider(api_key=FAKE_KEY, model="gemini-test", fallback_models=list(fallbacks),
                          transport=httpx.MockTransport(handler), sleep=lambda s: None)


def ok_response(text):
    return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": "STOP"}]})


def req(answer="4/10", reasoning="That's what I got."):
    return AIRequest("A01", "Q2", "3/5 + 1/5 = ?", "4/5", answer, reasoning, "objective", ["M04"], "M04 / needs_followup")


def test_request_shape_and_success():
    seen = {}

    def handler(request: httpx.Request):
        seen["url"] = str(request.url)
        seen["key"] = request.headers.get("x-goog-api-key")
        seen["body"] = json.loads(request.content)
        return ok_response(json.dumps(VALID, ensure_ascii=False))

    text = gemini(handler).complete_json("system", "user")
    assert json.loads(text)["misconception_code"] == "M04"
    assert seen["url"].endswith("/v1beta/models/gemini-test:generateContent")
    assert seen["key"] == FAKE_KEY and FAKE_KEY not in seen["url"]  # key is not in the URL
    assert seen["body"]["generationConfig"]["responseMimeType"] == "application/json"
    assert seen["body"]["generationConfig"]["responseJsonSchema"]["required"]
    assert "temperature" not in seen["body"]["generationConfig"]  # model default
    assert seen["body"]["systemInstruction"]["parts"][0]["text"] == "system"


def test_thought_parts_are_ignored():
    def handler(request):
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [
            {"text": "thinking...", "thought": True}, {"text": '{"a": 1}'}]}}]})

    assert gemini(handler).complete_json("s", "u") == '{"a": 1}'


def test_rate_limit_raises_with_retry_delay():
    def handler(request):
        return httpx.Response(429, json={"error": {"code": 429, "message": "quota", "details": [
            {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "7s"}]}})

    with pytest.raises(LLMRateLimited) as exc:
        gemini(handler).complete_json("s", "u")
    assert exc.value.retry_after == 7.0


def test_http_error_does_not_leak_key():
    def handler(request):
        return httpx.Response(400, json={"error": {"message": "API key not valid"}})

    with pytest.raises(RuntimeError) as exc:
        gemini(handler).complete_json("s", "u")
    assert "400" in str(exc.value) and FAKE_KEY not in str(exc.value)


def test_blocked_prompt_raises():
    def handler(request):
        return httpx.Response(200, json={"promptFeedback": {"blockReason": "SAFETY"}})

    with pytest.raises(RuntimeError, match="SAFETY"):
        gemini(handler).complete_json("s", "u")


def test_empty_key_rejected():
    with pytest.raises(ValueError):
        GeminiProvider(api_key="  ")


def test_end_to_end_through_ai_service():
    svc = AIService(gemini(lambda r: ok_response(json.dumps(VALID))), min_interval=0)
    out = svc.analyze(req())
    assert out is not None and out.status == "likely_misconception"
    assert svc.stats.successes == 1


# --- Free tier protections ---
class Scripted(LLMProvider):
    name = "scripted"

    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = 0

    def complete_json(self, s, u, deadline=None):
        self.calls += 1
        r = self.responses.pop(0) if self.responses else json.dumps(VALID)
        if isinstance(r, Exception):
            raise r
        return r


def test_call_cap_per_run():
    p = Scripted()
    svc = AIService(p, max_calls=2, min_interval=0)
    results = [svc.analyze(req(reasoning=f"reasoning {i}")) for i in range(4)]
    assert p.calls == 2 and results[2] is None and svc.stats.skipped == 2
    assert svc.stats.notes  # note shown to the user


def test_daily_quota_trips_circuit_breaker():
    p = Scripted(LLMRateLimited("quota", retry_after=None))
    svc = AIService(p, min_interval=0)
    assert svc.analyze(req(reasoning="a")) is None
    assert svc.analyze(req(reasoning="b")) is None  # no more calls are made
    assert p.calls == 1 and svc.stats.rate_limited


def test_short_rate_limit_retries_once():
    slept = []
    p = Scripted(LLMRateLimited("rpm", retry_after=3.0))
    svc = AIService(p, min_interval=0, sleep=slept.append)
    assert svc.analyze(req()) is not None
    assert p.calls == 2 and slept and slept[0] >= 3.0


def test_min_interval_between_calls():
    slept = []
    svc = AIService(Scripted(), min_interval=4.0, sleep=slept.append)
    svc.analyze(req(reasoning="a"))
    svc.analyze(req(reasoning="b"))
    assert slept and 0 < slept[0] <= 4.0


def test_identical_requests_use_cache():
    p = Scripted()
    AIService(p, min_interval=0).analyze(req())
    svc2 = AIService(p, min_interval=0)  # new analysis run
    out = svc2.analyze(AIRequest("A09", "Q2", "3/5 + 1/5 = ?", "4/5", "4/10", "That's what I got.", "objective", ["M04"], "M04 / needs_followup"))
    assert p.calls == 1 and svc2.stats.cache_hits == 1
    assert out.student_id == "A09"


def test_repeated_failures_stop_calls():
    p = Scripted(RuntimeError("x"), RuntimeError("x"), RuntimeError("x"))
    svc = AIService(p, min_interval=0)
    for i in range(5):
        assert svc.analyze(req(reasoning=str(i))) is None
    assert p.calls == 3


# --- Model chain and temporary errors ---
def _model_of(request):
    return request.url.path.split("/models/")[1].split(":")[0]


def test_default_model_chain_is_full_flash_models():
    p = GeminiProvider(api_key=FAKE_KEY)
    assert p.models == ["gemini-4-hydrogen", "gemini-3.8-flash", "gemini-3.7-flash"]
    assert all("lite" not in m for m in p.models)


@pytest.mark.parametrize("bad", ["gemini-3.8-flash-lite", "gemini-3.8-flash-tts", "gemini-3.1-flash-image"])
def test_lite_and_non_text_models_rejected(bad):
    with pytest.raises(ValueError):
        GeminiProvider(api_key=FAKE_KEY, model=bad)
    # If given as a fallback, it is skipped without breaking the primary model
    assert bad not in GeminiProvider(api_key=FAKE_KEY, model="gemini-3.8-flash", fallback_models=[bad]).models


def test_503_retries_same_model_once_then_falls_back():
    calls = []

    def handler(request):
        calls.append(_model_of(request))
        if _model_of(request) == "gemini-test":
            return httpx.Response(503, json={"error": {"message": "high demand"}})
        return ok_response(json.dumps(VALID))

    p = gemini(handler, fallbacks=["gemini-backup"])
    assert json.loads(p.complete_json("s", "u"))["status"] == "likely_misconception"
    assert calls == ["gemini-test", "gemini-test", "gemini-backup"]
    assert p.last_model_used == "gemini-backup"


def test_503_recovers_on_retry_without_fallback():
    responses = iter([httpx.Response(503, json={}), ok_response('{"x": 1}')])
    p = gemini(lambda r: next(responses))
    assert p.complete_json("s", "u") == '{"x": 1}' and p.last_model_used == "gemini-test"


def test_timeout_moves_to_next_model_without_retry():
    calls = []

    def handler(request):
        calls.append(_model_of(request))
        if _model_of(request) == "gemini-test":
            raise httpx.ReadTimeout("slow")
        return ok_response('{"x": 1}')

    p = gemini(handler, fallbacks=["gemini-backup"])
    p.complete_json("s", "u")
    assert calls == ["gemini-test", "gemini-backup"]


def test_all_models_unavailable_raises_unavailable():
    p = gemini(lambda r: httpx.Response(503, json={}), fallbacks=["gemini-backup"])
    with pytest.raises(LLMUnavailable):
        p.complete_json("s", "u")


def test_rate_limited_primary_uses_fallback_quota():
    def handler(request):
        if _model_of(request) == "gemini-test":
            return httpx.Response(429, json={"error": {"message": "quota"}})
        return ok_response('{"x": 1}')

    p = gemini(handler, fallbacks=["gemini-backup"])
    assert p.complete_json("s", "u") == '{"x": 1}'


def test_schema_rejection_downgrades_to_plain_json():
    bodies = []

    def handler(request):
        body = json.loads(request.content)
        bodies.append(body)
        if "responseJsonSchema" in body["generationConfig"]:
            return httpx.Response(400, json={"error": {"message": "Invalid JSON payload received. Unknown name \"responseJsonSchema\""}})
        return ok_response('{"x": 1}')

    p = gemini(handler)
    assert p.complete_json("s", "u") == '{"x": 1}'
    p.complete_json("s", "u")  # later calls go straight to schema-less
    assert len(bodies) == 3 and "responseJsonSchema" not in bodies[2]["generationConfig"]


def test_service_halts_after_repeated_unavailability():
    p = Scripted(LLMUnavailable("503"), LLMUnavailable("503"))
    svc = AIService(p, min_interval=0)
    for i in range(4):
        assert svc.analyze(req(reasoning=str(i))) is None
    assert p.calls == 2 and svc.stats.unavailable == 2
    assert any("busy" in n for n in svc.stats.notes)


def test_run_time_budget():
    import time

    p = Scripted()
    svc = AIService(p, min_interval=0, budget_seconds=100)
    svc.analyze(req(reasoning="a"))
    svc._started = time.monotonic() - 1000  # as if the budget were exceeded
    assert svc.analyze(req(reasoning="b")) is None
    assert p.calls == 1 and any("time" in n for n in svc.stats.notes)


def test_model_used_is_tracked():
    svc = AIService(gemini(lambda r: ok_response(json.dumps(VALID)), fallbacks=[]), min_interval=0)
    svc.analyze(req())
    assert svc.last_model == "gemini-test" and svc.stats.models_used == {"gemini-test": 1}
