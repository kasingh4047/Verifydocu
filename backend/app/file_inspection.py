"""Upload validation and safe preview rendering.

Files are identified by their content signature and then fully parsed; the
extension and client-declared MIME type must agree with the content but are never
trusted on their own. Limits on pages and pixels are applied before expensive
work. Previews are always re-rendered to PNG server-side, so PDF scripts, embedded
files and image metadata never reach the browser.

PyMuPDF (AGPL) is used only in this module so it can be replaced if licensing
requires (e.g. with pypdfium2).
"""

import io
import re
import unicodedata
import warnings
from dataclasses import dataclass

import pymupdf
from PIL import Image, ImageOps

MAX_PDF_PAGES = 20
MAX_IMAGE_PIXELS = 40_000_000  # ~ 7300 x 5500
MIN_IMAGE_SIDE = 200
PREVIEW_MAX_SIDE = 2000
PREVIEW_DPI = 144

SIGNATURES = (
    (b"%PDF-", "application/pdf"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"\x89PNG\r\n\x1a\n", "image/png"),
)
EXTENSIONS = {"application/pdf": {".pdf"}, "image/jpeg": {".jpg", ".jpeg"}, "image/png": {".png"}}
DECLARED_ALIASES = {"image/jpg": "image/jpeg", "image/pjpeg": "image/jpeg"}

Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS


class InvalidFile(ValueError):
    """The upload is not an acceptable document; the message is safe to show users."""


@dataclass(frozen=True)
class Inspection:
    content_type: str
    page_count: int
    width: int | None
    height: int | None


def detect(data: bytes) -> str:
    for signature, content_type in SIGNATURES:
        if data.startswith(signature):
            return content_type
    raise InvalidFile("Unsupported file type. Upload a PDF, JPG or PNG file.")


def safe_filename(name: str | None) -> str:
    """Display-only name: never used for storage paths."""
    name = unicodedata.normalize("NFKC", (name or "").replace("\\", "/").split("/")[-1])
    name = re.sub(r"[^\w.\- ()]", "_", name).strip(" .")
    return (name or "document")[:120]


def inspect(data: bytes, filename: str | None, declared_type: str | None) -> Inspection:
    if not data:
        raise InvalidFile("The file is empty.")
    content_type = detect(data)
    extension = "." + filename.rsplit(".", 1)[-1].lower() if filename and "." in filename else None
    if extension and extension not in EXTENSIONS[content_type]:
        raise InvalidFile("The file extension does not match the file contents.")
    declared = DECLARED_ALIASES.get((declared_type or "").split(";")[0].strip().lower(), (declared_type or "").split(";")[0].strip().lower())
    if declared and declared not in {"application/octet-stream", content_type}:
        raise InvalidFile("The declared file type does not match the file contents.")
    return _inspect_pdf(data) if content_type == "application/pdf" else _inspect_image(data, content_type)


def _inspect_pdf(data: bytes) -> Inspection:
    try:
        document = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:  # PyMuPDF raises several types for malformed input
        raise InvalidFile("The PDF could not be read. It may be damaged.") from exc
    with document:
        if document.needs_pass or document.is_encrypted:
            raise InvalidFile("Password-protected PDFs are not accepted.")
        if document.page_count < 1:
            raise InvalidFile("The PDF has no pages.")
        if document.page_count > MAX_PDF_PAGES:
            raise InvalidFile(f"The PDF has more than {MAX_PDF_PAGES} pages.")
        rect = document[0].rect
        return Inspection("application/pdf", document.page_count, round(rect.width), round(rect.height))


def _open_image(data: bytes) -> Image.Image:
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        try:
            image = Image.open(io.BytesIO(data))
            image.verify()  # structural check; the object is unusable afterwards
            image = Image.open(io.BytesIO(data))
            image.load()
        except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
            raise InvalidFile("The image dimensions are too large.") from exc
        except Exception as exc:
            raise InvalidFile("The image could not be read. It may be damaged.") from exc
    return image


def _inspect_image(data: bytes, content_type: str) -> Inspection:
    image = _open_image(data)
    expected = {"image/jpeg": "JPEG", "image/png": "PNG"}[content_type]
    if image.format != expected:
        raise InvalidFile("The image format does not match the file contents.")
    width, height = image.size
    if min(width, height) < MIN_IMAGE_SIDE:
        raise InvalidFile(f"The image is too small. Each side must be at least {MIN_IMAGE_SIDE} pixels.")
    return Inspection(content_type, 1, width, height)


def render_preview(data: bytes, content_type: str, page: int = 1) -> bytes:
    """Return a PNG rendering of one page (PDF) or a re-encoded, metadata-free image."""
    if content_type == "application/pdf":
        with pymupdf.open(stream=data, filetype="pdf") as document:
            if not 1 <= page <= document.page_count:
                raise InvalidFile("Page not found.")
            pdf_page = document[page - 1]
            scale = min(PREVIEW_DPI / 72, PREVIEW_MAX_SIDE / max(pdf_page.rect.width, pdf_page.rect.height))
            pixmap = pdf_page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False, annots=False)
            return pixmap.tobytes("png")
    if page != 1:
        raise InvalidFile("Page not found.")
    image = ImageOps.exif_transpose(_open_image(data))
    image.thumbnail((PREVIEW_MAX_SIDE, PREVIEW_MAX_SIDE))
    if image.mode not in ("RGB", "L"):
        image = image.convert("RGB")
    output = io.BytesIO()
    image.save(output, format="PNG", optimize=True)
    return output.getvalue()


def combine_pages(parts: list[tuple[bytes, str]]) -> bytes:
    """One PDF from several already-validated parts (images or PDFs), in order: e.g. a card's
    front and back. Images are placed at 150 dpi so their pixels are kept as they are."""
    combined = pymupdf.open()
    try:
        for data, content_type in parts:
            if content_type == "application/pdf":
                with pymupdf.open(stream=data, filetype="pdf") as source:
                    combined.insert_pdf(source)
                continue
            width, height = Image.open(io.BytesIO(data)).size
            page = combined.new_page(width=width * 72 / 150, height=height * 72 / 150)
            page.insert_image(page.rect, stream=data)
        return combined.tobytes(garbage=3, deflate=True)
    finally:
        combined.close()
