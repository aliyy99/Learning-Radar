"""LLM layer: provider-independent interface + structured output validation.

All diagnosis is done by the LLM. For one question at a time the model receives the question, its correct
answer and a batch of anonymous student answers; it decides whether each answer is correct, assigns a status
and classifies the error into a category. Categories are created by the model itself on the fly and passed
on to the next questions so that they can be reused (see diagnosis_engine).

Providers:
- `none`   -> NullProvider (LLM disabled; analysis cannot run)
- `gemini` -> GeminiProvider (Google Gemini API, compatible with the free tier)
To add a new provider, write a class derived from `LLMProvider` and register it in the
`_PROVIDERS` dictionary.

Free tier protection (AIService):
- At most `LLM_MAX_CALLS_PER_RUN` calls per analysis
- At least `LLM_MIN_INTERVAL_SECONDS` wait between calls
- If the quota (HTTP 429) is exceeded: retries once if a short wait time is reported, otherwise
  stops the LLM for the rest of that analysis (circuit breaker); the remaining answers are marked as not analyzed
- Validated LLM output for the same request is cached in memory

Security/privacy:
- The API key is read only from backend environment variables; it is never written to logs or error messages.
- No student name/code is sent to the LLM; only an anonymous reference, the question, the answer and the reasoning.
- LLM output is validated with Pydantic; if invalid, it is ignored and those answers are marked as not analyzed.
"""

from __future__ import annotations

import base64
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

logger = logging.getLogger(__name__)

# The LLM cannot produce "confirmed_pattern" by looking at a single question; this status is only
# assigned by diagnosis_engine when the same category is seen in several independent questions.
LLMStatus = Literal["likely_misconception", "needs_followup", "no_issue_detected", "unknown"]


def _str_list(v):
    if v is None:
        return []
    if isinstance(v, str):
        return [v] if v.strip() else []
    return [str(x).strip() for x in v if str(x).strip()]


class LLMCategory(BaseModel):
    """A new error category the LLM created while reading the answers, with a teaching activity for it."""

    code: str = Field(min_length=1)
    name: str = Field(min_length=1)
    description: str = Field(min_length=1)
    activity_title: str = Field(min_length=1)
    method: str = ""
    duration_minutes: int = Field(default=15, ge=1, le=180)
    materials: list[str] = Field(default_factory=list)
    steps: list[str] = Field(min_length=1)
    followup_questions: list[str] = Field(default_factory=list)

    @field_validator("materials", "steps", "followup_questions", mode="before")
    @classmethod
    def _lists(cls, v):
        return _str_list(v)


class LLMAnswerDiagnosis(BaseModel):
    """The LLM's interpretation of one student's answer."""

    student_id: str
    is_correct: bool
    status: LLMStatus
    category_code: str | None = None
    evidence: str = Field(min_length=1)
    explanation: str = Field(min_length=1)
    confidence: float = Field(ge=0.0, le=1.0)
    recommended_intervention: str = ""

    @field_validator("category_code", mode="before")
    @classmethod
    def _empty_code_to_none(cls, v):
        if v is None:
            return None
        v = str(v).strip()
        return None if v.lower() in ("", "null", "none") else v


class LLMQuestionOutput(BaseModel):
    """JSON expected from the LLM for one question and a batch of answers."""

    question_id: str = ""
    new_categories: list[LLMCategory] = Field(default_factory=list)
    diagnoses: list[LLMAnswerDiagnosis] = Field(min_length=1)


def extract_json_object(raw: str | None) -> dict | None:
    """Pulls the single JSON object out of raw LLM text (strips ```json fences and surrounding text)."""
    if not raw:
        return None
    text = raw.strip()
    # Strip ```json ... ``` blocks and the surrounding text
    fenced = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.DOTALL)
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
    return data if isinstance(data, dict) else None


def parse_llm_output(raw: str | None) -> LLMQuestionOutput | None:
    """Converts raw LLM text into validated output. None if invalid (controlled error handling)."""
    data = extract_json_object(raw)
    if data is None:
        return None
    try:
        return LLMQuestionOutput.model_validate(data)
    except ValidationError as exc:
        logger.warning("LLM output does not match the schema: %s", exc.errors()[:3])
        return None


# ---------------------------------------------------------------------------
# Provider abstraction
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class ImageInput:
    """An image sent to a multimodal model (e.g. a photo of a worksheet)."""

    mime_type: str
    data: bytes


class LLMProvider(ABC):
    name: str = "base"
    supports_images: bool = False

    @property
    def enabled(self) -> bool:
        return True

    def complete_vision_json(
        self,
        system_prompt: str,
        user_prompt: str,
        images: list[ImageInput],
        schema: dict | None = None,
        deadline: float | None = None,
    ) -> str:
        """Like complete_json, but the model also sees the images. `schema` is the JSON schema of the answer."""
        raise NotImplementedError(f"The {self.name} provider cannot read images")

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


# Gemini's schema-constrained JSON output (responseJsonSchema) — same contract as LLMQuestionOutput.
_STR = {"type": "string"}
_STR_LIST = {"type": "array", "items": _STR}
GEMINI_RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "question_id": _STR,
        "new_categories": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "code": _STR,
                    "name": _STR,
                    "description": _STR,
                    "activity_title": _STR,
                    "method": _STR,
                    "duration_minutes": {"type": "integer", "minimum": 1, "maximum": 180},
                    "materials": _STR_LIST,
                    "steps": _STR_LIST,
                    "followup_questions": _STR_LIST,
                },
                "required": [
                    "code", "name", "description", "activity_title", "method",
                    "duration_minutes", "materials", "steps", "followup_questions",
                ],
            },
        },
        "diagnoses": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "student_id": _STR,
                    "is_correct": {"type": "boolean"},
                    "status": {"type": "string", "enum": ["likely_misconception", "needs_followup", "no_issue_detected", "unknown"]},
                    "category_code": {"type": ["string", "null"]},
                    "evidence": _STR,
                    "explanation": _STR,
                    "confidence": {"type": "number", "minimum": 0, "maximum": 1},
                    "recommended_intervention": _STR,
                },
                "required": [
                    "student_id", "is_correct", "status", "category_code", "evidence",
                    "explanation", "confidence", "recommended_intervention",
                ],
            },
        },
    },
    "required": ["question_id", "new_categories", "diagnoses"],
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
    supports_images = True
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

    def _body(
        self, system_prompt: str, user_prompt: str, images: tuple[ImageInput, ...] = (), schema: dict | None = None
    ) -> dict:
        gen: dict = {"responseMimeType": "application/json"}
        if self._use_schema and schema is not None:
            gen["responseJsonSchema"] = schema
        parts: list[dict] = [
            {"inlineData": {"mimeType": img.mime_type, "data": base64.b64encode(img.data).decode("ascii")}}
            for img in images
        ]
        parts.append({"text": user_prompt})
        return {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": gen,
        }

    @staticmethod
    def _remaining(deadline: float | None) -> float | None:
        return None if deadline is None else deadline - time.monotonic()

    def _call_model(
        self,
        model: str,
        system_prompt: str,
        user_prompt: str,
        deadline: float | None = None,
        images: tuple[ImageInput, ...] = (),
        schema: dict | None = GEMINI_RESPONSE_SCHEMA,
    ) -> str:
        for _ in range(2):  # the second round is only for falling back to schema-less mode
            remaining = self._remaining(deadline)
            if remaining is not None and remaining < 2:
                raise LLMUnavailable("AI time budget exhausted", timeout=True)
            timeout = self._timeout if remaining is None else min(self._timeout, remaining)
            try:
                r = self._client.post(
                    f"/models/{model}:generateContent",
                    json=self._body(system_prompt, user_prompt, images, schema),
                    timeout=timeout,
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
        return self._generate(system_prompt, user_prompt, deadline)

    def complete_vision_json(
        self,
        system_prompt: str,
        user_prompt: str,
        images: list[ImageInput],
        schema: dict | None = None,
        deadline: float | None = None,
    ) -> str:
        return self._generate(system_prompt, user_prompt, deadline, tuple(images), schema)

    def _generate(
        self,
        system_prompt: str,
        user_prompt: str,
        deadline: float | None = None,
        images: tuple[ImageInput, ...] = (),
        schema: dict | None = GEMINI_RESPONSE_SCHEMA,
    ) -> str:
        """Primary model + fallback chain, shared by text and image requests."""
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
                    text = self._call_model(model, system_prompt, user_prompt, deadline, images, schema)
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
SYSTEM_PROMPT = """You are a learning analytics assistant that helps teachers understand the thinking errors behind student answers.
You receive ONE question from an assessment, its correct answer and the answers (with optional written reasoning) of several students.
The students are identified only by anonymous references such as "A07".

For EVERY student answer:
1. Decide whether the final answer is correct (is_correct). Accept equivalent forms of the correct answer
   (e.g. an unsimplified fraction, a different wording of the same idea, a different but valid notation).
2. Choose a status:
   - "no_issue_detected": the answer is correct and nothing in the reasoning suggests flawed thinking. category_code = null.
   - "likely_misconception": the answer and/or the reasoning give clear, concrete evidence of a specific thinking error.
   - "needs_followup": there is some evidence but not enough to be sure. Use it for a wrong answer without reasoning
     (a single wrong answer is rarely conclusive), for a correct answer reached with a flawed strategy, or for a guess.
   - "unknown": the cause of the error cannot be interpreted from the data. category_code = null.
3. For "likely_misconception" and "needs_followup", classify the error into an error category (category_code).
4. Tie every diagnosis to concrete evidence in the student's answer/reasoning (evidence), and explain the possible
   thinking behind it (explanation). confidence (0..1) is your own estimate of how well the evidence supports it.
5. recommended_intervention: a concrete next step for this student (a follow-up question to ask or a short activity).

Error categories:
- existing_categories lists the categories already created for this assessment (possibly from other questions).
  REUSE an existing category whenever the error fits it — recurring categories across questions are how recurring
  patterns are detected.
- Create a new category (in new_categories) only when no existing category fits. Number new codes starting at
  next_category_code and counting up (e.g. C4, C5, ...).
- A category names a TYPE of thinking error (a misconception, or a process error such as an arithmetic slip),
  general enough to recur in other questions on this topic. Do not create a category that just restates one answer.
- For each new category write a short teaching activity the teacher can run with the students who have this error:
  activity_title, method, duration_minutes, materials, steps (3-5) and followup_questions (2-3) to check understanding.

Rules:
- Rely only on the given question, correct answer, student answers, reasoning, topic and learning objective.
- NEVER comment on a student's personality, intelligence or long-term ability. Do not grade.
- Return exactly one diagnosis for every student_id in the input.
- Write all text fields in English. In text fields say "the student"; never write the student_id reference.
- Do not use the "confirmed_pattern" status.
- Your output must be ONLY a single JSON object matching this schema; write no other text:
{"question_id": str,
 "new_categories": [{"code": str, "name": str, "description": str, "activity_title": str, "method": str,
                     "duration_minutes": int, "materials": [str], "steps": [str], "followup_questions": [str]}],
 "diagnoses": [{"student_id": str, "is_correct": bool,
                "status": "likely_misconception" | "needs_followup" | "no_issue_detected" | "unknown",
                "category_code": str | null, "evidence": str, "explanation": str, "confidence": 0..1,
                "recommended_intervention": str}]}
"""


@dataclass
class AnswerItem:
    student_id: str  # anonymous reference, e.g. "A07" — NOT the real name or student code
    answer: str
    reasoning: str = ""


@dataclass
class AIRequest:
    """One question and a batch of student answers to it."""

    question_id: str
    question_text: str
    correct_answer: str
    answers: list[AnswerItem]
    concept: str = ""
    subject: str = ""
    topic: str = ""
    grade: int | None = None
    learning_objective: str = ""
    existing_categories: list[dict] = field(default_factory=list)  # [{code, name, description}]
    next_category_code: str = "C1"


def build_user_prompt(req: AIRequest) -> str:
    return json.dumps(
        {
            "subject": req.subject,
            "topic": req.topic,
            "grade": req.grade,
            "learning_objective": req.learning_objective,
            "question_id": req.question_id,
            "question": req.question_text,
            "concept": req.concept,
            "correct_answer": req.correct_answer,
            "existing_categories": req.existing_categories,
            "next_category_code": req.next_category_code,
            "student_answers": [
                {"student_id": a.student_id, "answer": a.answer, "reasoning": a.reasoning} for a in req.answers
            ],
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
_CACHE: dict[str, tuple[LLMQuestionOutput, str | None]] = {}
_CACHE_MAX = 200
_CACHE_LOCK = threading.Lock()  # analyses may run concurrently in FastAPI worker threads
_ANON_REF_RE = re.compile(r"\bA\d{2,}\b")


def clear_cache() -> None:
    with _CACHE_LOCK:
        _CACHE.clear()


def _strip_refs(out: LLMQuestionOutput) -> LLMQuestionOutput:
    """Removes anonymous student references (A01…) from free text so they never show up in the UI."""

    def clean(s: str) -> str:
        return _ANON_REF_RE.sub("the student", s)

    diags = [
        d.model_copy(update={f: clean(getattr(d, f)) for f in ("evidence", "explanation", "recommended_intervention")})
        for d in out.diagnoses
    ]
    return out.model_copy(update={"diagnoses": diags})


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

    def _cache_key(self, system: str, user: str) -> str:
        model = getattr(self.provider, "model", "")
        return hashlib.sha256(f"{self.provider.name}|{model}|{system}|{user}".encode()).hexdigest()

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

    def analyze(self, req: AIRequest) -> LLMQuestionOutput | None:
        """Asks the LLM to diagnose a batch of answers to one question. Any error returns None."""
        if not self.enabled:
            return None
        system = SYSTEM_PROMPT
        user = build_user_prompt(req)
        key = self._cache_key(system, user)
        with _CACHE_LOCK:
            cached = _CACHE.get(key)
        if cached is not None:
            self.stats.cache_hits += 1
            out, self.last_model = cached
            return out
        if not self._halted and self.budget_seconds > 0 and time.monotonic() - self._started > self.budget_seconds:
            self._halt(
                f"The AI time allotted for the analysis ({self.budget_seconds:.0f} s) ran out; "
                "the remaining answers could not be analyzed. Run the analysis again to complete them."
            )
        if self._halted or self.stats.calls >= self.max_calls:
            if not self._halted:
                self._halt(
                    f"The per-analysis LLM call limit ({self.max_calls}) was reached; the remaining answers could not "
                    "be analyzed. Increase LLM_MAX_CALLS_PER_RUN or LLM_BATCH_SIZE."
                )
            self.stats.skipped += 1
            return None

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
                self._halt("LLM quota/rate limit exceeded; the remaining answers in this analysis could not be analyzed.")
                return None
            except LLMUnavailable as exc:
                self.stats.failures += 1
                self.stats.unavailable += 1
                self._consecutive_unavailable += 1
                if self._consecutive_unavailable >= 2:
                    self._halt(
                        f"Gemini models are currently busy or not responding ({exc}); "
                        "the remaining answers could not be analyzed. You can run it again a bit later."
                    )
                return None
            except Exception as exc:
                self.stats.failures += 1
                logger.warning("LLM call failed (%s): %s", self.provider.name, exc)
                if self.stats.failures >= 3 and self.stats.successes == 0:
                    self._halt(f"The LLM failed repeatedly ({exc}); the analysis was stopped.")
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


def provider_issue() -> str | None:
    """Why the LLM is disabled (for user-facing error messages); None if it is enabled."""
    status = ai_status()
    if status["enabled"]:
        return None
    return status["issue"] or "LLM_PROVIDER is set to 'none'"
