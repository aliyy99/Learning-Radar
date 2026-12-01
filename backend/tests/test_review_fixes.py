"""Regression tests for issues found in code review (makes no real network calls)."""

import json
import threading
import time

import httpx
import pytest

from app.data.question_bank import QUESTION_BANK
from app.services import ai_service as ai
from app.services import rule_engine as re_
from app.services.ai_service import AIRequest, AIService, GeminiProvider, LLMProvider, LLMUnavailable
from app.services.diagnosis_engine import DiagnosisInput, diagnose_items

KEY = "test-key"


def llm_payload(**over):
    base = {
        "student_id": "A01", "question_id": "Q2", "misconception_code": "M04", "evidence": "evidence",
        "explanation": "explanation", "confidence": 0.6, "status": "needs_followup", "recommended_intervention": "recommendation",
    }
    base.update(over)
    return json.dumps(base, ensure_ascii=False)


class Fixed(LLMProvider):
    name = "fixed"

    def __init__(self, payload):
        self.payload = payload
        self.calls = 0

    def complete_json(self, s, u, deadline=None):
        self.calls += 1
        return self.payload


def one(q_index, answer, reasoning, ref="S1"):
    q = QUESTION_BANK[q_index]
    return DiagnosisInput(ref, q["bank_key"], q["label"], q, answer, reasoning)


# --- 1. If the LLM gives no code, a wrong answer must not fall into the "no issue" group
@pytest.mark.parametrize("status", ["needs_followup", "unknown", "no_issue_detected"])
def test_llm_null_code_keeps_rule_code(status):
    items = diagnose_items([one(1, "4/10", "That's what I got.")],
                           AIService(Fixed(llm_payload(misconception_code=None, status=status)), min_interval=0))
    assert items[0].source == "llm"
    assert items[0].status != re_.NO_ISSUE
    assert items[0].misconception_code == "M04"  # rule code kept


# --- 5. The LLM must not be able to erase the "correct by luck" finding
def test_llm_cannot_clear_lucky_correct_flag():
    payload = llm_payload(misconception_code=None, status="no_issue_detected", question_id="Q4")
    items = diagnose_items([one(3, "3/4", "Its numerator is bigger.")], AIService(Fixed(payload), min_interval=0))
    assert items[0].is_correct
    assert items[0].status == re_.FOLLOWUP and items[0].misconception_code == "M02"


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
            return llm_payload()

    AIService(Spy(), min_interval=0, budget_seconds=50).analyze(AIRequest("A01", "Q2", "q", "4/5", "4/10", "r", "k"))
    assert got["deadline"] is not None and 0 < got["deadline"] - time.monotonic() <= 50


# --- 4. The cache must not crash under concurrent access
def test_cache_is_thread_safe_under_eviction(monkeypatch):
    monkeypatch.setattr(ai, "_CACHE_MAX", 5)
    errors = []

    def worker(n):
        try:
            svc = AIService(Fixed(llm_payload()), min_interval=0, max_calls=1000)
            for i in range(60):
                svc.analyze(AIRequest("A01", "Q2", "q", "4/5", "4/10", f"reasoning {n}-{i}", "k"))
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


# --- 8. Text from the cache must not carry another student's reference
def test_cached_text_has_no_student_reference():
    p = Fixed(llm_payload(evidence="A01 added the denominators", explanation="rule error for A01"))
    first = AIService(p, min_interval=0).analyze(AIRequest("A01", "Q2", "q", "4/5", "4/10", "same", "k"))
    second = AIService(p, min_interval=0).analyze(AIRequest("A05", "Q2", "q", "4/5", "4/10", "same", "k"))
    assert p.calls == 1
    for out in (first, second):
        assert "A01" not in out.evidence and "A01" not in out.explanation
    assert second.student_id == "A05"


# --- 9. If the LLM produced no diagnosis at all, the analysis mode must be "rule_based"
def test_analysis_mode_reflects_actual_llm_use():
    from fastapi.testclient import TestClient

    from app.main import app
    from app.services import diagnosis_engine

    class Down(LLMProvider):
        name = "down"

        def complete_json(self, s, u, deadline=None):
            raise LLMUnavailable("503")

    original = diagnosis_engine.AIService
    diagnosis_engine.AIService = lambda: original(Down(), min_interval=0)
    try:
        with TestClient(app) as client:
            class_id = next(c["id"] for c in client.get("/api/classes").json() if c["name"] == "7/A")
            bank = client.get("/api/question-bank").json()
            a = client.post("/api/assessments", json={"class_id": class_id, "learning_objective": bank["learning_objectives"][0]}).json()
            demo = client.get(f"/api/assessments/{a['id']}/demo-answers").json()
            client.post("/api/answers/bulk", json={"assessment_id": a["id"], "answers": demo["answers"]})
            run = client.post(f"/api/diagnosis/{a['id']}").json()
            assert run["llm_enabled"] is True
            assert run["analysis_mode"] == "rule_based"
            assert run["llm_unavailable"] >= 1 and run["llm_notes"]
            assert client.get(f"/api/dashboard/{a['id']}").json()["summary"]["analysis_mode"] == "rule_based"
    finally:
        diagnosis_engine.AIService = original
