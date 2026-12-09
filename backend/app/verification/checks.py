"""Independent verification checks.

Each check is a function ``(context) -> list[CheckResult]`` registered in
``DOCUMENT_CHECKS`` or ``REQUEST_CHECKS``. Checks never touch the database or the KYC
workflow; the engine supplies everything they need in the context. Adding a
capability means adding a function to a registry.

Result statuses: PASSED, FAILED, WARNING, MANUAL_REVIEW, NOT_APPLICABLE. None of
them approves or rejects a customer; they inform a human reviewer.
"""

import difflib
import re
from dataclasses import dataclass, field
from datetime import date, timedelta

import numpy as np

from app.verification import imaging
from app.verification.fields import EXPECTED_FIELDS, Extraction, type_evidence
from app.verification.ocr import TextResult
from app.verification.rules import Rules

LABELS = {"PAN_CARD": "PAN Card", "AADHAAR_CARD": "Aadhaar Card", "PASSPORT": "Passport", "DRIVING_LICENCE": "Driving Licence",
          "VOTER_ID": "Voter ID", "ADDRESS_PROOF": "Address proof"}
FIELD_LABELS = {"id_number": "ID number", "name": "Name", "date_of_birth": "Date of birth", "expiry_date": "Expiry date",
                "address": "Address", "year_of_birth": "Year of birth", "issue_date": "Issue date"}
# Documents that normally carry the holder's address (on the back for Aadhaar and Voter ID,
# on the last page for a passport).
ADDRESS_DOCUMENTS = frozenset({"AADHAAR_CARD", "PASSPORT", "DRIVING_LICENCE", "VOTER_ID", "ADDRESS_PROOF"})
ADDRESS_NOISE = {"NO", "HOUSE", "H", "FLAT", "DOOR", "PLOT", "ROAD", "RD", "STREET", "ST", "LANE", "NAGAR", "COLONY", "NEAR", "OPP",
                 "DIST", "DISTRICT", "STATE", "INDIA", "PIN", "PINCODE", "PO", "PS", "TALUK", "MANDAL", "VILLAGE", "CITY", "TOWN",
                 "THE", "AND", "OF"}


@dataclass
class CheckResult:
    check_id: str
    name: str
    group: str
    status: str
    confidence: float | None = None
    extracted_value: str | None = None
    expected_value: str | None = None
    mismatch: bool = False
    failure_reason: str | None = None
    details: dict | None = None


@dataclass
class DocumentContext:
    category: str
    content_type: str
    data: bytes
    width: int | None
    height: int | None
    pages: list[np.ndarray]
    text: TextResult | None
    ocr_error: str | None
    extraction: Extraction | None
    rules: Rules
    declared: dict = field(default_factory=dict)       # customer-entered in the portal: full_name, date_of_birth
    bank_record: dict = field(default_factory=dict)    # bank's customer record: full_name, date_of_birth
    file_matches: list[dict] = field(default_factory=list)      # same file elsewhere in this bank
    identity_matches: list[dict] = field(default_factory=list)  # same ID number elsewhere in this bank
    today: date = field(default_factory=date.today)

    @property
    def digital(self) -> bool:
        return self.text is not None and self.text.engine == "pdf-text"

    def value(self, name: str) -> str | None:
        item = self.extraction.fields.get(name) if self.extraction else None
        return item.value if item else None

    def field_confidence(self, name: str) -> float | None:
        item = self.extraction.fields.get(name) if self.extraction else None
        return item.confidence if item else None


@dataclass
class RequestContext:
    customer_reference: str
    similar_customers: list[dict]
    open_requests: list[dict]


def result(check_id, name, group, status, **values) -> CheckResult:
    return CheckResult(check_id, name, group, status, **values)


def _clip(value: float) -> float:
    return round(max(0.0, min(1.0, value)), 2)


# --- image quality ------------------------------------------------------------------

def _not_digital(check_id, name, context) -> list[CheckResult] | None:
    if context.digital:
        return [result(check_id, name, "QUALITY", "NOT_APPLICABLE", failure_reason="Digital PDF with embedded text; image quality does not apply.")]
    if not context.pages:
        return [result(check_id, name, "QUALITY", "MANUAL_REVIEW", failure_reason="The document could not be rendered for analysis.")]
    return None


def _text_was_read(context: DocumentContext) -> bool:
    """Enough text was read, with at least moderate confidence, for an image problem not to matter."""
    text = context.text
    return (text is not None and len(text.text.strip()) >= context.rules.min_text_chars
            and text.mean_confidence >= context.rules.ocr_confidence_warn)


def check_resolution(context: DocumentContext) -> list[CheckResult]:
    name = "Image resolution"
    if context.content_type == "application/pdf":
        return _not_digital("quality.resolution", name, context) or [result("quality.resolution", name, "QUALITY", "NOT_APPLICABLE",
            failure_reason="Scanned PDF: resolution is assessed through sharpness and OCR confidence.")]
    side = min(context.width or 0, context.height or 0)
    rules = context.rules
    status = "FAILED" if side < rules.min_side_fail else "WARNING" if side < rules.min_side_warn else "PASSED"
    reason = None if status == "PASSED" else f"Shortest side is {side}px; at least {rules.min_side_warn}px is recommended."
    if status == "WARNING" and context.text is not None and context.text.mean_confidence >= rules.ocr_confidence_pass:
        status, reason = "PASSED", f"Shortest side is {side}px, below the recommended {rules.min_side_warn}px, but the text was read clearly."
    elif status == "FAILED" and _text_was_read(context):
        status, reason = "WARNING", f"Shortest side is only {side}px, but the text was read. Check the extracted values against the image."
    return [result("quality.resolution", name, "QUALITY", status, extracted_value=f"{context.width} × {context.height}px",
                   confidence=1.0, failure_reason=reason)]


def check_sharpness(context: DocumentContext) -> list[CheckResult]:
    name = "Blur detection"
    if skipped := _not_digital("quality.sharpness", name, context):
        return skipped
    score = imaging.sharpness(context.pages[0])
    rules = context.rules
    status = "FAILED" if score < rules.sharpness_fail else "WARNING" if score < rules.sharpness_warn else "PASSED"
    reason = {"FAILED": "The image is too blurry to read reliably.", "WARNING": "The image may be slightly blurred."}.get(status)
    if status == "FAILED" and _text_was_read(context):
        # Readability decides: a soft photo whose text was read is a note for the reviewer, not a failure.
        status, reason = "WARNING", "The image is blurry, but its text was read. Check the extracted values against the image."
    return [result("quality.sharpness", name, "QUALITY", status, extracted_value=f"Sharpness {score:.0f}",
                   confidence=_clip(0.6 + abs(score - rules.sharpness_warn) / 400), failure_reason=reason, details={"laplacian_variance": round(score, 1)})]


def check_brightness(context: DocumentContext) -> list[CheckResult]:
    name = "Brightness and contrast"
    if skipped := _not_digital("quality.brightness", name, context):
        return skipped
    mean, std = imaging.brightness(context.pages[0])
    rules = context.rules
    problems = []
    if mean < rules.brightness_low:
        problems.append("too dark")
    # A bright average alone is normal for a card on white paper; overexposure means the
    # frame is almost entirely blown out, text included.
    if mean > rules.brightness_high and imaging.washed_out_share(context.pages[0]) >= rules.washed_out_share:
        problems.append("overexposed or washed out")
    if std < rules.contrast_low:
        problems.append("low contrast")
    return [result("quality.brightness", name, "QUALITY", "WARNING" if problems else "PASSED", confidence=0.8,
                   extracted_value=f"Mean {mean:.0f}, contrast {std:.0f}", failure_reason=("The image is " + " and ".join(problems) + ".") if problems else None,
                   details={"mean": round(mean, 1), "std": round(std, 1)})]


def check_orientation(context: DocumentContext) -> list[CheckResult]:
    name = "Document orientation"
    if skipped := _not_digital("quality.orientation", name, context):
        return skipped
    rotation = context.text.rotation if context.text else None
    if rotation is None:
        return [result("quality.orientation", name, "QUALITY", "NOT_APPLICABLE", failure_reason="Orientation could not be determined (too little text).")]
    if rotation:
        return [result("quality.orientation", name, "QUALITY", "WARNING", extracted_value=f"Rotated {rotation}°", confidence=0.7,
                       failure_reason=f"The document appears rotated by {rotation}°; it was corrected for text extraction.")]
    return [result("quality.orientation", name, "QUALITY", "PASSED", extracted_value="Upright", confidence=0.8)]


def check_boundaries(context: DocumentContext) -> list[CheckResult]:
    name = "Cropping and boundaries"
    if skipped := _not_digital("quality.boundaries", name, context):
        return skipped
    region = imaging.document_region(context.pages[0])
    if region["area_ratio"] < context.rules.small_region_ratio:
        return [result("quality.boundaries", name, "QUALITY", "WARNING", confidence=0.5, details=region,
                       failure_reason="The document occupies a small part of the image; it may be hard to read.")]
    if region["edges_touched"] >= 3 and region["area_ratio"] > 0.97:
        return [result("quality.boundaries", name, "QUALITY", "WARNING", confidence=0.4, details=region,
                       failure_reason="The document fills the frame edge to edge; corners or borders may be cut off.")]
    return [result("quality.boundaries", name, "QUALITY", "PASSED", confidence=0.5, details=region)]


# --- extraction ----------------------------------------------------------------------

def check_ocr(context: DocumentContext) -> list[CheckResult]:
    name = "Text extraction"
    if context.text is None:
        return [result("extraction.ocr", name, "EXTRACTION", "MANUAL_REVIEW", failure_reason=f"Automatic text extraction was not possible: {context.ocr_error}")]
    text = context.text
    rules = context.rules
    summary = f"{text.word_count} words via {text.engine}" + ("" if text.engine == "pdf-text" else f", mean confidence {text.mean_confidence:.0%}")
    if len(text.text.strip()) < rules.min_text_chars:
        return [result("extraction.ocr", name, "EXTRACTION", "MANUAL_REVIEW", extracted_value=summary, confidence=text.mean_confidence,
                       failure_reason="Little or no readable text was found.")]
    status = "PASSED" if text.mean_confidence >= rules.ocr_confidence_pass else "WARNING" if text.mean_confidence >= rules.ocr_confidence_warn else "MANUAL_REVIEW"
    reason = None if status == "PASSED" else "OCR confidence is low; extracted values may be inaccurate."
    return [result("extraction.ocr", name, "EXTRACTION", status, extracted_value=summary, confidence=_clip(text.mean_confidence), failure_reason=reason)]


def check_document_type(context: DocumentContext) -> list[CheckResult]:
    name = "Document type"
    label = LABELS[context.category]
    if context.extraction is None:
        return [result("extraction.document_type", name, "EXTRACTION", "NOT_APPLICABLE", failure_reason="No text available.")]
    from app.verification.classify import LABELS as TYPE_LABELS
    from app.verification.classify import classify, with_article
    classified = classify(context.text.text, context.rules) if context.category in TYPE_LABELS else None
    detected = classified.detected if classified else None
    if detected == context.category:
        # The same classifier the upload gate used confirmed the type: say so, with its signals.
        return [result("extraction.document_type", name, "EXTRACTION", "PASSED", extracted_value=label, expected_value=label,
                       confidence=classified.confidence(detected), details={"evidence": classified.signals.get(detected, [])})]
    if detected and detected != context.category:
        # Same classifier as the upload gate; a heuristic over text, never proof of authenticity.
        return [result("extraction.document_type", name, "EXTRACTION", "MANUAL_REVIEW", expected_value=label, mismatch=True,
                       extracted_value=LABELS[detected],
                       failure_reason=f"The content could not be confirmed as {with_article(context.category)}: it looks like {with_article(detected)}.")]
    evidence = type_evidence(context.category, context.text.text, context.extraction)
    if evidence:
        return [result("extraction.document_type", name, "EXTRACTION", "PASSED", extracted_value=label, expected_value=label,
                       confidence=_clip(0.5 + 0.2 * len(evidence)), details={"evidence": evidence})]
    return [result("extraction.document_type", name, "EXTRACTION", "MANUAL_REVIEW", expected_value=label, mismatch=True,
                   failure_reason=f"The content could not be confirmed as a {label}. It may be a different or unsupported document.")]


# --- field validation ------------------------------------------------------------------

def check_field_presence(context: DocumentContext) -> list[CheckResult]:
    name = "Expected fields"
    if context.extraction is None:
        return [result("validation.fields", name, "VALIDATION", "NOT_APPLICABLE", failure_reason="No text available.")]
    expected = EXPECTED_FIELDS[context.category]
    present = set(context.extraction.fields)
    if context.category == "AADHAAR_CARD" and "year_of_birth" in present:
        present.add("date_of_birth")
    if "date_of_incorporation" in present:  # a company PAN has no date of birth
        present.add("date_of_birth")
    missing = [FIELD_LABELS[item] for item in expected if item not in present]
    weak = [FIELD_LABELS.get(key, key) for key, item in context.extraction.fields.items() if item.confidence < context.rules.min_field_confidence]
    reasons = []
    if missing:
        reasons.append("Not found: " + ", ".join(missing) + ".")
    if weak:
        reasons.append("Low confidence: " + ", ".join(weak) + ".")
    return [result("validation.fields", name, "VALIDATION", "WARNING" if reasons else "PASSED", confidence=0.7,
                   extracted_value=f"{len(expected) - len(missing)} of {len(expected)} expected fields found",
                   failure_reason=" ".join(reasons) or None, details={"missing": missing, "low_confidence": weak})]


def check_id_format(context: DocumentContext) -> list[CheckResult]:
    name = "ID number format"
    if context.category == "ADDRESS_PROOF":
        return [result("validation.id_format", name, "VALIDATION", "NOT_APPLICABLE", failure_reason="Address proofs have no standard identifier.")]
    extraction = context.extraction
    if extraction is None or extraction.id_number_raw is None:
        return [result("validation.id_format", name, "VALIDATION", "NOT_APPLICABLE", failure_reason="No ID number was extracted.")]
    shown = context.value("id_number")
    if extraction.id_number_valid is False:
        reason = {"AADHAAR_CARD": "The Aadhaar number fails its Verhoeff checksum.", "PASSPORT": "The passport number fails its MRZ check digit."}.get(
            context.category, "The ID number has an invalid format.")
        return [result("validation.id_format", name, "VALIDATION", "FAILED", extracted_value=shown, confidence=context.field_confidence("id_number"),
                       failure_reason=reason + " It may be misread or invalid.", details={"notes": extraction.notes})]
    method = "checksum" if context.category in {"AADHAAR_CARD", "PASSPORT"} else "format"
    return [result("validation.id_format", name, "VALIDATION", "PASSED", extracted_value=shown, confidence=context.field_confidence("id_number"),
                   details={"validated_by": method, "notes": extraction.notes})]


def check_dates(context: DocumentContext) -> list[CheckResult]:
    results = []
    rules = context.rules
    dob = context.value("date_of_birth")
    if dob and date.fromisoformat(dob) > context.today:
        results.append(result("validation.date_of_birth", "Date of birth plausibility", "VALIDATION", "FAILED", extracted_value=dob,
                              failure_reason="The date of birth is in the future; it was probably misread."))
    expiry = context.value("expiry_date")
    if context.category in {"PASSPORT", "DRIVING_LICENCE"}:
        name = "Document expiry"
        if not expiry:
            results.append(result("validation.expiry", name, "VALIDATION", "NOT_APPLICABLE", failure_reason="No expiry date was extracted."))
        else:
            expires = date.fromisoformat(expiry)
            if expires < context.today:
                results.append(result("validation.expiry", name, "VALIDATION", "FAILED", extracted_value=expiry, confidence=context.field_confidence("expiry_date"),
                                      failure_reason=f"The document expired on {expires:%d %b %Y}."))
            elif expires < context.today + timedelta(days=rules.expiry_warning_days):
                results.append(result("validation.expiry", name, "VALIDATION", "WARNING", extracted_value=expiry, confidence=context.field_confidence("expiry_date"),
                                      failure_reason=f"The document expires soon ({expires:%d %b %Y})."))
            else:
                results.append(result("validation.expiry", name, "VALIDATION", "PASSED", extracted_value=expiry, confidence=context.field_confidence("expiry_date")))
    if context.category == "ADDRESS_PROOF":
        issued = context.value("issue_date")
        name = "Address proof recency"
        if not issued:
            results.append(result("validation.recency", name, "VALIDATION", "NOT_APPLICABLE", failure_reason="No document date was extracted."))
        elif date.fromisoformat(issued) < context.today - timedelta(days=rules.address_proof_max_age_days):
            results.append(result("validation.recency", name, "VALIDATION", "WARNING", extracted_value=issued, confidence=context.field_confidence("issue_date"),
                                  failure_reason=f"The most recent date on the document is older than {rules.address_proof_max_age_days} days."))
        else:
            results.append(result("validation.recency", name, "VALIDATION", "PASSED", extracted_value=issued, confidence=context.field_confidence("issue_date")))
    return results


# --- matching --------------------------------------------------------------------------

def normalize_name(value: str) -> list[str]:
    return [word for word in re.sub(r"[^A-Z ]", " ", value.upper()).split() if word not in {"MR", "MRS", "MS", "DR", "SHRI", "SMT"}]


def name_similarity(first: str, second: str) -> float:
    left, right = normalize_name(first), normalize_name(second)
    if not left or not right:
        return 0.0
    ratio = difflib.SequenceMatcher(None, " ".join(sorted(left)), " ".join(sorted(right))).ratio()
    shorter, longer = sorted((set(left), set(right)), key=len)
    # A missing middle name should not count as a different person.
    subset = 0.92 if len(shorter) >= 2 and shorter <= longer else 0.0
    # A missing part plus a small OCR slip in a word ("LAKSHMl"): every word still has a close match.
    # Scored as a warning (0.85), so the reviewer compares it with the image.
    close = all(any(difflib.SequenceMatcher(None, word, other).ratio() >= 0.8 for other in longer) for word in shorter)
    fuzzy_subset = 0.85 if len(shorter) >= 2 and close else 0.0
    return round(max(ratio, subset, fuzzy_subset), 3)


def check_name_match(context: DocumentContext) -> list[CheckResult]:
    found = context.value("name")
    targets = (("matching.name_declared", "Name vs customer-declared", context.declared.get("full_name")),
               ("matching.name_bank", "Name vs bank record", context.bank_record.get("full_name")))
    results = []
    for check_id, name, expected in targets:
        if not expected:
            results.append(result(check_id, name, "MATCHING", "NOT_APPLICABLE", failure_reason="No reference name to compare with."))
            continue
        if not found:
            results.append(result(check_id, name, "MATCHING", "NOT_APPLICABLE", expected_value=expected, failure_reason="No name was extracted from the document."))
            continue
        score = name_similarity(found, expected)
        rules = context.rules
        status = "PASSED" if score >= rules.name_match_pass else "WARNING" if score >= rules.name_match_warn else "FAILED"
        reason = {"WARNING": f"Names are similar but not identical ({score:.0%} similarity).",
                  "FAILED": f"The name on the document differs from the reference ({score:.0%} similarity)."}.get(status)
        results.append(result(check_id, name, "MATCHING", status, extracted_value=found, expected_value=expected, mismatch=status != "PASSED",
                              confidence=_clip(score),
                              failure_reason=reason, details={"similarity": score}))
    return results


def check_dob_match(context: DocumentContext) -> list[CheckResult]:
    found = context.value("date_of_birth")
    year = context.value("year_of_birth")
    targets = (("matching.dob_declared", "Date of birth vs customer-declared", context.declared.get("date_of_birth")),
               ("matching.dob_bank", "Date of birth vs bank record", context.bank_record.get("date_of_birth")))
    results = []
    for check_id, name, expected in targets:
        if not expected:
            results.append(result(check_id, name, "MATCHING", "NOT_APPLICABLE", failure_reason="No reference date of birth to compare with."))
        elif found:
            same = found == expected
            results.append(result(check_id, name, "MATCHING", "PASSED" if same else "FAILED", extracted_value=found, expected_value=expected,
                                  mismatch=not same, confidence=context.field_confidence("date_of_birth"),
                                  failure_reason=None if same else "The date of birth on the document differs from the reference."))
        elif year:
            estimated = (context.extraction.fields["year_of_birth"].method == "age") if context.extraction else False
            same = abs(int(year) - int(expected[:4])) <= 1 if estimated else year == expected[:4]
            results.append(result(check_id, name, "MATCHING", "PASSED" if same else "FAILED", extracted_value=f"Year {year}", expected_value=expected,
                                  mismatch=not same, confidence=context.field_confidence("year_of_birth"),
                                  failure_reason=None if same else "The year of birth on the document differs from the reference.",
                                  details={"compared": "year only"}))
        else:
            results.append(result(check_id, name, "MATCHING", "NOT_APPLICABLE", expected_value=expected, failure_reason="No date of birth was extracted."))
    return results


# --- duplicates (bank-scoped data supplied by the engine) ---------------------------------

def check_duplicate_file(context: DocumentContext) -> list[CheckResult]:
    name = "Duplicate file"
    others = [match for match in context.file_matches if not match["same_customer"]]
    if others:
        references = sorted({match["request_reference"] for match in others})
        return [result("duplicates.file", name, "DUPLICATES", "MANUAL_REVIEW", confidence=1.0, mismatch=True,
                       failure_reason="The identical file was submitted on another customer's application in this bank.",
                       details={"requests": references[:10]})]
    if context.file_matches:
        return [result("duplicates.file", name, "DUPLICATES", "PASSED", confidence=1.0,
                       details={"note": "Same file used in this customer's earlier request.", "requests": sorted({m["request_reference"] for m in context.file_matches})[:10]})]
    return [result("duplicates.file", name, "DUPLICATES", "PASSED", confidence=1.0)]


def check_duplicate_identity(context: DocumentContext) -> list[CheckResult]:
    name = "Duplicate ID number"
    if context.extraction is None or context.extraction.id_number_raw is None:
        return [result("duplicates.identity", name, "DUPLICATES", "NOT_APPLICABLE", failure_reason="No ID number was extracted.")]
    others = sorted({match["customer_reference"] for match in context.identity_matches if not match["same_customer"]})
    if others:
        return [result("duplicates.identity", name, "DUPLICATES", "MANUAL_REVIEW", mismatch=True, confidence=context.field_confidence("id_number"),
                       failure_reason="The same ID number appears on another customer's documents in this bank.", details={"customers": others[:10]})]
    return [result("duplicates.identity", name, "DUPLICATES", "PASSED", confidence=context.field_confidence("id_number"))]


# --- alteration indicators -------------------------------------------------------------

def check_alteration(context: DocumentContext) -> list[CheckResult]:
    name = "Alteration indicators"
    indicators = []
    if context.content_type == "application/pdf":
        metadata = imaging.pdf_metadata(context.data)
        tools = [metadata.get(key, "") for key in ("producer", "creator") if imaging.EDITING_SOFTWARE.search(metadata.get(key, ""))]
        if tools:
            indicators.append(f"Created or modified with editing software ({', '.join(tools)}).")
        if metadata["revisions"] > 1:
            indicators.append(f"The PDF was saved {metadata['revisions']} times (incremental edits).")
        if metadata.get("creationDate") and metadata.get("modDate") and metadata["creationDate"][:16] != metadata["modDate"][:16]:
            indicators.append("The PDF was modified after it was created.")
        details = {key: value for key, value in metadata.items() if key in {"producer", "creator", "revisions"}}
    else:
        metadata = imaging.image_metadata(context.data)
        if imaging.EDITING_SOFTWARE.search(metadata.get("Software", "")):
            indicators.append(f"Image metadata names editing software ({metadata['Software']}).")
        level = imaging.error_level(context.data)
        if level is not None and level > context.rules.error_level_warn:
            indicators.append(f"Error level analysis shows inconsistent compression in {level:.1%} of the image.")
        details = {"software": metadata.get("Software"), "error_level_ratio": None if level is None else round(level, 4)}
    caveat = "Indicators are not proof of tampering; editing tools and re-saving have innocent explanations."
    if indicators:
        # Never FAILED: simple image analysis cannot establish forgery.
        return [result("integrity.alteration", name, "INTEGRITY", "WARNING", confidence=0.4,
                       failure_reason=" ".join(indicators) + " " + caveat, details={**details, "indicators": indicators})]
    return [result("integrity.alteration", name, "INTEGRITY", "PASSED", confidence=0.3, details={**details, "note": "No indicators found. This does not prove authenticity."})]


def _address_tokens(value: str) -> set[str]:
    words = re.findall(r"[A-Z0-9]+", value.upper())
    return {word for word in words if word not in ADDRESS_NOISE and not re.fullmatch(r"[1-9]\d{5}", word) and len(word) > 1}


def address_comparison(found: str, expected: str) -> tuple[str, float, str | None]:
    """Compare a document address with a reference: (status, share of reference words found, reason).

    Addresses are written in many ways, so wording differences are a warning for the reviewer;
    only different PIN codes (both present) are treated as a mismatch.
    """
    pin_found = re.search(r"\b([1-9]\d{5})\b", found)
    pin_expected = re.search(r"\b([1-9]\d{5})\b", expected)
    reference = _address_tokens(expected)
    coverage = round(len(reference & _address_tokens(found)) / len(reference), 2) if reference else 0.0
    if pin_found and pin_expected and pin_found.group(1) != pin_expected.group(1):
        return "FAILED", coverage, f"PIN codes differ ({pin_found.group(1)} on the document, {pin_expected.group(1)} given)."
    if coverage >= 0.6 and (pin_found or not pin_expected):
        return "PASSED", coverage, None
    return "WARNING", coverage, f"Only {coverage:.0%} of the given address appears on the document; compare them manually."


def check_address_match(context: DocumentContext) -> list[CheckResult]:
    """Address on the document against the customer-declared address and the bank record."""
    if context.category not in ADDRESS_DOCUMENTS:
        return []
    found = context.value("address")
    targets = (("matching.address_declared", "Address vs customer-declared", context.declared.get("address")),
               ("matching.address_bank", "Address vs bank record", context.bank_record.get("address")))
    results = []
    for check_id, name, expected in targets:
        if not expected:
            results.append(result(check_id, name, "MATCHING", "NOT_APPLICABLE", failure_reason="No reference address to compare with."))
        elif not found:
            reason = "No address was read from the document."
            if context.category in ("AADHAAR_CARD", "VOTER_ID"):
                reason += " It is printed on the back of this card; ask for the back side if the address is needed."
            elif context.category == "PASSPORT":
                reason += " It is printed on the last page of the passport."
            results.append(result(check_id, name, "MATCHING", "NOT_APPLICABLE", expected_value=expected, failure_reason=reason))
        else:
            status, coverage, reason = address_comparison(found, expected)
            results.append(result(check_id, name, "MATCHING", status, extracted_value=found, expected_value=expected, mismatch=status != "PASSED",
                                  confidence=_clip(coverage), failure_reason=reason, details={"coverage": coverage}))
    return results


DOCUMENT_CHECKS = (
    check_resolution, check_sharpness, check_brightness, check_orientation, check_boundaries,
    check_ocr, check_document_type, check_field_presence, check_id_format, check_dates,
    check_name_match, check_dob_match, check_address_match, check_duplicate_file, check_duplicate_identity, check_alteration,
)


# --- request-level checks ------------------------------------------------------------------

def check_similar_customers(context: RequestContext) -> list[CheckResult]:
    name = "Potential duplicate customer"
    if context.similar_customers:
        return [result("duplicates.customer", name, "DUPLICATES", "WARNING", mismatch=True,
                       failure_reason="Other customers in this bank have the same name and date of birth.",
                       details={"customers": [item["reference"] for item in context.similar_customers][:10]})]
    return [result("duplicates.customer", name, "DUPLICATES", "PASSED")]


def check_open_requests(context: RequestContext) -> list[CheckResult]:
    name = "Duplicate KYC request"
    if context.open_requests:
        return [result("duplicates.request", name, "DUPLICATES", "WARNING",
                       failure_reason="This customer has other open KYC requests.", details={"requests": [item["reference"] for item in context.open_requests][:10]})]
    return [result("duplicates.request", name, "DUPLICATES", "PASSED")]


def check_face_disabled(context: RequestContext) -> list[CheckResult]:
    return [result("biometric.face_match", "Face verification", "BIOMETRIC", "NOT_APPLICABLE",
                   failure_reason="Disabled. Biometric processing requires explicit consent, security controls and legal approval first.")]


REQUEST_CHECKS = (check_similar_customers, check_open_requests, check_face_disabled)


def run_checks(registry, context) -> list[CheckResult]:
    """Run every check; a crashing check becomes a manual-review result instead of failing the job."""
    results = []
    for check in registry:
        try:
            results.extend(check(context))
        except Exception as exc:  # noqa: BLE001 - isolate checks from each other
            results.append(result(f"error.{check.__name__}", check.__name__.removeprefix("check_").replace("_", " ").capitalize(), "SYSTEM",
                                  "MANUAL_REVIEW", failure_reason=f"This check could not run ({type(exc).__name__})."))
    return results


def document_status(results: list[CheckResult]) -> str:
    statuses = {item.status for item in results}
    if "FAILED" in statuses:
        return "VERIFICATION_FAILED"
    if "MANUAL_REVIEW" in statuses:
        return "PENDING_REVIEW"
    return "PROCESSED"
