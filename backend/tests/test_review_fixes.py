"""Regression tests for issues found in code review (makes no real network calls)."""

import threading
import time

import httpx
import pytest

from app.services import ai_service as ai
from app.services.ai_service import AIRequest, AIService, AnswerItem, GeminiProvider, LLMProvider, LLMUnavailable
from tests.fakes import Fixed, batch_payload, diag

KEY = "test-key"


def req(reasoning="r", ref="A01"):
    return AIRequest("Q2", "q", "4/5", [AnswerItem(ref, "4/10", reasoning)], learning_objective="k")


# --- 2. The provider is a single instance; no new HTTP client should be opened on every health check
def test_provider_is_shared_singleton():
    ai.reset_provider()
    try:
        assert ai.get_provider() is ai.get_provider()
        ai.ai_status()
        ai.ai_status()
        assert ai.get_provider() is ai.get_provider()
    finally:
        ai.reset_provider()


# --- 3. The time budget must also apply within a single call
def test_deadline_stops_provider_before_any_request():
    calls = []
    p = GeminiProvider(api_key=KEY, model="gemini-test", fallback_models=["gemini-b"],
                       transport=httpx.MockTransport(lambda r: calls.append(r) or httpx.Response(503, json={})),
                       sleep=lambda s: None)
    with pytest.raises(LLMUnavailable, match="budget"):
        p.complete_json("s", "u", deadline=time.monotonic() - 1)
    assert calls == []


def test_per_request_timeout_is_capped_by_remaining_budget():
    seen = []

    def handler(request):
        seen.append(request.extensions["timeout"]["read"])
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "{}"}]}}]})

    p = GeminiProvider(api_key=KEY, model="gemini-test", fallback_models=[], timeout=60,
                       transport=httpx.MockTransport(handler))
    p.complete_json("s", "u", deadline=time.monotonic() + 10)
    assert seen and seen[0] <= 10


def test_service_passes_deadline_to_provider():
    got = {}

    class Spy(LLMProvider):
        name = "spy"

        def complete_json(self, s, u, deadline=None):
            got["deadline"] = deadline
            return batch_payload()

    AIService(Spy(), min_interval=0, budget_seconds=50).analyze(req())
    assert got["deadline"] is not None and 0 < got["deadline"] - time.monotonic() <= 50


# --- 4. The cache must not crash under concurrent access
def test_cache_is_thread_safe_under_eviction(monkeypatch):
    monkeypatch.setattr(ai, "_CACHE_MAX", 5)
    errors = []

    def worker(n):
        try:
            svc = AIService(Fixed(batch_payload()), min_interval=0, max_calls=1000)
            for i in range(60):
                svc.analyze(req(reasoning=f"reasoning {n}-{i}"))
        except Exception as exc:  # pragma: no cover
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert errors == [] and len(ai._CACHE) <= 5


# --- 6. An invalid model in the fallback list must not disable AI entirely
def test_invalid_fallback_is_skipped_not_fatal():
    p = GeminiProvider(api_key=KEY, model="gemini-4-hydrogen", fallback_models=["gemini-3.8-flash", "gemini-3.8-flash-lite"])
    assert p.models == ["gemini-4-hydrogen", "gemini-3.8-flash"]


# --- 7. A 404 must not be retried on the same model
def test_404_is_not_retried():
    calls = []

    def handler(request):
        model = request.url.path.split("/models/")[1].split(":")[0]
        calls.append(model)
        if model == "gemini-missing":
            return httpx.Response(404, json={"error": {"message": "not found"}})
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "{}"}]}}]})

    slept = []
    p = GeminiProvider(api_key=KEY, model="gemini-missing", fallback_models=["gemini-ok"],
                       transport=httpx.MockTransport(handler), sleep=slept.append)
    p.complete_json("s", "u")
    assert calls == ["gemini-missing", "gemini-ok"] and slept == []


# --- 8. Free text must not carry the anonymous student reference
def test_output_text_has_no_student_reference():
    p = Fixed(batch_payload([diag(evidence="A01 added the denominators", explanation="rule error for A01",
                                  recommended_intervention="Ask A01 to redo it")]))
    out = AIService(p, min_interval=0).analyze(req())
    d = out.diagnoses[0]
    assert d.student_id == "A01"
    assert "A01" not in d.evidence + d.explanation + d.recommended_intervention
