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

logger = logging.getLogger(__name__)


MAX_FILES = 10
MAX_FILE_BYTES = 25 * 1024 * 1024
MAX_UPLOAD_BYTES = 40 * 1024 * 1024
MAX_IMAGE_PAGES = 12
MAX_TEXT_CHARS = 60_000
MAX_PDF_PAGES = 30
IMAGE_LONG_SIDE = 2400
MIN_PAGE_TEXT_CHARS = 20
MIN_EMBEDDED_IMAGE_BYTES = 8 * 1024  # smaller pictures in Office files are usually icons/bullets
_ZIP_MEMBER_MAX = 60 * 1024 * 1024


class DocumentError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


@dataclass
class UploadedDocument:
    name: str
    data: bytes


@dataclass
class Page:
    text: str = ""
    image: bytes | None = None  # PNG; set only when the page has no text layer and must be OCR'd
    preview: bytes | None = None  # PNG render of a text-layer PDF page, only when previews were asked for


@dataclass
class DocumentContent:
    pages: list[Page] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    keep_previews: bool = False
    reads: list | None = field(default=None, repr=False)  # cache of ocr.read_pages

    @property
    def image_pages(self) -> int:
        return sum(1 for p in self.pages if p.image is not None)

    def add_text(self, text: str, preview: bytes | None = None) -> None:
        text = re.sub(r"\n{3,}", "\n\n", text).strip()
        if text:
            self.pages.append(Page(text=text, preview=preview))

    def add_image(self, image: bytes, label: str) -> bool:
        if self.image_pages >= MAX_IMAGE_PAGES:
            note = f"Only the first {MAX_IMAGE_PAGES} scanned pages/photos are read at once; “{label}” was partly skipped."
            if note not in self.notes:
                self.notes.append(note)
            return False
        self.pages.append(Page(image=image))
        return True


def decode_uploads(files: list[tuple[str, str]]) -> list[UploadedDocument]:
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


_HEIF_BRANDS = {b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"mif1", b"msf1", b"heif"}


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


def _encode_pil(img) -> bytes:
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
    img.save(buf, "PNG")  # lossless: JPEG artifacts measurably hurt OCR of handwriting
    return buf.getvalue()


def normalize_image(data: bytes) -> bytes | None:
    if sniff_image_type(data) is None:
        return None
    try:
        from PIL import Image, ImageOps

        with Image.open(io.BytesIO(data)) as img:
            img.seek(0)
            return _encode_pil(ImageOps.exif_transpose(img))
    except Exception as exc:
        logger.info("Image could not be opened: %s", exc)
        return None


def _read_pdf(data: bytes, out: DocumentContent, label: str) -> None:
    import pypdfium2 as pdfium

    try:
        pdf = pdfium.PdfDocument(data)
    except pdfium.PdfiumError:
        raise DocumentError(f"“{label}” could not be opened as a PDF (it may be damaged or password protected)", 422) from None
    try:
        n = len(pdf)
        if n > MAX_PDF_PAGES:
            out.notes.append(f"“{label}” has {n} pages; only the first {MAX_PDF_PAGES} were read.")
        for i in range(min(n, MAX_PDF_PAGES)):
            page = pdf[i]
            try:
                textpage = page.get_textpage()
                text = textpage.get_text_range().replace("\r\n", "\n").strip()
                textpage.close()
                width, height = page.get_size()
                scale = min(4.0, IMAGE_LONG_SIDE / max(width, height, 1))
                if len(re.sub(r"\s", "", text)) >= MIN_PAGE_TEXT_CHARS:
                    preview = _encode_pil(page.render(scale=scale).to_pil()) if out.keep_previews else None
                    out.add_text(text, preview)
                else:
                    out.add_image(_encode_pil(page.render(scale=scale).to_pil()), label)
            finally:
                page.close()
    finally:
        pdf.close()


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
    if tag.endswith("Pr"):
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
                walk(child)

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


def _embedded_images(z: zipfile.ZipFile, prefixes: tuple[str, ...], out: DocumentContent, label: str) -> None:
    names = sorted(n for n in z.namelist() if n.startswith(prefixes) and not n.endswith("/"))
    for name in names:
        info = z.getinfo(name)
        if info.file_size < MIN_EMBEDDED_IMAGE_BYTES or info.file_size > _ZIP_MEMBER_MAX:
            continue
        img = normalize_image(z.read(name))
        if img is not None and not out.add_image(img, label):
            return


def _read_zip(data: bytes, out: DocumentContent, label: str) -> None:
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
        # Pictures are OCR'd only when the document has no text (e.g. a scan pasted into Word);
        # otherwise they are figures whose OCR would only add noise.
        if len(re.sub(r"\s", "", text)) >= MIN_PAGE_TEXT_CHARS:
            out.add_text(text)
        else:
            _embedded_images(z, media, out, label)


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
    text = re.sub(r"\\'([0-9a-fA-F]{2})", lambda m: bytes([int(m.group(1), 16)]).decode("cp1254", "replace"), raw)
    text = re.sub(r"\\u(-?\d+)\??", lambda m: chr(int(m.group(1)) % 65536), text)
    text = re.sub(r"\\(par|line)\b ?", "\n", text)
    text = re.sub(r"\\tab\b ?", "\t", text)
    text = re.sub(r"\{\\\*[^{}]*\}", "", text)
    text = re.sub(r"\\[a-zA-Z]+-?\d* ?", "", text)
    return re.sub(r"[{}]", "", text).strip()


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


SUPPORTED_TYPES = "images, PDF, Word, PowerPoint, Excel, OpenDocument, RTF or text files"


def _read_one(doc: UploadedDocument, out: DocumentContent) -> None:
    data, label = doc.data, doc.name
    if data.startswith(b"%PDF"):
        return _read_pdf(data, out, label)
    if sniff_image_type(data):
        img = normalize_image(data)
        if img is None:
            raise DocumentError(f"“{label}” is an image format that could not be read. Save it as JPEG or PNG.", 415)
        out.add_image(img, label)
        return None
    if data.startswith(b"PK\x03\x04"):
        return _read_zip(data, out, label)
    if data.startswith(b"\xd0\xcf\x11\xe0") or data.startswith(b"{\\rtf"):
        suffix = ".rtf" if data.startswith(b"{\\rtf") else Path(label).suffix.lower() or ".doc"
        pdf = _convert_to_pdf(data, suffix)
        if pdf is not None:
            return _read_pdf(pdf, out, label)
        if suffix == ".rtf":
            return out.add_text(_rtf_to_text(data.decode("latin-1")))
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
    out.add_text(text)


def read_documents(docs: list[UploadedDocument], keep_previews: bool = False) -> DocumentContent:
    out = DocumentContent(keep_previews=keep_previews)
    for doc in docs:
        _read_one(doc, out)
    budget = MAX_TEXT_CHARS
    for page in out.pages:
        if len(page.text) > budget:
            page.text = page.text[: max(budget, 0)]
            if "The documents are very long; only the beginning was read." not in out.notes:
                out.notes.append("The documents are very long; only the beginning was read.")
        budget -= len(page.text)
    out.pages = [p for p in out.pages if p.text or p.image is not None]
    if not out.pages:
        raise DocumentError("Nothing readable was found in the file(s).", 422)
    return out
