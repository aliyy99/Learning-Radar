"""Turning uploaded documents into something a model can read: text and page images.

The teacher can upload any common file, not only a photo:
- images (JPEG, PNG, WEBP, HEIC, GIF, BMP, TIFF)            -> page images
- PDF (typed or scanned)                                    -> text of every page + page images
- Word / PowerPoint / Excel (.docx .pptx .xlsx)             -> text (Word equations as a/b, x^2 ...) + embedded pictures
- OpenDocument (.odt .odp .ods)                             -> text + embedded pictures
- old Office files (.doc .xls .ppt) and RTF                 -> converted to PDF with LibreOffice if it is installed
- plain text, Markdown, CSV, HTML                           -> text

Everything is done locally with pypdfium2 / Pillow / the standard library; nothing here calls an AI service.
The file type is detected from the content, not from the name the browser sent.
"""

from __future__ import annotations

import base64
import binascii
import html
import io
import logging
import re
import shutil
import subprocess
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree import ElementTree as ET

from .ai_service import ImageInput

logger = logging.getLogger(__name__)

MAX_FILES = 10
MAX_FILE_BYTES = 25 * 1024 * 1024
MAX_UPLOAD_BYTES = 40 * 1024 * 1024
# What is sent to the model: the LLM API accepts at most ~20 MB of inline data per request
MAX_IMAGES = 10
MAX_IMAGE_BYTES = 4 * 1024 * 1024
MAX_IMAGES_TOTAL = 18 * 1024 * 1024
MAX_TEXT_CHARS = 60_000
MAX_PDF_PAGES = 30
IMAGE_LONG_SIDE = 2000
MIN_EMBEDDED_IMAGE_BYTES = 8 * 1024  # smaller pictures in Office files are usually icons/bullets
_ZIP_MEMBER_MAX = 60 * 1024 * 1024


class DocumentError(Exception):
    """A user-facing error with the HTTP status the route should return."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


@dataclass
class UploadedDocument:
    name: str
    data: bytes


@dataclass
class DocumentContent:
    texts: list[str] = field(default_factory=list)  # one entry per document that had text
    images: list[ImageInput] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        return not self.images and not any(t.strip() for t in self.texts)


# ---------------------------------------------------------------------------
# Decoding the upload
# ---------------------------------------------------------------------------
def decode_uploads(files: list[tuple[str, str]]) -> list[UploadedDocument]:
    """(file name, base64 or data: URL) pairs -> raw documents. Raises DocumentError for bad input."""
    if not files:
        raise DocumentError("Add at least one document")
    if len(files) > MAX_FILES:
        raise DocumentError(f"At most {MAX_FILES} files can be read at once")
    docs, total = [], 0
    for i, (name, encoded) in enumerate(files, start=1):
        label = (name or "").strip() or f"File {i}"
        payload = encoded.split(",", 1)[1] if encoded.startswith("data:") and "," in encoded else encoded
        try:
            data = base64.b64decode(payload, validate=True)
        except (binascii.Error, ValueError):
            raise DocumentError(f"“{label}” could not be decoded") from None
        if not data:
            raise DocumentError(f"“{label}” is empty")
        if len(data) > MAX_FILE_BYTES:
            raise DocumentError(f"“{label}” is larger than {MAX_FILE_BYTES // (1024 * 1024)} MB", 413)
        total += len(data)
        docs.append(UploadedDocument(label, data))
    if total > MAX_UPLOAD_BYTES:
        raise DocumentError(f"The files are larger than {MAX_UPLOAD_BYTES // (1024 * 1024)} MB in total", 413)
    return docs


# ---------------------------------------------------------------------------
# Images
# ---------------------------------------------------------------------------
_HEIF_BRANDS = {b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"mif1", b"msf1", b"heif"}
_MODEL_IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp", "image/heic", "image/heif"}


def sniff_image_type(data: bytes) -> str | None:
    """Detects the image format from its first bytes (the client-supplied type is not trusted)."""
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if len(data) >= 12 and data[4:8] == b"ftyp" and data[8:12] in _HEIF_BRANDS:
        return "image/heic" if data[8:12] in {b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis"} else "image/heif"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data.startswith(b"BM"):
        return "image/bmp"
    if data[:4] in (b"II*\x00", b"MM\x00*"):
        return "image/tiff"
    return None


def _encode_pil(img) -> ImageInput:
    """A Pillow image -> JPEG small enough for the model (long side ≤ IMAGE_LONG_SIDE)."""
    from PIL import Image

    if img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGBA")
        bg = Image.new("RGB", img.size, "white")  # transparent areas become white paper, not black
        bg.paste(img, mask=img.split()[-1])
        img = bg
    elif img.mode != "RGB":
        img = img.convert("RGB")
    img.thumbnail((IMAGE_LONG_SIDE, IMAGE_LONG_SIDE))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85, optimize=True)
    return ImageInput("image/jpeg", buf.getvalue())


def to_model_image(data: bytes) -> ImageInput | None:
    """Any supported image -> an image the model accepts. None if it cannot be read."""
    mime = sniff_image_type(data)
    if mime is None:
        return None
    if mime in _MODEL_IMAGE_TYPES and len(data) <= MAX_IMAGE_BYTES:
        return ImageInput(mime, data)
    try:
        from PIL import Image, ImageOps

        with Image.open(io.BytesIO(data)) as img:
            img.seek(0)  # first frame of a GIF / multi-page TIFF
            return _encode_pil(ImageOps.exif_transpose(img))
    except Exception as exc:  # HEIC without a plugin, corrupt file, ...
        logger.info("Image could not be converted (%s): %s", mime, exc)
        return ImageInput(mime, data) if mime in _MODEL_IMAGE_TYPES else None


# ---------------------------------------------------------------------------
# PDF
# ---------------------------------------------------------------------------
def _read_pdf(data: bytes, out: DocumentContent, label: str) -> str:
    import pypdfium2 as pdfium

    try:
        pdf = pdfium.PdfDocument(data)
    except pdfium.PdfiumError:
        raise DocumentError(f"“{label}” could not be opened as a PDF (it may be damaged or password protected)", 422) from None
    try:
        n = len(pdf)
        if n > MAX_PDF_PAGES:
            out.notes.append(f"“{label}” has {n} pages; only the first {MAX_PDF_PAGES} were read.")
        pages: list[str] = []
        skipped_images = 0
        for i in range(min(n, MAX_PDF_PAGES)):
            page = pdf[i]
            try:
                textpage = page.get_textpage()
                text = textpage.get_text_range().replace("\r\n", "\n").strip()
                textpage.close()
                if text:
                    pages.append(f"[Page {i + 1}]\n{text}")
                # The page image keeps what text extraction loses: fractions, figures, handwriting, scans
                if len(out.images) < MAX_IMAGES:
                    width, height = page.get_size()
                    scale = min(2.5, IMAGE_LONG_SIDE / max(width, height, 1))
                    out.images.append(_encode_pil(page.render(scale=scale).to_pil()))
                else:
                    skipped_images += 1
            finally:
                page.close()
        if skipped_images:
            out.notes.append(f"Only the text of {skipped_images} page(s) of “{label}” could be used (page image limit).")
        return "\n\n".join(pages)
    finally:
        pdf.close()


# ---------------------------------------------------------------------------
# Office Open XML (docx / pptx / xlsx) and OpenDocument (odt / odp / ods)
# ---------------------------------------------------------------------------
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_M = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"
_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_S = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_TXT = "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}"


def _zip_read(z: zipfile.ZipFile, name: str) -> bytes:
    info = z.getinfo(name)
    if info.file_size > _ZIP_MEMBER_MAX:
        raise DocumentError("The document contains a part that is too large to read", 413)
    return z.read(name)


def _xml(z: zipfile.ZipFile, name: str) -> ET.Element:
    return ET.fromstring(_zip_read(z, name))


def _wrap(s: str) -> str:
    s = s.strip()
    return s if re.fullmatch(r"[\w.,]+", s) else f"({s})"


def _math(el: ET.Element) -> str:
    """Word equation (OMML) -> plain text: fractions as a/b, powers as x^2, roots as sqrt(x)."""
    tag = el.tag

    def part(name: str) -> str:
        child = el.find(_M + name)
        return _math(child) if child is not None else ""

    if tag == _M + "t":
        return el.text or ""
    if tag == _M + "f":
        return f"{_wrap(part('num'))}/{_wrap(part('den'))}"
    if tag == _M + "sSup":
        return f"{part('e')}^{_wrap(part('sup'))}"
    if tag == _M + "sSub":
        return f"{part('e')}_{_wrap(part('sub'))}"
    if tag == _M + "sSubSup":
        return f"{part('e')}_{_wrap(part('sub'))}^{_wrap(part('sup'))}"
    if tag == _M + "rad":
        deg = part("deg").strip()
        return f"root({deg}, {part('e')})" if deg else f"sqrt({part('e')})"
    if tag == _M + "d":
        pr = el.find(_M + "dPr")

        def chr_of(name: str, default: str) -> str:
            node = pr.find(_M + name) if pr is not None else None
            return node.get(_M + "val", default) if node is not None else default

        items = [_math(e) for e in el.findall(_M + "e")]
        return chr_of("begChr", "(") + chr_of("sepChr", "|").join(items) + chr_of("endChr", ")")
    if tag == _M + "nary":
        pr = el.find(_M + "naryPr")
        node = pr.find(_M + "chr") if pr is not None else None
        sym = node.get(_M + "val", "∫") if node is not None else "∫"
        sub, sup = part("sub"), part("sup")
        return f"{sym}{'_' + _wrap(sub) if sub else ''}{'^' + _wrap(sup) if sup else ''} {part('e')}"
    if tag.endswith("Pr"):  # formatting properties hold no text
        return ""
    return "".join(_math(c) for c in el)


def _word_runs(el: ET.Element) -> str:
    tag = el.tag
    if tag == _W + "t":
        return el.text or ""
    if tag == _W + "tab":
        return "\t"
    if tag in (_W + "br", _W + "cr"):
        return "\n"
    if tag in (_M + "oMath", _M + "oMathPara"):
        return " " + _math(el).strip() + " "
    if tag in (_W + "del", _W + "instrText"):  # deleted tracked changes, field codes
        return ""
    return "".join(_word_runs(c) for c in el)


def _docx_text(z: zipfile.ZipFile) -> str:
    body = _xml(z, "word/document.xml").find(_W + "body")
    if body is None:
        return ""
    lines: list[str] = []

    def walk(el: ET.Element) -> None:
        for child in el:
            if child.tag == _W + "p":
                lines.append(re.sub(r"[ ]{2,}", " ", _word_runs(child)).strip())
            elif child.tag == _W + "tbl":
                for row in child.iter(_W + "tr"):
                    cells = [" ".join(_word_runs(p).strip() for p in tc.iter(_W + "p")).strip() for tc in row.iter(_W + "tc")]
                    lines.append(" | ".join(cells))
            else:
                walk(child)  # content controls (w:sdt) and similar wrappers

    walk(body)
    return "\n".join(lines)


def _pptx_text(z: zipfile.ZipFile) -> str:
    slides = sorted(
        (n for n in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)),
        key=lambda n: int(re.search(r"(\d+)\.xml$", n).group(1)),
    )
    out = []
    for i, name in enumerate(slides, start=1):
        paras = ["".join(t.text or "" for t in p.iter(_A + "t")) for p in _xml(z, name).iter(_A + "p")]
        out.append(f"[Slide {i}]\n" + "\n".join(p for p in paras if p.strip()))
    return "\n\n".join(out)


def _xlsx_text(z: zipfile.ZipFile) -> str:
    shared: list[str] = []
    if "xl/sharedStrings.xml" in z.namelist():
        shared = ["".join(t.text or "" for t in si.iter(_S + "t")) for si in _xml(z, "xl/sharedStrings.xml").iter(_S + "si")]
    sheets = sorted(n for n in z.namelist() if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n))
    out = []
    for name in sheets:
        rows = []
        for row in _xml(z, name).iter(_S + "row"):
            cells = []
            for c in row.iter(_S + "c"):
                v = c.find(_S + "v")
                if c.get("t") == "s" and v is not None and (v.text or "").isdigit() and int(v.text) < len(shared):
                    cells.append(shared[int(v.text)])
                elif c.get("t") == "inlineStr":
                    cells.append("".join(t.text or "" for t in c.iter(_S + "t")))
                elif v is not None:
                    cells.append(v.text or "")
            if any(x.strip() for x in cells):
                rows.append("\t".join(cells))
        out.append("\n".join(rows))
    return "\n\n".join(t for t in out if t)


def _odf_text(z: zipfile.ZipFile) -> str:
    def text_of(el: ET.Element) -> str:
        parts = [el.text or ""]
        for c in el:
            if c.tag == _TXT + "s":
                parts.append(" " * int(c.get(_TXT + "c", "1") or 1))
            elif c.tag == _TXT + "tab":
                parts.append("\t")
            elif c.tag == _TXT + "line-break":
                parts.append("\n")
            else:
                parts.append(text_of(c))
            parts.append(c.tail or "")
        return "".join(parts)

    root = _xml(z, "content.xml")
    return "\n".join(text_of(p).strip() for p in root.iter() if p.tag in (_TXT + "p", _TXT + "h"))


def _embedded_images(z: zipfile.ZipFile, prefixes: tuple[str, ...], out: DocumentContent) -> None:
    names = sorted(n for n in z.namelist() if n.startswith(prefixes) and not n.endswith("/"))
    for name in names:
        if len(out.images) >= MAX_IMAGES:
            out.notes.append("Some pictures in the document were skipped (picture limit).")
            return
        info = z.getinfo(name)
        if info.file_size < MIN_EMBEDDED_IMAGE_BYTES or info.file_size > _ZIP_MEMBER_MAX:
            continue
        img = to_model_image(z.read(name))
        if img is not None:
            out.images.append(img)


def _read_zip(data: bytes, out: DocumentContent, label: str) -> str:
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise DocumentError(f"“{label}” is damaged and could not be opened", 422) from None
    with z:
        names = set(z.namelist())
        try:
            if "word/document.xml" in names:
                text, media = _docx_text(z), ("word/media/",)
            elif "ppt/presentation.xml" in names:
                text, media = _pptx_text(z), ("ppt/media/",)
            elif "xl/workbook.xml" in names:
                text, media = _xlsx_text(z), ("xl/media/",)
            elif "content.xml" in names and "mimetype" in names and z.read("mimetype").startswith(
                b"application/vnd.oasis.opendocument."
            ):
                text, media = _odf_text(z), ("Pictures/",)
            else:
                raise DocumentError(f"“{label}” is a ZIP archive, not a document. Upload the files inside it instead.", 415)
        except ET.ParseError:
            raise DocumentError(f"“{label}” is damaged and could not be read", 422) from None
        _embedded_images(z, media, out)
        return text


# ---------------------------------------------------------------------------
# Old Office formats / RTF via LibreOffice (optional)
# ---------------------------------------------------------------------------
def _soffice() -> str | None:
    found = shutil.which("soffice") or shutil.which("libreoffice")
    if found:
        return found
    for base in (r"C:\Program Files\LibreOffice", r"C:\Program Files (x86)\LibreOffice"):
        exe = Path(base) / "program" / "soffice.exe"
        if exe.exists():
            return str(exe)
    return None


def _convert_to_pdf(data: bytes, suffix: str) -> bytes | None:
    exe = _soffice()
    if exe is None:
        return None
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / f"input{suffix}"
        src.write_bytes(data)
        profile = (Path(tmp) / "profile").as_uri()  # a private profile so an open LibreOffice window does not interfere
        try:
            subprocess.run(
                [exe, f"-env:UserInstallation={profile}", "--headless", "--convert-to", "pdf", "--outdir", tmp, str(src)],
                capture_output=True, timeout=120, check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            logger.warning("LibreOffice conversion failed: %s", exc)
            return None
        pdf = Path(tmp) / "input.pdf"
        return pdf.read_bytes() if pdf.exists() else None


def _rtf_to_text(raw: str) -> str:
    """A rough RTF -> text fallback when LibreOffice is not available."""
    text = re.sub(r"\\'([0-9a-fA-F]{2})", lambda m: bytes([int(m.group(1), 16)]).decode("cp1254", "replace"), raw)
    text = re.sub(r"\\u(-?\d+)\??", lambda m: chr(int(m.group(1)) % 65536), text)
    text = re.sub(r"\\(par|line)\b ?", "\n", text)
    text = re.sub(r"\\tab\b ?", "\t", text)
    text = re.sub(r"\{\\\*[^{}]*\}", "", text)
    text = re.sub(r"\\[a-zA-Z]+-?\d* ?", "", text)
    return re.sub(r"[{}]", "", text).strip()


# ---------------------------------------------------------------------------
# Plain text
# ---------------------------------------------------------------------------
def _decode_text(data: bytes) -> str | None:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        candidates = ("utf-16",)
    else:
        candidates = ("utf-8-sig", "cp1254")  # cp1254 = Turkish Windows encoding of older text files
    for enc in candidates:
        try:
            text = data.decode(enc)
        except UnicodeDecodeError:
            continue
        sample = text[:5000]
        bad = sum(1 for ch in sample if ord(ch) < 32 and ch not in "\n\r\t\f")
        if sample and bad / len(sample) < 0.01:
            return text
    return None


def _html_to_text(raw: str) -> str:
    raw = re.sub(r"(?is)<(script|style)\b.*?</\1>", "", raw)
    raw = re.sub(r"(?i)<br\s*/?>|</(p|div|li|tr|h\d)>", "\n", raw)
    return html.unescape(re.sub(r"<[^>]+>", "", raw))


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
SUPPORTED_TYPES = "images, PDF, Word, PowerPoint, Excel, OpenDocument, RTF or text files"


def _read_one(doc: UploadedDocument, out: DocumentContent) -> str:
    data, label = doc.data, doc.name
    if data.startswith(b"%PDF"):
        return _read_pdf(data, out, label)
    if sniff_image_type(data):
        if len(out.images) >= MAX_IMAGES:
            out.notes.append(f"“{label}” was skipped: at most {MAX_IMAGES} pages/pictures can be read at once.")
            return ""
        img = to_model_image(data)
        if img is None:
            raise DocumentError(f"“{label}” is an image format that could not be read. Save it as JPEG or PNG.", 415)
        out.images.append(img)
        return ""
    if data.startswith(b"PK\x03\x04"):
        return _read_zip(data, out, label)
    if data.startswith(b"\xd0\xcf\x11\xe0") or data.startswith(b"{\\rtf"):
        suffix = ".rtf" if data.startswith(b"{\\rtf") else Path(label).suffix.lower() or ".doc"
        pdf = _convert_to_pdf(data, suffix)
        if pdf is not None:
            return _read_pdf(pdf, out, label)
        if suffix == ".rtf":
            return _rtf_to_text(data.decode("latin-1"))
        raise DocumentError(
            f"“{label}” is an old Office file (.doc/.xls/.ppt). Save it as .docx or PDF and upload it again "
            "(or install LibreOffice so these files can be read).",
            415,
        )
    text = _decode_text(data)
    if text is None:
        raise DocumentError(f"“{label}” is not a supported file. Upload {SUPPORTED_TYPES}.", 415)
    if re.search(r"(?i)<(html|body|p|div|table)\b", text[:5000]):
        text = _html_to_text(text)
    return text


def read_documents(docs: list[UploadedDocument]) -> DocumentContent:
    """Extracts text and page images from all uploaded documents (in the order given)."""
    out = DocumentContent()
    for doc in docs:
        text = re.sub(r"\n{3,}", "\n\n", _read_one(doc, out)).strip()
        if text:
            out.texts.append(text)
    total = sum(len(t) for t in out.texts)
    if total > MAX_TEXT_CHARS:
        out.notes.append("The documents are very long; only the beginning was read.")
        kept, budget = [], MAX_TEXT_CHARS
        for t in out.texts:
            if budget <= 0:
                break
            kept.append(t[:budget])
            budget -= len(t)
        out.texts = kept
    size = 0
    for i, img in enumerate(out.images):
        size += len(img.data)
        if size > MAX_IMAGES_TOTAL:
            out.notes.append("Some pages were not sent as images because the files are too large in total.")
            out.images = out.images[:i]
            break
    if out.empty:
        raise DocumentError("Nothing readable was found in the file(s).", 422)
    return out
