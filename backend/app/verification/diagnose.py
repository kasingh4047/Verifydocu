"""Diagnose why a document reads well or badly, without showing its personal data.

    python -m app.verification.diagnose path/to/card.jpg --type PAN_CARD

Runs the same steps as an upload (quality checks, OCR, document type, field extraction) on a
local file and prints technical measurements only: sizes, sharpness, brightness, OCR word
counts and confidence per orientation and reading mode, which standard card labels were seen,
the upload-check result, and which fields were found with their values masked. Use it when
testing real cards (your own, or with the owner's consent): nothing is stored or sent anywhere,
and no name, number, date or address is printed.
"""

import argparse
import logging
import mimetypes
import re
import sys
from pathlib import Path

import numpy as np

from app.config import get_settings
from app.file_inspection import InvalidFile, inspect
from app.verification import imaging, ocr
from app.verification.classify import ID_TYPES, SCORED_TYPES, classify
from app.verification.fields import extract
from app.verification.quality import assess
from app.verification.rules import DEFAULT_RULES

# Printed wording that is the same on every card of a type (safe to show).
STANDARD_LABELS = ("INCOME TAX", "DEPARTMENT", "GOVT", "GOVERNMENT OF INDIA", "PERMANENT ACCOUNT NUMBER", "NAME", "FATHER",
                   "DATE OF BIRTH", "DOB", "MALE", "FEMALE", "SIGNATURE", "AADHAAR", "VID", "ADDRESS", "UNIQUE IDENTIFICATION",
                   "REPUBLIC OF INDIA", "PASSPORT", "SURNAME", "GIVEN NAME", "NATIONALITY", "PLACE OF BIRTH", "DATE OF ISSUE",
                   "DATE OF EXPIRY", "DRIVING LICENCE", "VALIDITY", "ELECTION COMMISSION", "ELECTOR")


def mask(value: str) -> str:
    """Keep the shape (length, separators, first and last character), hide the content."""
    text = str(value)
    if len(text) <= 2:
        return "*" * len(text)
    return text[0] + re.sub(r"[A-Za-z0-9]", "*", text[1:-1]) + text[-1]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("file", type=Path)
    parser.add_argument("--type", default="PAN_CARD", choices=sorted(set(ID_TYPES) | set(SCORED_TYPES)))
    args = parser.parse_args()
    logging.disable(logging.CRITICAL)
    data = args.file.read_bytes()
    declared = mimetypes.guess_type(args.file.name)[0]
    try:
        details = inspect(data, args.file.name, declared)
    except InvalidFile as exc:
        print(f"Rejected as a file: {exc}")
        return 1
    print(f"File: {details.content_type}, {len(data) / 1024:.0f} KB, {details.page_count} page(s), {details.width}x{details.height}")
    if details.content_type == "application/pdf":
        print(f"PDF: scanned={ocr.pdf_is_scanned(data)}, text layer={len(ocr.pdf_text_layer(data).strip())} characters")
    tesseract = ocr.find_tesseract(get_settings().tesseract_cmd)
    if tesseract is None:
        print("Tesseract OCR is not installed: only image quality can be measured.")
    for number, gray in enumerate(ocr.page_images(data, details.content_type), start=1):
        mean, contrast = imaging.brightness(gray)
        print(f"\nPage {number}: rendered {gray.shape[1]}x{gray.shape[0]}, sharpness {imaging.sharpness(gray):.0f} "
              f"(blurry below {DEFAULT_RULES.sharpness_fail:.0f}), brightness {mean:.0f}, contrast {contrast:.0f}, "
              f"near-white {imaging.washed_out_share(gray):.0%}")
        if tesseract is None:
            continue
        print(f"  orientation detected: {ocr.detect_rotation(tesseract, gray)}")
        for mode in ("global", "local"):
            for degrees in (0, 90, 180, 270):
                text, scores, _ = ocr.ocr_image_rows(tesseract, ocr.rotate(gray, degrees), mode)
                labels = [label for label in STANDARD_LABELS if label in text.upper()]
                print(f"  {mode:6} rotated {degrees:3}: {len(scores):3} words, confidence {np.mean(scores) if scores else 0:.2f}, labels {labels}")
    print()
    report = assess(data, details.content_type, details.width, details.height, DEFAULT_RULES, get_settings().tesseract_cmd,
                    expected_category=args.type)
    print(f"Upload check: {report.status}  {[item['code'] for item in report.issues]}")
    for item in report.issues:
        if item["severity"] in ("FAILED", "WARNING"):
            print(f"  - {item['message']}")
    if tesseract is not None:
        text = ocr.extract_text(data, details.content_type, get_settings().tesseract_cmd, force_ocr=True)
        result = classify(text.text)
        print(f"Document type scores: { {key: value for key, value in result.scores.items() if value} }, detected: {result.detected}")
        fields = extract(args.type, text.field_text, text.mean_confidence, alternative_text=text.text).fields
        print("Fields found (masked):")
        for key, item in fields.items():
            print(f"  {key:22} {mask(item.value):24} via {item.method}, confidence {item.confidence:.2f}")
        if not fields:
            print("  none")
    return 0


if __name__ == "__main__":
    sys.exit(main())
