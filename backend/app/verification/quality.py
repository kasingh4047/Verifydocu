"""Upload-time quality and document-type gate.

Runs while the customer is still uploading, so a blurry, blank, tiny or unreadable
document, or the wrong kind of document (e.g. an Aadhaar card uploaded as the PAN card),
is caught immediately and the customer can replace it, instead of the problem surfacing
later in the bank's review.

Document type is judged from the OCR/PDF text by ``classify`` (printed phrases and
identifier formats). It answers "does this look like the requested document?", not
"is this document genuine?".

It uses the same measurements (``imaging``) and the same per-bank thresholds
(``Rules``) as the verification engine's quality checks, so the gate and the later
checks agree. Readability is measured with OCR when Tesseract is available; without it,
readability is not assessed here (the verification engine still reports it to the
reviewer), and the result says so.

This is a usability gate, not identity verification: passing it says nothing about
whether a document is genuine or officially issued.
"""

from dataclasses import dataclass, field

import numpy as np

from app.verification import imaging
from app.verification.classify import LABELS as TYPE_LABELS
from app.verification.classify import ID_TYPES, classify, decide, log_decision, with_article
from app.verification.ocr import MIN_TEXT_LAYER_CHARS, OcrUnavailable, extract_text, page_images, pdf_is_scanned, pdf_text_layer
from app.verification.rules import Rules

PASSED, WARNING, FAILED, INFO = "PASSED", "WARNING", "FAILED", "INFO"
QUALITY_STATUSES = (PASSED, WARNING, FAILED)
# Issues that mean "wrong or unidentified document" rather than an image-quality problem.
TYPE_CODES = frozenset({"WRONG_DOCUMENT_TYPE", "TYPE_UNCERTAIN"})

# Customer-facing explanations. Plain language, with what to do next; no scores.
MESSAGES = {
    "BLANK": "The document appears blank, or its text is too faint to see. Upload a photo or scan that clearly shows the whole document.",
    "TOO_DARK": "The photo is too dark to read. Retake it in good, even light (avoid shadows) and upload it again.",
    "TOO_SMALL": "The image resolution is too low ({width} × {height} pixels). Take the photo closer, or scan the document "
                 "at a higher resolution (at least {minimum} pixels on the shorter side), and upload it again.",
    "BLURRY": "The document is too blurry to read. Place it on a flat surface in good light, hold the camera steady, "
              "make sure it is in focus, and upload a new photo.",
    "UNREADABLE": "We could not read the document. Please check the image quality and upload it again: make sure the whole "
                  "document is visible, in focus, evenly lit and free of glare.",
    "UNRENDERABLE": "This file could not be opened as an image. Upload a clear photo (JPG or PNG) or a PDF scan.",
    "SLIGHTLY_BLURRY": "The document looks slightly blurred. If any text is hard to read, consider uploading a sharper photo.",
    "LOW_RESOLUTION": "The image resolution is on the low side. A sharper, higher-resolution photo may be needed.",
    "LIGHTING": "The photo is {problem}. Text may be hard to read; consider retaking it in even light.",
    "LOW_OCR_CONFIDENCE": "Some text on this document was hard to read. If you have a clearer copy, consider uploading it.",
    "WRONG_DOCUMENT_TYPE": "This is not {expected_with_article}. Please upload your {expected}.",
    "WRONG_DOCUMENT_TYPE_DETECTED": "This appears to be {detected_with_article}, not {expected_with_article}. Please upload your {expected}.",
    "TYPE_UNCERTAIN": "We could not confidently identify this document. Please upload a clearer, complete copy of your {expected}.",
    "TYPE_CONFIRMED": "{Expected} detected successfully.",
}


@dataclass
class QualityReport:
    status: str
    issues: list[dict] = field(default_factory=list)  # [{"code", "severity", "message"}]
    readability_assessed: bool = False
    field_text: str = ""  # the text read (visual rows), for follow-up hints; never stored

    @property
    def failed(self) -> bool:
        return self.status == FAILED

    def stored_issues(self) -> list[dict]:
        return [*self.issues, *([] if self.readability_assessed else [{"code": "READABILITY_NOT_ASSESSED", "severity": "INFO",
                                                                         "message": "Readability will be checked by the bank."}])]


def _issue(code: str, severity: str, **values) -> dict:
    return {"code": code, "severity": severity, "message": MESSAGES[code].format(**values)}


def _type_issue(expected: str | None, text: str, *, clear: bool, rules: Rules, ocr_status: str) -> dict | None:
    """Type check against the document the customer selected.

    MATCH -> INFO "detected successfully"; WRONG_TYPE -> FAILED, naming the detected type when
    known; UNCERTAIN -> FAILED "could not confidently identify" (never labelled a wrong document);
    address proof -> not checked (bank policy).
    """
    if not expected:
        return None
    decision = decide(expected, classify(text, rules), text_is_clear=clear, rules=rules)
    log_decision(decision, ocr_status=ocr_status)
    if decision.outcome == "NOT_CHECKED":
        return None
    label = TYPE_LABELS[expected]
    if decision.outcome == "MATCH":
        issue = _issue("TYPE_CONFIRMED", INFO, Expected=label[0].upper() + label[1:])
    elif decision.outcome == "WRONG_TYPE" and decision.detected:
        issue = {**_issue("WRONG_DOCUMENT_TYPE_DETECTED", FAILED, expected=label, expected_with_article=with_article(expected),
                          detected_with_article=with_article(decision.detected)), "code": "WRONG_DOCUMENT_TYPE"}
    elif decision.outcome == "WRONG_TYPE":
        issue = _issue("WRONG_DOCUMENT_TYPE", FAILED, expected=label, expected_with_article=with_article(expected))
    else:
        issue = _issue("TYPE_UNCERTAIN", FAILED, expected=label)
    issue.update(expected_type=expected, detected_type=decision.detected, confidence=decision.confidence)
    return issue


def _finish(issues: list[dict], readability_assessed: bool) -> QualityReport:
    status = (FAILED if any(item["severity"] == FAILED for item in issues)
              else WARNING if any(item["severity"] == WARNING for item in issues) else PASSED)
    # Most serious first, so the customer sees the main problem first.
    issues.sort(key=lambda item: item["severity"] != FAILED)
    return QualityReport(status, issues, readability_assessed)


def assess(data: bytes, content_type: str, width: int | None, height: int | None, rules: Rules, tesseract_cmd: str | None,
           expected_category: str | None = None) -> QualityReport:
    """Assess whether an upload is clear, readable and (for identity documents) the requested type.

    ``expected_category`` is the document the customer said they were uploading; when it is an
    identity document type the text is classified and a different document fails the gate.
    Never raises for bad content.
    """
    layer = ""
    if content_type == "application/pdf":
        try:
            layer = pdf_text_layer(data)
            scanned = pdf_is_scanned(data)
        except Exception:  # noqa: BLE001 - corrupt PDFs are reported as unrenderable below
            scanned = True
        # A born-digital PDF has no photo to be blurry: classify its text. If the text layer
        # alone does not identify the document, also read the rendered pages.
        if len(layer.strip()) >= MIN_TEXT_LAYER_CHARS and not scanned:
            issue = _type_issue(expected_category, layer, clear=True, rules=rules, ocr_status="pdf-text")
            if issue and issue["code"] in TYPE_CODES and not issue.get("detected_type"):  # unidentified from the layer alone
                try:
                    ocr = extract_text(data, content_type, tesseract_cmd, force_ocr=True)
                    issue = _type_issue(expected_category, f"{layer}\n{ocr.text}", clear=True, rules=rules, ocr_status="pdf-text+ocr")
                except Exception:  # noqa: BLE001 - keep the text-layer result
                    pass
            report = _finish([issue] if issue else [], readability_assessed=True)
            try:
                from app.verification.ocr import pdf_text_rows
                report.field_text = pdf_text_rows(data)
            except Exception:  # noqa: BLE001
                report.field_text = layer
            return report
    # Images and scanned PDFs: render, check image quality, then read the text.
    try:
        pages = page_images(data, content_type, dpi=150)
    except Exception:  # noqa: BLE001 - unreadable content is a quality failure, not a server error
        pages = []
    if not pages:
        return _finish([_issue("UNRENDERABLE", FAILED)], readability_assessed=False)
    first: np.ndarray = pages[0]

    issues: list[dict] = []
    mean, contrast = imaging.brightness(first)
    if contrast < rules.blank_contrast_fail:
        return _finish([_issue("TOO_DARK" if mean < rules.brightness_low else "BLANK", FAILED)], readability_assessed=False)
    if content_type != "application/pdf" and width and height:
        side = min(width, height)
        if side < rules.min_side_fail:
            issues.append(_issue("TOO_SMALL", FAILED, width=width, height=height, minimum=rules.min_side_warn))
        elif side < rules.min_side_warn:
            issues.append(_issue("LOW_RESOLUTION", WARNING))
    score = imaging.sharpness(first)
    if score < rules.sharpness_fail:
        issues.append(_issue("BLURRY", FAILED))
    elif score < rules.sharpness_warn:
        issues.append(_issue("SLIGHTLY_BLURRY", WARNING))
    # Only darkness is reported here: a clean scan on white paper is bright and low in contrast
    # by design, and glare that actually hides text is caught by the readability check below.
    if mean < rules.brightness_low:
        issues.append(_issue("LIGHTING", WARNING, problem="too dark"))

    # Readability decides. Image measurements (blur, size) are only proxies for "can it be read?",
    # so the text is always read; when it reads well enough to identify the document, those
    # measurements become advice instead of blocking. Real customers often cannot take a better photo.
    try:
        text = extract_text(data, content_type, tesseract_cmd, force_ocr=True)
    except (OcrUnavailable, Exception):  # noqa: BLE001 - without OCR, readability cannot be confirmed
        return _finish(issues, readability_assessed=False)
    combined = f"{layer}\n{text.text}" if layer else text.text
    enough_text = len(text.text.strip()) >= rules.min_text_chars
    confident = text.mean_confidence >= rules.ocr_confidence_warn
    clear = text.mean_confidence >= rules.type_clear_text_confidence and text.word_count >= rules.type_clear_text_words
    # Low OCR confidence is acceptable when the requested document is still clearly identified.
    # Identify from what OCR read in the image itself: a PDF text layer may be only a scanner label or watermark.
    identified = enough_text and expected_category is not None and _type_matches(expected_category, text.text, rules)
    readable = enough_text and (confident or identified)
    if not readable:
        # A specific image problem explains it better than "unreadable"; never a wrong-document verdict here.
        if not any(item["severity"] == FAILED for item in issues):
            issues.append(_issue("UNREADABLE", FAILED))
        return _finish(issues, readability_assessed=True)
    image_failures = [item for item in issues if item["severity"] == FAILED]
    if image_failures and not identified:
        # An image problem is overridden only when the text read positively identifies the document;
        # otherwise the image problem stays the reason (fragments of text are not enough).
        return _finish(issues, readability_assessed=True)
    issues = [_readable_anyway(item) if item["severity"] == FAILED else item for item in issues]
    if text.mean_confidence < rules.ocr_confidence_pass:
        issues.append(_issue("LOW_OCR_CONFIDENCE", WARNING))
    else:
        # The text was read clearly, so resolution and slight-blur advice would only be noise.
        issues = [item for item in issues if item["code"] not in ("LOW_RESOLUTION", "SLIGHTLY_BLURRY")]
    issue = _type_issue(expected_category, combined, clear=clear, rules=rules, ocr_status="ocr" if not layer else "pdf-text+ocr")
    if issue:
        issues.append(issue)
    report = _finish(issues, readability_assessed=True)
    report.field_text = text.field_text
    return report


def _type_matches(expected: str, text: str, rules: Rules) -> bool:
    """Positive evidence in the text that it is the requested document (enough to call it readable)."""
    if expected not in TYPE_LABELS:
        return False
    result = classify(text, rules)
    if decide(expected, result, text_is_clear=False, rules=rules).outcome == "MATCH":
        return True
    # Address proof is not type-enforced, but "readable" still needs real address-proof wording.
    return expected not in ID_TYPES and result.scores.get(expected, 0) >= rules.type_match_score


def _readable_anyway(item: dict) -> dict:
    """An image problem that did not stop the text being read: advice, not a block."""
    if item["code"] == "BLURRY":
        return _issue("SLIGHTLY_BLURRY", WARNING)
    if item["code"] == "TOO_SMALL":
        return _issue("LOW_RESOLUTION", WARNING)
    return {**item, "severity": WARNING}
