from __future__ import annotations

import io
import logging
import threading
from dataclasses import dataclass, field
from typing import Any

from . import handwriting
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
class Line:
    text: str
    x0: float
    y0: float
    x1: float
    y1: float


@dataclass
class PageRead:
    text: str
    image: Any = None  # upright RGB array; None for pages that came with a text layer
    lines: list[Line] = field(default_factory=list)


@dataclass
class _Box:
    text: str
    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def y(self) -> float:
        return (self.y0 + self.y1) / 2

    @property
    def h(self) -> float:
        return self.y1 - self.y0


def _to_lines(boxes: list[_Box]) -> list[Line]:
    groups: list[list[_Box]] = []
    for b in sorted(boxes, key=lambda b: b.y):
        last = groups[-1] if groups else None
        if last and abs(b.y - sum(x.y for x in last) / len(last)) < 0.5 * max(b.h, last[0].h):
            last.append(b)
        else:
            groups.append([b])
    lines = []
    for group in groups:
        group.sort(key=lambda b: b.x0)
        text = " ".join(b.text for b in group).strip()
        if text:
            lines.append(Line(
                text, min(b.x0 for b in group), min(b.y0 for b in group),
                max(b.x1 for b in group), max(b.y1 for b in group),
            ))
    return lines


def _run(engine, arr):
    # Flags are passed every time: RapidOCR keeps per-call flags, so a cls-only call would otherwise stick.
    with _run_lock:
        result = engine(arr, use_det=True, use_cls=True, use_rec=True)
    return list(zip(result.boxes, result.txts, result.scores)) if result.txts else []


def _extent(pts) -> tuple[int, int, int, int]:
    xs, ys = [int(p[0]) for p in pts], [int(p[1]) for p in pts]
    return max(min(xs), 0), max(min(ys), 0), max(xs), max(ys)


def _sideways(found) -> bool:
    tall = chars = 0
    for pts, text, _ in found:
        if len(text) < 3:
            continue
        x0, y0, x1, y1 = _extent(pts)
        chars += len(text)
        if y1 - y0 > 1.5 * (x1 - x0):
            tall += len(text)
    return chars > 0 and tall > 0.5 * chars


def _upside_down(engine, arr, found) -> bool:
    # The recognizer garbles upside-down handwriting, but the line classifier still spots it. Single votes
    # are noisy (grid paper and logos fool it), so only confident votes count, weighted by line length.
    up = down = 0.0
    for pts, text, _ in sorted((f for f in found if len(f[1]) >= 3), key=lambda f: -len(f[1]))[:15]:
        x0, y0, x1, y1 = _extent(pts)
        if y1 - y0 < 8 or x1 - x0 < y1 - y0:
            continue
        with _run_lock:
            result = engine(arr[y0:y1, x0:x1].copy(), use_det=False, use_cls=True, use_rec=False)
        for label, score in getattr(result, "cls_res", None) or []:
            if score < 0.9:
                continue
            if label == "180":
                down += score * len(text)
            else:
                up += score * len(text)
    return down > up


# Measured on this project's samples: printed pages (clean, scanned or photographed) score 0.96-0.997,
# handwriting 0.91-0.93. Neat handwriting above the line is read well enough by OCR anyway.
HANDWRITING_CONFIDENCE = 0.945


def _read_image(image: bytes):
    """Returns the OCR text, its confidence (0-1), the page turned upright and its text lines."""
    import numpy as np
    from PIL import Image

    with Image.open(io.BytesIO(image)) as img:
        arr = np.asarray(img.convert("RGB"))
    try:
        engine = _get_engine()
    except Exception as exc:
        logger.exception("OCR engine could not be loaded: %s", exc)
        raise DocumentError("The OCR engine could not be loaded (the first run needs internet to download it).", 503) from None
    found = _run(engine, arr)
    # Photos often arrive turned with no EXIF hint: sideways lines show up as tall boxes; after turning
    # them level, the page may still be upside down.
    if _sideways(found):
        turned = np.ascontiguousarray(np.rot90(arr))
        turned_found = _run(engine, turned)
        if turned_found and not _sideways(turned_found):
            arr, found = turned, turned_found
    if found and _upside_down(engine, arr, found):
        turned = np.ascontiguousarray(np.rot90(arr, 2))
        turned_found = _run(engine, turned)
        if turned_found:
            arr, found = turned, turned_found
    if not found:
        return "", 0.0, arr, []
    boxes = []
    for pts, text, _ in found:
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        boxes.append(_Box(text, min(xs), min(ys), max(xs), max(ys)))
    chars = sum(len(text) for _, text, _ in found)
    confidence = sum(score * len(text) for _, text, score in found) / chars if chars else 0.0
    lines = _to_lines(boxes)
    return "\n".join(line.text for line in lines), confidence, arr, lines


def read(image: bytes) -> tuple[str, float, Any]:
    """Text, confidence (0-1) and the upright page of one image."""
    text, confidence, upright, _ = _read_image(image)
    return text, confidence, upright


def layout(image: bytes) -> tuple[Any, list[Line]]:
    _, _, upright, lines = _read_image(image)
    return upright, lines


def read_pages(content: DocumentContent) -> list[PageRead]:
    if content.reads is not None:
        return content.reads
    reads = []
    use_model = handwriting.enabled()
    for page in content.pages:
        if page.image is None:
            reads.append(PageRead(page.text))
            continue
        text, confidence, upright, lines = _read_image(page.image)
        if use_model and confidence < HANDWRITING_CONFIDENCE:
            written = handwriting.transcribe(upright)
            if written is None:
                use_model = False
                content.notes.append(
                    "The handwriting model (Ollama) is not running, so handwriting was read with basic OCR; "
                    "start Ollama for better results."
                )
            elif written:
                text = written
        reads.append(PageRead(text, upright, lines))
    content.reads = reads
    return reads


def page_texts(content: DocumentContent) -> list[str]:
    return [r.text for r in read_pages(content)]
