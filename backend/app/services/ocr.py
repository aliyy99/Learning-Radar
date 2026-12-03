from __future__ import annotations

import io
import logging
import threading
from dataclasses import dataclass

from .documents import DocumentContent, DocumentError

logger = logging.getLogger(__name__)

_engine = None
_engine_lock = threading.Lock()
_run_lock = threading.Lock()


def _get_engine():
    global _engine
    if _engine is None:
        with _engine_lock:
            if _engine is None:
                from rapidocr import ModelType, OCRVersion, RapidOCR

                # PP-OCRv6 "small" is multilingual (incl. Turkish) and ~2-3 s/page on CPU; "medium" is ~10x slower.
                _engine = RapidOCR(
                    params={
                        "Global.log_level": "warning",
                        "Det.ocr_version": OCRVersion.PPOCRV6,
                        "Det.model_type": ModelType.SMALL,
                        "Rec.ocr_version": OCRVersion.PPOCRV6,
                        "Rec.model_type": ModelType.SMALL,
                    }
                )
    return _engine


def warm_up() -> None:
    try:
        _get_engine()
    except Exception as exc:
        logger.warning("OCR engine could not be loaded yet: %s", exc)


@dataclass
class _Box:
    text: str
    x: float
    y: float
    h: float


def _to_lines(boxes: list[_Box]) -> list[str]:
    lines: list[list[_Box]] = []
    for b in sorted(boxes, key=lambda b: b.y):
        last = lines[-1] if lines else None
        if last and abs(b.y - sum(x.y for x in last) / len(last)) < 0.5 * max(b.h, last[0].h):
            last.append(b)
        else:
            lines.append([b])
    return [" ".join(b.text for b in sorted(line, key=lambda b: b.x)).strip() for line in lines]


def image_to_text(image: bytes) -> str:
    import numpy as np
    from PIL import Image

    with Image.open(io.BytesIO(image)) as img:
        arr = np.asarray(img.convert("RGB"))
    try:
        engine = _get_engine()
    except Exception as exc:
        logger.exception("OCR engine could not be loaded: %s", exc)
        raise DocumentError("The OCR engine could not be loaded (the first run needs internet to download it).", 503) from None
    with _run_lock:
        result = engine(arr)
    if not result.txts:
        return ""
    boxes = []
    for pts, text in zip(result.boxes, result.txts):
        ys = [p[1] for p in pts]
        boxes.append(_Box(text, min(p[0] for p in pts), (min(ys) + max(ys)) / 2, max(ys) - min(ys)))
    return "\n".join(line for line in _to_lines(boxes) if line)


def page_texts(content: DocumentContent) -> list[str]:
    texts = []
    for page in content.pages:
        texts.append(page.text if page.image is None else image_to_text(page.image))
    return texts
