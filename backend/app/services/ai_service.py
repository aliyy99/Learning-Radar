"""LLM layer: provider-independent interface + structured output validation.

Providers:
- `none`   -> NullProvider (LLM disabled; the diagnosis engine runs rule-based only)
- `gemini` -> GeminiProvider (Google Gemini API, compatible with the free tier)
To add a new provider, write a class derived from `LLMProvider` and register it in the
`_PROVIDERS` dictionary.

Free tier protection (AIService):
- At most `LLM_MAX_CALLS_PER_RUN` calls per analysis
- At least `LLM_MIN_INTERVAL_SECONDS` wait between calls
- If the quota (HTTP 429) is exceeded: retries once if a short wait time is reported, otherwise
  stops the LLM for the rest of that analysis (circuit breaker) and the rule results are used
- Validated LLM output for the same question/answer/reasoning is cached in memory

Security/privacy:
- The API key is read only from backend environment variables; it is never written to logs or error messages.
- No student name/code is sent to the LLM; only an anonymous reference, the question, the answer and the reasoning.
- LLM output is validated with Pydantic; if invalid, it is ignored and the rule-based result is used.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Literal

import httpx
from pydantic import BaseModel, Field, ValidationError, field_validator

from ..config import get_settings
from ..data.misconceptions import MISCONCEPTIONS

logger = logging.getLogger(__name__)

MisconceptionCode = Literal["M01", "M02", "M03", "M04", "M05", "M06"]
# The LLM cannot produce "confirmed_pattern" by looking at a single question; this status is only
# assigned by diagnosis_engine when multiple independent pieces of evidence are combined.
LLMStatus = Literal["likely_misconception", "needs_followup", "no_issue_detected", "unknown"]


class LLMDiagnosisOutput(BaseModel):
    """JSON schema expected from the LLM (PRD 4.4)."""

    student_id: str
    question_id: str
    misconception_code: MisconceptionCode | None = None
    evidence: str = Field(min_length=1, max_length=1000)
    explanation: str = Field(min_length=1, max_length=1500)
    confidence: float = Field(ge=0.0, le=1.0)
    status: LLMStatus
    recommended_intervention: str = Field(default="", max_length=1500)

    @field_validator("misconception_code", mode="before")
    @classmethod
    def _empty_code_to_none(cls, v):
        return None if v in ("", "null", "none", "None") else v


def parse_llm_output(raw: str | None) -> LLMDiagnosisOutput | None:
    """Converts raw LLM text into validated output. None if invalid (controlled error handling)."""
    if not raw:
        return None
    text = raw.strip()
    # Strip ```json ... ``` blocks and the surrounding text
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if fenced:
        text = fenced.group(1)
    else:
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            logger.warning("No JSON object found in LLM output")
            return None
        text = text[start : end + 1]
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        logger.warning("LLM output is not valid JSON: %s", exc)
        return None
    try:
        return LLMDiagnosisOutput.model_validate(data)
    except ValidationError as exc:
        logger.warning("LLM output does not match the schema: %s", exc.errors()[:3])
        return None


# ---------------------------------------------------------------------------
# Provider abstraction
# ---------------------------------------------------------------------------
class LLMProvider(ABC):
    name: str = "base"

    @property
    def enabled(self) -> bool:
        return True

    @abstractmethod
    def complete_json(self, system_prompt: str, user_prompt: str, deadline: float | None = None) -> str:
        """Returns JSON text from the model. May raise an exception on error.

        deadline: the last moment in time.monotonic() terms; the provider should try not to exceed it.
        """


class NullProvider(LLMProvider):
    """LLM disabled. No external calls are made."""

    name = "none"

    @property
    def enabled(self) -> bool:
        return False

    def complete_json(self, system_prompt: str, user_prompt: str, deadline: float | None = None) -> str:  # pragma: no cover
        raise RuntimeError("LLM provider is not configured")


class LLMRateLimited(Exception):
    """The provider hit its quota/rate limit (HTTP 429)."""

    def __init__(self, message: str, retry_after: float | None = None):
        super().__init__(message)
        self.retry_after = retry_after


class LLMUnavailable(Exception):
    """The model is temporarily unavailable (HTTP 500/503/504, timeout, connection error, missing model)."""

    def __init__(self, message: str, timeout: bool = False, permanent: bool = False):
        super().__init__(message)
        self.timeout = timeout
        self.permanent = permanent  # e.g. 404: no point retrying the same model


# For diagnosis quality only full (non-lite) text models are used.
DEFAULT_GEMINI_MODEL = "gemini-4-hydrogen"
_DISALLOWED_MODEL_MARKERS = ("lite", "tts", "image", "transcribe", "embedding", "nano", "gemma", "robotics", "computer-use")


def check_model_allowed(model: str) -> str:
    name = model.strip().removeprefix("models/")
    if not name:
        raise ValueError("Model name is empty")
    if any(m in name for m in _DISALLOWED_MODEL_MARKERS):
        raise ValueError(f"{name} is not used for diagnosis (lite/audio/image models are disabled)")
    return name


# Gemini's schema-constrained JSON output (responseJsonSchema) — same contract as LLMDiagnosisOutput.
GEMINI_RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "student_id": {"type": "string"},
        "question_id": {"type": "string"},
        "misconception_code": {"type": ["string", "null"], "enum": ["M01", "M02", "M03", "M04", "M05", "M06", None]},
        "evidence": {"type": "string"},
        "explanation": {"type": "string"},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
        "status": {"type": "string", "enum": ["likely_misconception", "needs_followup", "no_issue_detected", "unknown"]},
        "recommended_intervention": {"type": "string"},
    },
    "required": [
        "student_id", "question_id", "misconception_code", "evidence",
        "explanation", "confidence", "status", "recommended_intervention",
    ],
}
_SCHEMA_ERROR_HINTS = ("schema", "responsejsonschema", "unknown name", "invalid json payload")


def _parse_retry_delay(payload: dict) -> float | None:
    """Converts RetryInfo.retryDelay ("17s") in a Gemini 429 response to seconds."""
    details = payload.get("error", {}).get("details", []) if isinstance(payload, dict) else []
    for d in details or []:
        delay = d.get("retryDelay")
        if isinstance(delay, str) and delay.endswith("s"):
            try:
                return float(delay[:-1])
            except ValueError:
                return None
    return None


class GeminiProvider(LLMProvider):
    """Google Gemini API (generateContent, REST). No extra SDK required.

    - Primary model + fallback model chain (LLM_MODEL, LLM_FALLBACK_MODELS); lite models are rejected.
    - On temporary errors like 503/500 the same model is retried once, then the next model is tried.
    - Schema-constrained JSON output is requested; if the model does not support it, it automatically falls back to schema-less mode.
    - Temperature and thinking settings are left at the model defaults.
    The API key is sent only in the HTTP header (x-goog-api-key); it is never written to the URL, logs or error
    messages.
    """

    name = "gemini"
    BASE_URL = "https://generativelanguage.googleapis.com/v1beta"

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        fallback_models: list[str] | None = None,
        timeout: float | None = None,
        transport: httpx.BaseTransport | None = None,
        retry_backoff: float = 3.0,
        sleep=time.sleep,
    ):
        settings = get_settings()
        self.api_key = (api_key if api_key is not None else settings.llm_api_key).strip()
        if not self.api_key:
            raise ValueError("LLM_API_KEY is empty — add your Gemini API key to backend/.env")
        primary = check_model_allowed(model or settings.llm_model or DEFAULT_GEMINI_MODEL)
        if fallback_models is None:
            fallback_models = [m for m in settings.llm_fallback_models.split(",") if m.strip()]
        chain = [primary]
        for m in fallback_models:
            try:
                chain.append(check_model_allowed(m))
            except ValueError as exc:  # an invalid fallback must not disable a valid primary model
                logger.warning("Fallback model skipped: %s", exc)
        self.models: list[str] = list(dict.fromkeys(chain))  # drop duplicates while keeping order
        self.model = primary
        self._local = threading.local()  # so "last model used" does not get mixed up between concurrent analyses
        self._use_schema = True
        self._retry_backoff = retry_backoff
        self._sleep = sleep
        self._timeout = timeout or settings.llm_timeout_seconds
        self._client = httpx.Client(
            base_url=self.BASE_URL,
            timeout=self._timeout,
            headers={"x-goog-api-key": self.api_key},
            transport=transport,
        )

    @property
    def last_model_used(self) -> str | None:
        return getattr(self._local, "model", None)

    def close(self) -> None:
        self._client.close()

    @staticmethod
    def _json(r: httpx.Response) -> dict:
        try:
            data = r.json()
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    def _body(self, system_prompt: str, user_prompt: str) -> dict:
        gen: dict = {"responseMimeType": "application/json"}
        if self._use_schema:
            gen["responseJsonSchema"] = GEMINI_RESPONSE_SCHEMA
        return {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": gen,
        }

    @staticmethod
    def _remaining(deadline: float | None) -> float | None:
        return None if deadline is None else deadline - time.monotonic()

    def _call_model(self, model: str, system_prompt: str, user_prompt: str, deadline: float | None = None) -> str:
        for _ in range(2):  # the second round is only for falling back to schema-less mode
            remaining = self._remaining(deadline)
            if remaining is not None and remaining < 2:
                raise LLMUnavailable("AI time budget exhausted", timeout=True)
            timeout = self._timeout if remaining is None else min(self._timeout, remaining)
            try:
                r = self._client.post(
                    f"/models/{model}:generateContent", json=self._body(system_prompt, user_prompt), timeout=timeout
                )
            except httpx.TimeoutException as exc:
                raise LLMUnavailable(f"{model} timed out", timeout=True) from exc
            except httpx.HTTPError as exc:
                raise LLMUnavailable(f"{model} connection error: {type(exc).__name__}") from exc

            data = self._json(r)
            msg = str(data.get("error", {}).get("message", ""))[:200]
            if r.status_code == 400 and self._use_schema and any(h in msg.lower() for h in _SCHEMA_ERROR_HINTS):
                logger.info("%s did not accept schema-constrained output; switching to schema-less JSON mode.", model)
                self._use_schema = False
                continue
            if r.status_code == 429:
                raise LLMRateLimited(f"{model} quota/rate limit exceeded (429)", _parse_retry_delay(data))
            if r.status_code == 404:
                raise LLMUnavailable(f"{model} not found (404)", permanent=True)
            if r.status_code in (500, 502, 503, 504):
                raise LLMUnavailable(f"{model} temporarily unavailable (HTTP {r.status_code}): {msg}")
            if r.status_code >= 400:
                raise RuntimeError(f"Gemini HTTP {r.status_code}: {msg}")

            candidates = data.get("candidates") or []
            if not candidates:
                reason = data.get("promptFeedback", {}).get("blockReason", "empty response")
                raise RuntimeError(f"Gemini produced no response: {reason}")
            parts = candidates[0].get("content", {}).get("parts", []) or []
            # Skip thought parts, take only the answer text
            text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
            if not text.strip():
                raise RuntimeError(f"Gemini returned empty text (finishReason={candidates[0].get('finishReason')})")
            return text
        raise RuntimeError("Gemini request was rejected in schema-less mode too")

    def complete_json(self, system_prompt: str, user_prompt: str, deadline: float | None = None) -> str:
        unavailable: LLMUnavailable | None = None
        rate_limited: LLMRateLimited | None = None
        self._local.model = None
        for model in self.models:
            remaining = self._remaining(deadline)
            if remaining is not None and remaining < 2:
                unavailable = unavailable or LLMUnavailable("AI time budget exhausted", timeout=True)
                break
            for attempt in (1, 2):
                try:
                    text = self._call_model(model, system_prompt, user_prompt, deadline)
                    self._local.model = model
                    return text
                except LLMUnavailable as exc:
                    unavailable = exc
                    logger.warning("%s", exc)
                    remaining = self._remaining(deadline)
                    can_wait = remaining is None or remaining > self._retry_backoff + 2
                    if attempt == 1 and not exc.timeout and not exc.permanent and can_wait:
                        self._sleep(self._retry_backoff)
                        continue  # try the same model once more
                    break  # move on to the next model
                except LLMRateLimited as exc:
                    rate_limited = exc  # each model has its own quota; try the next one
                    logger.warning("%s", exc)
                    break
        if rate_limited is not None and unavailable is None:
            raise rate_limited
        raise unavailable or rate_limited or RuntimeError("No Gemini model available")

    def list_models(self) -> list[str]:
        """Lists models that support generateContent (for the setup check)."""
        r = self._client.get("/models", params={"pageSize": 200})
        if r.status_code >= 400:
            msg = str(self._json(r).get("error", {}).get("message", ""))
            raise RuntimeError(f"Gemini HTTP {r.status_code}: {msg[:200]}")
        return sorted(
            m["name"].removeprefix("models/")
            for m in self._json(r).get("models", [])
            if "generateContent" in m.get("supportedGenerationMethods", [])
        )


_PROVIDERS: dict[str, type[LLMProvider]] = {"none": NullProvider, "gemini": GeminiProvider}
_last_provider_issue: str | None = None
_provider: LLMProvider | None = None
_provider_lock = threading.Lock()


def _build_provider() -> LLMProvider:
    global _last_provider_issue
    settings = get_settings()
    cls = _PROVIDERS.get(settings.llm_provider.lower().strip())
    if cls is None:
        _last_provider_issue = f"Unknown LLM_PROVIDER={settings.llm_provider!r}"
        logger.warning("%s; LLM disabled.", _last_provider_issue)
        return NullProvider()
    try:
        provider = cls()
        _last_provider_issue = None
        return provider
    except Exception as exc:  # a misconfiguration must not crash the app
        _last_provider_issue = str(exc)
        logger.warning("LLM provider could not be started (%s); LLM disabled.", exc)
        return NullProvider()


def get_provider() -> LLMProvider:
    """A single provider instance (and a single HTTP connection pool) is used for the whole process."""
    global _provider
    if _provider is None:
        with _provider_lock:
            if _provider is None:
                _provider = _build_provider()
    return _provider


def reset_provider() -> None:
    """Closes and resets the provider (for tests and configuration changes)."""
    global _provider
    with _provider_lock:
        close = getattr(_provider, "close", None)
        if callable(close):
            close()
        _provider = None


# ---------------------------------------------------------------------------
# Prompt and service for diagnosis
# ---------------------------------------------------------------------------
SYSTEM_PROMPT = """You are a learning analytics assistant supporting teachers in grade 7 mathematics (fractions).
Your task: interpret, based on evidence, the POSSIBLE thinking error behind a single student answer.

Rules:
1. Rely only on the provided question, correct answer, student answer, reasoning and learning objective.
2. NEVER comment on the student's personality, intelligence or long-term achievement.
3. If the evidence is insufficient, do not produce a definitive diagnosis: use "needs_followup" or "unknown" as the status.
4. Explain the possible cause of the wrong answer; tie every diagnosis to concrete evidence in the student's answer/reasoning.
5. Write a concrete teaching recommendation the teacher can apply.
6. Do not grade. Do not use the "confirmed_pattern" status.
7. Write all text fields in English. Do not use the student_id reference in text fields; say "the student".
8. Your output must be ONLY a single JSON object matching the schema below; write no other text.

Error codes:
{codes}

JSON schema:
{{"student_id": str, "question_id": str, "misconception_code": "M01".."M06" | null,
  "evidence": str, "explanation": str, "confidence": 0..1,
  "status": "likely_misconception" | "needs_followup" | "no_issue_detected" | "unknown",
  "recommended_intervention": str}}
"""


@dataclass
class AIRequest:
    anon_student_ref: str  # e.g. "A07" — NOT the real name or student code
    question_id: str
    question_text: str
    correct_answer: str
    student_answer: str
    reasoning: str
    learning_objective: str
    target_codes: list[str] = field(default_factory=list)
    rule_hypothesis: str = ""


def build_user_prompt(req: AIRequest) -> str:
    return json.dumps(
        {
            "student_id": req.anon_student_ref,
            "question_id": req.question_id,
            "learning_objective": req.learning_objective,
            "question": req.question_text,
            "correct_answer": req.correct_answer,
            "student_answer": req.student_answer,
            "student_reasoning": req.reasoning,
            "target_error_codes": req.target_codes,
            "rule_engine_hypothesis": req.rule_hypothesis,
        },
        ensure_ascii=False,
    )


@dataclass
class AIStats:
    calls: int = 0
    successes: int = 0
    failures: int = 0
    cache_hits: int = 0
    skipped: int = 0  # not sent to the LLM because of the call cap or circuit breaker
    rate_limited: bool = False
    unavailable: int = 0  # calls that failed because the model was busy / timed out
    models_used: dict[str, int] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


# In-process cache for validated LLM outputs (preserves the free quota on repeated analyses).
# The key is based on the question/answer/reasoning content rather than the student reference.
_CACHE: dict[str, tuple[LLMDiagnosisOutput, str | None]] = {}
_CACHE_MAX = 500
_CACHE_LOCK = threading.Lock()  # analyses may run concurrently in FastAPI worker threads
_ANON_REF_RE = re.compile(r"\bA\d{2,}\b")


def clear_cache() -> None:
    with _CACHE_LOCK:
        _CACHE.clear()


def _strip_refs(out: LLMDiagnosisOutput) -> LLMDiagnosisOutput:
    """Removes anonymous student references (A01…) from free text, so cached text does not carry
    the wrong reference when it is reused for another student."""
    fields = ("evidence", "explanation", "recommended_intervention")
    return out.model_copy(update={f: _ANON_REF_RE.sub("the student", getattr(out, f)) for f in fields})


class AIService:
    """LLM access for a single analysis run. A new instance is created for each analysis."""

    def __init__(
        self,
        provider: LLMProvider | None = None,
        *,
        max_calls: int | None = None,
        min_interval: float | None = None,
        budget_seconds: float | None = None,
        sleep=time.sleep,
    ):
        settings = get_settings()
        self.provider = provider or get_provider()
        self.max_calls = settings.llm_max_calls_per_run if max_calls is None else max_calls
        self.min_interval = settings.llm_min_interval_seconds if min_interval is None else min_interval
        self.budget_seconds = settings.llm_run_budget_seconds if budget_seconds is None else budget_seconds
        self._sleep = sleep
        self._last_call: float | None = None
        self._started: float = time.monotonic()  # the budget starts at the beginning of the analysis run
        self._halted = False
        self._consecutive_unavailable = 0
        self.last_model: str | None = None  # the model that produced the last response (including cache)
        self.stats = AIStats()

    @property
    def enabled(self) -> bool:
        return self.provider.enabled

    def _cache_key(self, system: str, req: AIRequest) -> str:
        model = getattr(self.provider, "model", "")
        content = json.dumps(
            [req.question_id, req.question_text, req.student_answer, req.reasoning, req.rule_hypothesis],
            ensure_ascii=False,
        )
        return hashlib.sha256(f"{self.provider.name}|{model}|{system}|{content}".encode()).hexdigest()

    def _throttle(self) -> None:
        if self._last_call is not None and self.min_interval > 0:
            wait = self.min_interval - (time.monotonic() - self._last_call)
            if wait > 0:
                self._sleep(wait)
        self._last_call = time.monotonic()

    def _halt(self, note: str) -> None:
        self._halted = True
        self.stats.notes.append(note)
        logger.warning(note)

    def analyze(self, req: AIRequest) -> LLMDiagnosisOutput | None:
        """Asks the LLM for an interpretation. Any error returns None; the caller uses the rule result."""
        if not self.enabled:
            return None
        codes = "\n".join(f"- {c}: {m['name']} — {m['description']}" for c, m in MISCONCEPTIONS.items())
        system = SYSTEM_PROMPT.format(codes=codes)
        key = self._cache_key(system, req)
        with _CACHE_LOCK:
            cached = _CACHE.get(key)
        if cached is not None:
            self.stats.cache_hits += 1
            out, self.last_model = cached
            # Return the cached output with this request's anonymous reference
            return out.model_copy(update={"student_id": req.anon_student_ref})
        if not self._halted and self.budget_seconds > 0 and time.monotonic() - self._started > self.budget_seconds:
            self._halt(f"The AI time allotted for the analysis ({self.budget_seconds:.0f} s) ran out; the remaining answers were analyzed rule-based.")
        if self._halted or self.stats.calls >= self.max_calls:
            if not self._halted:
                self._halt(f"The per-analysis LLM call limit ({self.max_calls}) was reached; the remaining answers were analyzed rule-based.")
            self.stats.skipped += 1
            return None

        user = build_user_prompt(req)
        deadline = self._started + self.budget_seconds if self.budget_seconds > 0 else None
        raw = None
        for attempt in (1, 2):
            self._throttle()
            self.stats.calls += 1
            try:
                raw = self.provider.complete_json(system, user, deadline=deadline)
                break
            except LLMRateLimited as exc:
                self.stats.rate_limited = True
                fits = deadline is None or (exc.retry_after or 0) + 5 < deadline - time.monotonic()
                if attempt == 1 and exc.retry_after is not None and exc.retry_after <= 20 and fits:
                    logger.info("LLM rate limit; will retry once in %.0f s.", exc.retry_after)
                    self._sleep(exc.retry_after + 0.5)
                    continue
                self.stats.failures += 1
                self._halt("LLM quota/rate limit exceeded; the rest of this analysis was done rule-based.")
                return None
            except LLMUnavailable as exc:
                self.stats.failures += 1
                self.stats.unavailable += 1
                self._consecutive_unavailable += 1
                if self._consecutive_unavailable >= 2:
                    self._halt(
                        f"Gemini models are currently busy or not responding ({exc}); "
                        "the rest of this analysis was done rule-based. You can run it again a bit later."
                    )
                return None
            except Exception as exc:
                self.stats.failures += 1
                logger.warning("LLM call failed (%s): %s", self.provider.name, exc)
                if self.stats.failures >= 3 and self.stats.successes == 0:
                    self._halt(f"The LLM failed repeatedly ({exc}); switched to rule-based analysis.")
                return None

        self._consecutive_unavailable = 0
        out = parse_llm_output(raw)
        if out is None:
            self.stats.failures += 1
            return None
        out = _strip_refs(out)
        self.stats.successes += 1
        self.last_model = getattr(self.provider, "last_model_used", None) or getattr(self.provider, "model", None)
        if self.last_model:
            self.stats.models_used[self.last_model] = self.stats.models_used.get(self.last_model, 0) + 1
        with _CACHE_LOCK:
            while len(_CACHE) >= _CACHE_MAX:
                _CACHE.pop(next(iter(_CACHE)), None)
            _CACHE[key] = (out, self.last_model)
        return out


def ai_status() -> dict:
    settings = get_settings()
    p = get_provider()
    return {
        "provider": p.name,
        "enabled": p.enabled,
        "configured_provider": settings.llm_provider,
        "model": getattr(p, "model", None),
        "fallback_models": getattr(p, "models", [None])[1:] if hasattr(p, "models") else [],
        "issue": _last_provider_issue,
    }
