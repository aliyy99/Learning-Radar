from __future__ import annotations

import io
import re
from dataclasses import dataclass
from difflib import SequenceMatcher

from . import ocr
from .documents import DocumentContent
from .ocr import Line, PageRead
from .worksheet_text import fold, follows, question_start, squash

PAD = 0.012
MIN_BAND = 0.03
ANCHOR_MATCH = 0.75
MIN_GAP = 0.012


@dataclass
class Crop:
    number: int
    page: int
    top: int
    bottom: int
    method: str  # ocr | gap (blank band between work) | page (area not found) | single (one-question assessment)


@dataclass
class _Start:
    number: int
    top: int
    method: str
    y: float  # top of the line that starts the solution, for ordering checks


def prepare(content: DocumentContent, with_layout: bool) -> list[PageRead]:
    """An upright image for every page that can be shown; OCR lines only when solutions must be told apart."""
    pages = []
    for page in content.pages:
        data = page.image or page.preview
        if data is None:
            pages.append(PageRead(page.text))
        elif not with_layout:
            pages.append(PageRead(page.text, _decode(data)))
        else:
            image, lines = ocr.layout(data)
            pages.append(PageRead(page.text or "\n".join(line.text for line in lines), image, lines))
    return pages


def _decode(data: bytes):
    import numpy as np
    from PIL import Image

    with Image.open(io.BytesIO(data)) as img:
        return np.asarray(img.convert("RGB"))


def _ink_rows(image):
    import numpy as np

    gray = image.mean(axis=2)
    # Relative to the paper's own brightness, so a grey photo still separates ink from paper.
    threshold = min(128.0, float(np.median(gray[::4, ::4])) - 50)
    return (gray < threshold).mean(axis=1) > 0.002


def ink_extent(image) -> tuple[int, int]:
    """Rows from the first to the last line with ink, padded; the whole page when nothing stands out."""
    import numpy as np

    rows = np.flatnonzero(_ink_rows(image))
    h = image.shape[0]
    if not len(rows):
        return 0, h
    pad = int(PAD * h)
    return max(0, int(rows[0]) - pad), min(h, int(rows[-1]) + 1 + pad)


def _transcript_starts(text: str, last: int | None) -> tuple[dict[int, str], int | None]:
    """Question numbers in the transcript, in order, each with the first line of work written after it."""
    found: dict[int, str] = {}
    waiting = None
    for raw in text.splitlines():
        line = squash(raw)
        if not line:
            continue
        start = question_start(line, last)
        if start and follows(start[0], last):
            n, rest = start
            found.setdefault(n, rest)
            waiting = n if not rest else None
            last = n
        elif waiting is not None:
            found[waiting] = line
            waiting = None
    return found, last


def _key(text: str) -> str:
    return re.sub(r"[\W_]", "", fold(text))


def _ocr_starts(lines: list[Line], height: int, numbers: set[int], expected: list[int], done: set[int], last: int | None):
    starts: list[_Start] = []
    for line in sorted(lines, key=lambda x: x.y0):
        start = question_start(squash(line.text), last)
        if not start:
            continue
        n = start[0]
        if n not in numbers or n in done or any(s.number == n for s in starts):
            continue
        if not (follows(n, last) or n in expected):
            continue
        pad = max(int(0.5 * (line.y1 - line.y0)), int(PAD * height))
        starts.append(_Start(n, max(0, int(line.y0) - pad), "ocr", line.y0))
        last = n
    return starts, last


def _between(starts: list[_Start], n: int, height: int) -> tuple[float, float]:
    """Where question n may start: below every lower-numbered start, above every higher-numbered one."""
    lo = max((s.y for s in starts if s.number < n), default=-1.0)
    hi = min((s.y for s in starts if s.number > n), default=float(height + 1))
    return lo, hi


def _anchored_starts(lines: list[Line], height: int, anchors: dict[int, str], missing: list[int], starts: list[_Start]):
    """Places numbers OCR misread by finding the line whose text is the work the transcript put after them."""
    found: list[_Start] = []
    for n in missing:
        key = _key(anchors.get(n, ""))
        if len(key) < 3:
            continue
        lo, hi = _between(starts + found, n, height)
        best, best_score = None, ANCHOR_MATCH
        for line in lines:
            if not lo < line.y0 < hi:
                continue
            text = _key(line.text)
            # The misread number ("Z)", "l.") is still at the front of the OCR line.
            score = max(SequenceMatcher(None, key, text[cut:]).ratio() for cut in range(4))
            if score > best_score:
                best, best_score = line, score
        if best is not None:
            pad = max(int(best.y1 - best.y0), int(PAD * height))
            found.append(_Start(n, max(0, int(best.y0) - pad), "ocr", best.y0))
    return found


def _blank_bands(image, from_top: bool) -> list[tuple[int, int]]:
    """(row where ink resumes, height of the blank band above it), for bands tall enough to separate work."""
    import numpy as np

    ink = _ink_rows(image)
    rows = np.flatnonzero(ink)
    if not len(rows):
        return []
    jumps = np.flatnonzero(np.diff(rows) > max(2, int(MIN_GAP * len(ink))))
    bands = [(int(rows[j + 1]), int(rows[j + 1] - rows[j])) for j in jumps]
    # The first ink only competes when the page opens with a question, not with the previous one's work.
    return [(int(rows[0]), len(ink)), *bands] if from_top else bands


def _gap_starts(image, missing: list[int], starts: list[_Start], from_top: bool) -> list[_Start]:
    """Places numbers neither OCR nor the transcript could pin down at the widest blank bands, in question order."""
    h = image.shape[0]
    bands = _blank_bands(image, from_top)
    found: list[_Start] = []
    groups: dict[tuple[float, float], list[int]] = {}
    for n in sorted(missing):
        groups.setdefault(_between(starts, n, h), []).append(n)
    for (lo, hi), group in groups.items():
        # Work right after the previous start belongs to it, so a band must leave room for that start's own lines.
        inside = [b for b in bands if (lo < 0 or lo + MIN_BAND * h < b[0]) and b[0] < hi]
        widest = sorted(sorted(inside, key=lambda b: -b[1])[: len(group)])
        if len(widest) < len(group):
            continue
        pad = int(PAD * h)
        found += [_Start(n, max(0, y - pad), "gap", y) for n, (y, _) in zip(group, widest)]
    return found


def locate_solutions(pages: list[PageRead], numbers: set[int]) -> list[Crop]:
    if len(numbers) == 1:
        (only,) = numbers
        return [Crop(only, i, 0, p.image.shape[0], "single") for i, p in enumerate(pages) if p.image is not None]

    crops: list[Crop] = []
    done: set[int] = set()
    last_text = last_ocr = None
    current = None
    for i, page in enumerate(pages):
        anchors, last_text = _transcript_starts(page.text, last_text)
        expected = [n for n in anchors if n in numbers and n not in done]
        if page.image is None:
            current = expected[-1] if expected else current
            done.update(expected)
            continue
        h = page.image.shape[0]
        starts, last_ocr = _ocr_starts(page.lines, h, numbers, expected, done, last_ocr)
        missing = [n for n in expected if n not in {s.number for s in starts}]
        if missing:
            starts += _anchored_starts(page.lines, h, anchors, missing, starts)
            missing = [n for n in missing if n not in {s.number for s in starts}]
        found = {s.number for s in starts}
        # A number OCR misread but whose neighbours were found on this page must be between them.
        skipped = [n for n in numbers if n not in done and n not in found and n < max(found, default=0)]
        missing = sorted({*missing, *skipped})
        if missing:
            first = next((squash(x) for x in page.text.splitlines() if x.strip()), "")
            starts += _gap_starts(page.image, missing, starts, question_start(first, None) is not None)
            missing = [n for n in missing if n not in {s.number for s in starts}]
        starts.sort(key=lambda s: s.top)

        ink_top, ink_bottom = ink_extent(page.image)
        first_top = starts[0].top if starts else ink_bottom
        # Work above the first number on a later page is the rest of the previous page's last question.
        if current is not None and first_top - ink_top >= MIN_BAND * h:
            crops.append(Crop(current, i, ink_top, first_top, "ocr"))
        for k, s in enumerate(starts):
            bottom = starts[k + 1].top if k + 1 < len(starts) else max(ink_bottom, s.top + int(MIN_BAND * h))
            if bottom > s.top:
                crops.append(Crop(s.number, i, s.top, min(bottom, h), s.method))
        crops.extend(Crop(n, i, 0, h, "page") for n in missing)

        done.update({s.number for s in starts}, missing)
        if starts:
            current = starts[-1].number
            last_ocr = max(last_ocr or 0, max(s.number for s in starts))
    return crops
