from __future__ import annotations

import base64
import io
import json
import logging
import re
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
_LOCATE_PROMPT = (
    "This is a page of a student's answer sheet. The student wrote the solution of each question under its "
    "question number (for example 1), 2. or Soru 3). Find the solutions of questions {numbers} on the page. "
    "For each one give the top and the bottom edge of its whole solution area as a number from 0 (top edge of "
    "the image) to 1000 (bottom edge of the image). Reply with JSON only, in this form: "
    '{{"solutions": [{{"question": <number>, "top": <0-1000>, "bottom": <0-1000>}}]}}'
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


def locate(page, numbers: list[int]) -> dict[int, tuple[int, int]] | None:
    """Vertical range (0-1000 of the page height) of each numbered solution; None when the model cannot be reached."""
    listed = ", ".join(str(n) for n in numbers)
    try:
        out = _generate({
            "prompt": _LOCATE_PROMPT.format(numbers=listed),
            "images": [_jpeg(page)],
            "stream": False,
            "format": "json",
            "options": {"temperature": 0, "num_predict": 512},
        })
    except Exception as exc:
        logger.warning("Handwriting model could not locate the solutions: %s", exc)
        return None
    return parse_ranges(out.get("response", ""), numbers)


def parse_ranges(raw: str, numbers: list[int]) -> dict[int, tuple[int, int]]:
    try:
        data = json.loads(_FENCE.sub("", raw.strip()))
    except ValueError:
        return {}
    items = data.get("solutions") if isinstance(data, dict) else data
    if not isinstance(items, list):
        return {}
    wanted, found = set(numbers), {}
    for item in items:
        if not isinstance(item, dict):
            continue
        digits = re.search(r"\d+", str(item.get("question", "")))
        try:
            top, bottom = float(item["top"]), float(item["bottom"])
        except (KeyError, TypeError, ValueError):
            continue
        if digits is None:
            continue
        n = int(digits.group())
        if n in wanted and n not in found and 0 <= top < bottom <= 1000:
            found[n] = (int(top), int(bottom))
    out: dict[int, tuple[int, int]] = {}
    prev = None
    for n, (top, bottom) in sorted(found.items(), key=lambda kv: kv[1][0]):
        if prev is not None and top < out[prev][1]:
            if top <= out[prev][0]:
                continue
            out[prev] = (out[prev][0], top)
        out[n] = (top, bottom)
        prev = n
    return out
