"""Gemini API client: JSON answers from the configured model, falling back to the second model."""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request

from ..config import get_settings

logger = logging.getLogger(__name__)

_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


class GeminiError(Exception):
    pass


def enabled() -> bool:
    return bool(get_settings().gemini_api_key.strip())


def models() -> list[str]:
    s = get_settings()
    return [m for m in dict.fromkeys((s.gemini_model.strip(), s.gemini_fallback_model.strip())) if m]


def _call(model: str, prompt: str) -> dict:
    s = get_settings()
    body = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.2},
    }
    req = urllib.request.Request(
        _URL.format(model=model),
        json.dumps(body).encode(),
        {"Content-Type": "application/json", "x-goog-api-key": s.gemini_api_key.strip()},
    )
    with urllib.request.urlopen(req, timeout=s.gemini_timeout_seconds) as r:
        out = json.loads(r.read())
    parts = (out.get("candidates") or [{}])[0].get("content", {}).get("parts") or []
    # Thinking models may return their reasoning as separate parts marked "thought".
    text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
    if not text.strip():
        reason = (out.get("candidates") or [{}])[0].get("finishReason") or out.get("promptFeedback")
        raise GeminiError(f"{model} returned no text ({reason})")
    data = json.loads(text)
    if not isinstance(data, dict):
        raise GeminiError(f"{model} did not return a JSON object")
    return data


def ask_json(prompt: str) -> tuple[dict, str]:
    """The JSON reply and the model that gave it; GeminiError when no configured model could answer."""
    failures = []
    for model in models():
        try:
            return _call(model, prompt), model
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode(errors="replace")[:300]
            failures.append(f"{model}: HTTP {exc.code}")
            logger.warning("Gemini %s failed with HTTP %s: %s", model, exc.code, detail)
        except (urllib.error.URLError, TimeoutError, ValueError, GeminiError) as exc:
            failures.append(f"{model}: {exc}")
            logger.warning("Gemini %s failed: %s", model, exc)
    raise GeminiError("; ".join(failures) or "no Gemini model is configured")
