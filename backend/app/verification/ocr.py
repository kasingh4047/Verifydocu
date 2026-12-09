"""Text extraction: PDF text layers, or Tesseract OCR on OpenCV-preprocessed images.

Tesseract is invoked as a subprocess with stdin/stdout (no temporary files, no shell)
and a timeout. If it is missing or fails, ``OcrUnavailable`` is raised and the
calling check reports that manual review is required.
"""

import csv
import io
import os
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np
import pymupdf
from PIL import Image, ImageOps

MAX_PAGES = 3
OCR_DPI = 300
OCR_TIMEOUT_SECONDS = 60
MIN_TEXT_LAYER_CHARS = 30


class OcrUnavailable(RuntimeError):
    pass


@dataclass
class TextResult:
    text: str
    engine: str                     # "pdf-text" or "tesseract <version>"
    mean_confidence: float          # 0-1; 1.0 for embedded PDF text
    word_count: int
    rotation: int | None = None     # degrees detected by orientation analysis
    pages: list[np.ndarray] = field(default_factory=list, repr=False)  # grayscale page images for quality checks
    rows: str = ""                  # the same words regrouped into visual rows (label and value side by side)

    @property
    def field_text(self) -> str:
        """Text for field extraction: visual rows when available, else the reading-order text."""
        return self.rows or self.text


def visual_rows(words: list[tuple[float, float, float, str]]) -> str:
    """Group words (left, top, height, text) into visual rows, left to right.

    OCR and PDF text often read a two-column form column by column ("DATE OF BIRTH" in one
    block, "08-09-1992" in another). Rebuilding rows from word positions puts each label back
    beside its value, which is how field extraction expects to find them.
    """
    rows: list[dict] = []
    for left, top, height, text in sorted(words, key=lambda word: word[1] + word[2] / 2):
        centre = top + height / 2
        row = rows[-1] if rows else None
        if row and abs(centre - row["centre"]) <= 0.6 * max(row["height"], height):
            row["words"].append((left, text))
            row["centre"] = (row["centre"] * (len(row["words"]) - 1) + centre) / len(row["words"])
            row["height"] = max(row["height"], height)
        else:
            rows.append({"centre": centre, "height": height, "words": [(left, text)]})
    return "\n".join(" ".join(text for _, text in sorted(row["words"])) for row in rows)


def find_tesseract(configured: str | None) -> str | None:
    candidates = [configured, shutil.which("tesseract"),
                  r"C:\Program Files\Tesseract-OCR\tesseract.exe",
                  os.path.expandvars(r"%LOCALAPPDATA%\Programs\Tesseract-OCR\tesseract.exe")]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return candidate
    return None


MAX_RENDER_SIDE = 4000      # pixels; bounds memory and OCR time for very large pages
SCANNED_IMAGE_COVERAGE = 0.25  # share of the page covered by images for it to count as a scan


def _area(box) -> float:
    return abs(box[2] - box[0]) * abs(box[3] - box[1])


def _scan_region(page) -> tuple["pymupdf.Rect | None", float | None]:
    """For a page that is mostly a scanned photo: the photo's area and its native resolution (dpi)."""
    infos = [info for info in page.get_image_info() if _area(info["bbox"]) > 0]
    if not infos or sum(_area(info["bbox"]) for info in infos) / (_area(page.rect) or 1) < SCANNED_IMAGE_COVERAGE:
        return None, None
    region = pymupdf.Rect(infos[0]["bbox"])
    for info in infos[1:]:
        region |= pymupdf.Rect(info["bbox"])
    largest = max(infos, key=lambda info: _area(info["bbox"]))
    box = pymupdf.Rect(largest["bbox"])
    native = max(largest["width"] / max(box.width, 1), largest["height"] / max(box.height, 1)) * 72
    return region & page.rect, native


def _render(page, dpi: int, channel: str = "luma") -> np.ndarray:
    # Scanned pages: render only the photo, at about its own resolution. Rendering the whole page
    # can bury the photo in white margins (scanner apps often place it on an oversized page), and
    # a single binarisation threshold for page and photo then turns a grey photo black.
    region, native = _scan_region(page)
    clip, target = (region, min(max(native, 72), 600)) if region is not None else (page.rect, dpi)
    zoom = min(target / 72, MAX_RENDER_SIDE / max(clip.width, clip.height, 1))
    if channel == "max":
        pixmap = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), clip=clip, colorspace=pymupdf.csRGB, alpha=False, annots=False)
        return np.frombuffer(pixmap.samples, dtype=np.uint8).reshape(pixmap.height, pixmap.width, 3).max(axis=2).copy()
    pixmap = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), clip=clip, colorspace=pymupdf.csGRAY, alpha=False, annots=False)
    return np.frombuffer(pixmap.samples, dtype=np.uint8).reshape(pixmap.height, pixmap.width).copy()


def page_images(data: bytes, content_type: str, dpi: int = OCR_DPI, channel: str = "luma") -> list[np.ndarray]:
    """Single-channel images of up to MAX_PAGES pages (for scans: the scanned photo itself).

    ``luma``: ordinary greyscale. ``max``: each pixel's brightest colour channel, which turns a
    coloured card background (blue, pink, green) near-white while black print stays black.
    """
    if content_type == "application/pdf":
        with pymupdf.open(stream=data, filetype="pdf") as document:
            return [_render(page, dpi, channel) for page in list(document)[:MAX_PAGES]]
    image = ImageOps.exif_transpose(Image.open(io.BytesIO(data)))
    if channel == "max":
        return [np.array(image.convert("RGB")).max(axis=2)]
    return [np.array(image.convert("L"))]


def pdf_is_scanned(data: bytes) -> bool:
    """True when the first page is largely an image (a scan or photo), even if it also has a text layer
    (scanner apps often add one, e.g. a "Scanned by ..." footer): such PDFs still need image-quality
    checks and OCR of the photo."""
    with pymupdf.open(stream=data, filetype="pdf") as document:
        return _scan_region(document[0])[0] is not None


def pdf_text_rows(data: bytes) -> str:
    with pymupdf.open(stream=data, filetype="pdf") as document:
        return "\n".join(visual_rows([(x0, y0, y1 - y0, word) for x0, y0, _, y1, word, *_ in page.get_text("words")])
                         for page in list(document)[:MAX_PAGES])


def pdf_text_layer(data: bytes) -> str:
    with pymupdf.open(stream=data, filetype="pdf") as document:
        return "\n".join(page.get_text("text") for page in list(document)[:MAX_PAGES])


def deskew(gray: np.ndarray) -> np.ndarray:
    """Straighten a small tilt (0.5-15 degrees) estimated from the dark (text) pixels."""
    _, ink = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    points = cv2.findNonZero(ink)
    if points is None or len(points) < 500:
        return gray
    angle = cv2.minAreaRect(points)[-1]
    angle = angle - 90 if angle > 45 else angle
    if not 0.5 <= abs(angle) <= 15:
        return gray
    height, width = gray.shape[:2]
    matrix = cv2.getRotationMatrix2D((width / 2, height / 2), angle, 1.0)
    return cv2.warpAffine(gray, matrix, (width, height), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)


def crop_to_content(gray: np.ndarray) -> np.ndarray:
    """Crop away plain white margins (scanner apps place a photographed card on a white page)."""
    ink = gray < 235
    rows, cols = np.where(ink.mean(axis=1) > 0.02)[0], np.where(ink.mean(axis=0) > 0.02)[0]
    if not len(rows) or not len(cols):
        return gray
    top, bottom, left, right = rows[0], rows[-1] + 1, cols[0], cols[-1] + 1
    if (bottom - top) * (right - left) > 0.85 * gray.size:
        return gray
    pad = 10
    return gray[max(0, top - pad):bottom + pad, max(0, left - pad):right + pad]


def preprocess(gray: np.ndarray, mode: str = "global") -> np.ndarray:
    """Upscale small scans, straighten small tilts, lift low contrast, remove noise, binarise.

    ``global``: one Otsu threshold for the page (best for clean scans). ``local``: crop to the
    content and threshold each neighbourhood separately, for a coloured card photographed on a
    white page, where a single threshold turns the whole card dark and loses its text.
    """
    if mode == "local":
        gray = crop_to_content(gray)
    height, width = gray.shape[:2]
    if width < 1600:
        scale = 1600 / width
        gray = cv2.resize(gray, (int(width * scale), int(height * scale)), interpolation=cv2.INTER_CUBIC)
    gray = deskew(gray)
    if gray.std() < 40:  # faded or washed-out scans: local contrast enhancement before thresholding
        gray = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(gray)
    # Non-local means is slow on full-page renders (~5 s at 300 dpi A4); a median filter suffices there.
    gray = cv2.fastNlMeansDenoising(gray, h=10) if gray.size <= 4_000_000 else cv2.medianBlur(gray, 3)
    if mode == "local":
        block = max(31, (min(gray.shape[:2]) // 40) | 1)
        return cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, block, 15)
    _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return binary


def _png(image: np.ndarray) -> bytes:
    ok, encoded = cv2.imencode(".png", image)
    if not ok:
        raise OcrUnavailable("Could not encode the image for OCR")
    return encoded.tobytes()


def _run(command: list[str], payload: bytes) -> str:
    try:
        completed = subprocess.run(command, input=payload, capture_output=True, timeout=OCR_TIMEOUT_SECONDS, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise OcrUnavailable("The OCR engine could not run") from exc
    if completed.returncode != 0:
        raise OcrUnavailable("The OCR engine reported an error")
    return completed.stdout.decode("utf-8", errors="replace")


def detect_rotation(tesseract: str, gray: np.ndarray) -> int | None:
    """Orientation and script detection; None when there is too little text to decide."""
    try:
        output = _run([tesseract, "stdin", "stdout", "--psm", "0"], _png(gray))
    except OcrUnavailable:
        return None
    for line in output.splitlines():
        if line.startswith("Rotate:"):
            return int(line.split(":")[1].strip())
    return None


def rotate(gray: np.ndarray, degrees: int) -> np.ndarray:
    # Tesseract reports the clockwise rotation needed to make the text upright.
    codes = {90: cv2.ROTATE_90_CLOCKWISE, 180: cv2.ROTATE_180, 270: cv2.ROTATE_90_COUNTERCLOCKWISE}
    return cv2.rotate(gray, codes[degrees]) if degrees in codes else gray


def tesseract_version(tesseract: str) -> str:
    try:
        output = subprocess.run([tesseract, "--version"], capture_output=True, timeout=10, check=False)
        return output.stdout.decode(errors="replace").split()[1]
    except (OSError, subprocess.TimeoutExpired, IndexError):
        return "unknown"


def ocr_image(tesseract: str, gray: np.ndarray) -> tuple[str, list[float]]:
    text, confidences, _ = ocr_image_rows(tesseract, gray)
    return text, confidences


def ocr_image_rows(tesseract: str, gray: np.ndarray, mode: str = "global") -> tuple[str, list[float], str]:
    """OCR one page: reading-order text, word confidences, and the words regrouped into visual rows."""
    output = _run([tesseract, "stdin", "stdout", "-l", "eng", "--oem", "1", "--psm", "3", "tsv"], _png(preprocess(gray, mode)))
    lines: dict[tuple, list[str]] = {}
    confidences = []
    positioned = []
    for row in csv.DictReader(io.StringIO(output), delimiter="\t", quoting=csv.QUOTE_NONE):
        word = (row.get("text") or "").strip()
        try:
            confidence = float(row.get("conf", -1))
        except ValueError:
            continue
        if row.get("level") == "5" and word and confidence >= 0:
            lines.setdefault((row["page_num"], row["block_num"], row["par_num"], row["line_num"]), []).append(word)
            confidences.append(confidence / 100)
            try:
                positioned.append((float(row["left"]), float(row["top"]), float(row["height"]), word))
            except (KeyError, TypeError, ValueError):
                pass
    return "\n".join(" ".join(words) for words in lines.values()), confidences, visual_rows(positioned)


def _mean(scores: list[float]) -> float:
    return sum(scores) / len(scores) if scores else 0.0


def _strength(scores: list[float]) -> float:
    """How much was read confidently. Comparing orientations by this, not by average confidence,
    stops a sideways read that catches a few confident words from beating the upright read."""
    return sum(score for score in scores if score >= 0.6)


POOR_READ_WORDS = 15  # a page with fewer words than this is read again with local thresholding


def _poor(scores: list[float]) -> bool:
    return len(scores) < POOR_READ_WORDS or _mean(scores) < 0.6


def _read_pages(tesseract: str, pages: list[np.ndarray], rotation: int,
                colour_pages=None) -> tuple[list[str], list[float], list[str]]:
    """OCR every page. A poor read is retried (only then): cropped with local thresholds, and,
    for colour originals, on the brightest-channel image (black print on a coloured card).
    The reading with the most confidently-read text wins."""
    texts, confidences, rows = [], [], []
    colour = None
    for index, gray in enumerate(pages):
        page = rotate(gray, rotation)
        best = ocr_image_rows(tesseract, page)
        if _poor(best[1]):
            candidates = [ocr_image_rows(tesseract, page, "local")]
            if colour_pages is not None:
                colour = colour if colour is not None else colour_pages()
                if index < len(colour):
                    bright = rotate(colour[index], rotation)
                    candidates += [ocr_image_rows(tesseract, bright), ocr_image_rows(tesseract, bright, "local")]
            for candidate in candidates:
                if _strength(candidate[1]) > _strength(best[1]):
                    best = candidate
        texts.append(best[0])
        confidences.extend(best[1])
        rows.append(best[2])
    return texts, confidences, rows


def extract_text(data: bytes, content_type: str, tesseract_cmd: str | None, force_ocr: bool = False) -> TextResult:
    """Text of a document: the PDF text layer when there is one, otherwise OCR of the rendered pages.

    ``force_ocr`` reads the rendered pages even when a PDF has a text layer (for example when
    the layer is only a watermark or a few labels).
    """
    if content_type == "application/pdf" and not force_ocr:
        layer = pdf_text_layer(data)
        if len(layer.strip()) >= MIN_TEXT_LAYER_CHARS:
            return TextResult(layer, "pdf-text", 1.0, len(layer.split()), pages=page_images(data, content_type, dpi=150),
                              rows=pdf_text_rows(data))
    tesseract = find_tesseract(tesseract_cmd)
    pages = page_images(data, content_type)
    if tesseract is None:
        raise OcrUnavailable("Tesseract OCR is not installed")
    rotation = detect_rotation(tesseract, pages[0])
    if rotation:
        # Orientation detection can misfire on upright documents (e.g. the '<<<' runs of a
        # passport MRZ). Read the first page both ways and keep whichever reads better.
        rotated_text, rotated_scores = ocr_image(tesseract, rotate(pages[0], rotation))
        upright_text, upright_scores = ocr_image(tesseract, pages[0])
        if _strength(upright_scores) > _strength(rotated_scores):
            rotation = 0
    colour_pages = lambda: page_images(data, content_type, channel="max")  # noqa: E731 - rendered only if needed
    texts, confidences, rows = _read_pages(tesseract, pages, rotation or 0, colour_pages)
    # Orientation detection can also fail outright on a sideways page (no answer, or a poor
    # read). Only after a poor read, try the other orientations on the first page and, if one
    # reads clearly more, read every page that way.
    if _mean(confidences) < 0.6:
        _, first_scores = ocr_image(tesseract, rotate(pages[0], rotation or 0))
        best_score, best_rotation = _strength(first_scores), rotation or 0
        for candidate in (0, 90, 180, 270):
            if candidate != (rotation or 0):
                _, scores = ocr_image(tesseract, rotate(pages[0], candidate))
                if _strength(scores) > best_score * 1.25 + 1:
                    best_score, best_rotation = _strength(scores), candidate
        if best_rotation != (rotation or 0):
            rotation = best_rotation
            texts, confidences, rows = _read_pages(tesseract, pages, rotation, colour_pages)
    mean = _mean(confidences)
    return TextResult("\n".join(texts), f"tesseract {tesseract_version(tesseract)}", round(mean, 3), len(confidences), rotation, pages,
                      rows="\n".join(rows))
