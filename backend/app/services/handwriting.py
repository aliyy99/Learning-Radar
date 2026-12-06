from __future__ import annotations

import base64
import io
import json
import logging
import re
import urllib.error
import urllib.request

from ..config import get_settings

logger = logging.getLogger(__name__)

_PROMPT = (
    "Transcribe the handwritten text in this image exactly as it is written. "
    "Keep the original language (usually Turkish, with ç ğ ı İ ö ş ü), the line breaks, question numbers, "
    "answer options such as A) B) C) D), and math symbols. "
    "Do not correct spelling, translate, solve, summarize or explain anything. "
    "Output only the transcribed text."
)
# Gemma 3 sees every image at 896 px, so a larger upload only costs time.
_MAX_SIDE = 1024
_FENCE = re.compile(r"^```[a-zA-Z]*\s*|\s*```$")


def enabled() -> bool:
    return bool(get_settings().handwriting_model)


def _keep_alive(value: str) -> str | int:
    return int(value) if value.lstrip("-").isdigit() else value


def _generate(payload: dict) -> dict:
    s = get_settings()
    body = {"model": s.handwriting_model, "keep_alive": _keep_alive(s.handwriting_keep_alive), **payload}
    req = urllib.request.Request(
        f"{s.ollama_url.rstrip('/')}/api/generate", json.dumps(body).encode(), {"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=s.handwriting_timeout_seconds) as r:
        return json.loads(r.read())


def warm_up() -> None:
    if not enabled():
        return
    try:
        _generate({})
    except Exception as exc:
        logger.warning("Handwriting model could not be loaded (is Ollama running?): %s", exc)


def _jpeg(page) -> str:
    from PIL import Image

    img = Image.fromarray(page)
    img.thumbnail((_MAX_SIDE, _MAX_SIDE))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=92)
    return base64.b64encode(buf.getvalue()).decode()


def transcribe(page) -> str | None:
    """Reads an upright page (RGB array); None when the model cannot be reached."""
    try:
        out = _generate({
            "prompt": _PROMPT,
            "images": [_jpeg(page)],
            "stream": False,
            # A cap on length stops the rare runaway repetition loop of small models.
            "options": {"temperature": 0, "num_predict": 2048},
        })
    except Exception as exc:
        logger.warning("Handwriting model failed, falling back to OCR: %s", exc)
        return None
    return _FENCE.sub("", out.get("response", "")).strip()


def ask_json(prompt: str, max_tokens: int = 300) -> dict:
    """A JSON answer from the local model. ConnectionError when it cannot be reached, ValueError when the reply is no JSON object."""
    try:
        out = _generate({
            "prompt": prompt,
            "stream": False,
            "format": "json",
            "options": {"temperature": 0, "num_predict": max_tokens},
        })
    except urllib.error.HTTPError as exc:
        # Ollama answered but failed on this request (it happens now and then with JSON output); worth a retry.
        raise ValueError(f"The local model failed: {exc}") from exc
    except Exception as exc:
        logger.warning("The local model could not be reached: %s", exc)
        raise ConnectionError(str(exc)) from exc
    data = json.loads(_FENCE.sub("", out.get("response", "").strip()))
    if not isinstance(data, dict):
        raise ValueError("The model's reply is not a JSON object")
    return data
