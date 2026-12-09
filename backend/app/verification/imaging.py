"""OpenCV image measurements for quality checks and rule-based alteration indicators.

These are measurements, not judgements: thresholds live in ``rules.py`` and the
checks decide how to report them. Alteration indicators can have innocent causes
(re-saving, editing software used to crop) and never prove tampering.
"""

import io
import re

import cv2
import numpy as np
from PIL import Image
from PIL.ExifTags import TAGS

EDITING_SOFTWARE = re.compile(r"photoshop|gimp|paint\.net|pixlr|canva|affinity|lightroom|snapseed|picsart|illustrator|inkscape|ilovepdf|smallpdf|pdf ?editor|foxit phantom|sejda", re.I)


def _normalized(gray: np.ndarray, width: int = 1000) -> np.ndarray:
    height, current = gray.shape[:2]
    if current == width:
        return gray
    return cv2.resize(gray, (width, max(1, int(height * width / current))), interpolation=cv2.INTER_AREA)


def sharpness(gray: np.ndarray) -> float:
    """Variance of the Laplacian at a fixed width; low values indicate blur."""
    return float(cv2.Laplacian(_normalized(gray), cv2.CV_64F).var())


def brightness(gray: np.ndarray) -> tuple[float, float]:
    return float(gray.mean()), float(gray.std())


def washed_out_share(gray: np.ndarray) -> float:
    """Share of near-white pixels: high when the whole frame, text included, is blown out."""
    return float((gray >= 250).mean())


def document_region(gray: np.ndarray) -> dict:
    """Largest outline in the image: how much of the frame it fills and whether it touches the edges."""
    small = _normalized(gray, 800)
    edges = cv2.Canny(cv2.GaussianBlur(small, (5, 5), 0), 50, 150)
    edges = cv2.dilate(edges, np.ones((3, 3), np.uint8), iterations=2)
    contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    height, width = small.shape[:2]
    if not contours:
        return {"area_ratio": 0.0, "edges_touched": 0}
    x, y, w, h = cv2.boundingRect(max(contours, key=cv2.contourArea))
    margin = 3
    touched = sum((x <= margin, y <= margin, x + w >= width - margin, y + h >= height - margin))
    return {"area_ratio": round((w * h) / (width * height), 3), "edges_touched": touched}


def error_level(data: bytes) -> float | None:
    """Error level analysis for JPEGs: share of 8x8 blocks whose recompression error is unusually high.

    Regions pasted in from another image often recompress differently from the rest.
    Returns None for non-JPEG input.
    """
    image = Image.open(io.BytesIO(data))
    if image.format != "JPEG":
        return None
    original = np.asarray(image.convert("L"), dtype=np.float32)
    buffer = io.BytesIO()
    image.convert("L").save(buffer, format="JPEG", quality=90)
    recompressed = np.asarray(Image.open(buffer), dtype=np.float32)
    difference = np.abs(original - recompressed)
    rows, cols = difference.shape[0] // 8, difference.shape[1] // 8
    if rows == 0 or cols == 0:
        return None
    blocks = difference[: rows * 8, : cols * 8].reshape(rows, 8, cols, 8).mean(axis=(1, 3))
    threshold = blocks.mean() + 4 * blocks.std()
    return float((blocks > max(threshold, 6.0)).mean())


def image_metadata(data: bytes) -> dict:
    image = Image.open(io.BytesIO(data))
    exif = image.getexif()
    named = {TAGS.get(tag, str(tag)): str(value)[:120] for tag, value in exif.items() if TAGS.get(tag) in {"Software", "DateTime", "Make", "Model"}}
    if image.info.get("Software"):
        named["Software"] = str(image.info["Software"])[:120]
    return named


def pdf_metadata(data: bytes) -> dict:
    import pymupdf
    with pymupdf.open(stream=data, filetype="pdf") as document:
        metadata = {key: (value or "")[:120] for key, value in (document.metadata or {}).items() if key in {"producer", "creator", "creationDate", "modDate"}}
    # Each incremental save appends another end-of-file marker.
    metadata["revisions"] = max(data.count(b"%%EOF"), 1)
    return metadata
