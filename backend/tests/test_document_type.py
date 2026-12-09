"""Document type validation at upload: confidence-based classification, quality checks kept,
and backend enforcement. Synthetic documents only; passing these does not measure accuracy
on genuine documents."""

import csv
import io
import logging
from pathlib import Path

import numpy as np
import pymupdf
import pytest
from PIL import Image, ImageDraw
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AuditEvent, DocumentVersion, VerificationJob
from app.verification.classify import ID_TYPES, classify, decide, mismatch
from app.verification.ocr import extract_text, find_tesseract
from app.verification.quality import assess
from app.verification.rules import DEFAULT_RULES
from samples import _font, card_image, id_document_lines, text_pdf
from test_bank_portal import HEADERS, client, create_customer, create_request, login  # noqa: F401
from test_kyc_management import DETAILS, issue_link, kyc, portal_client, post, transition  # noqa: F401
from test_verification_engine import drain, start, submit, upload, verification

requires_tesseract = pytest.mark.skipif(find_tesseract(None) is None, reason="Tesseract OCR is not installed")
FIXTURES = Path(__file__).parent / "fixtures" / "synthetic_25"
NAME, DOB = DETAILS["full_name"], "17/05/1990"  # matches the details the customer enters in start()
NOT_PAN = "This is not a PAN card. Please upload your PAN card."
UNCERTAIN = "We could not confidently identify this document. Please upload a clearer, complete copy of your {}."


def scan(category, **options):
    return card_image(id_document_lines(category, NAME, DOB), size=(1400, 1000), **options)


def digital(category):
    return text_pdf(id_document_lines(category, NAME, DOB))


def gate(data, content_type, expected):
    width = height = None
    if content_type != "application/pdf":
        width, height = Image.open(io.BytesIO(data)).size
    return assess(data, content_type, width, height, DEFAULT_RULES, None, expected_category=expected)


def blocking(report):
    return [item for item in report.issues if item["severity"] == "FAILED"]


def type_issue(report):
    return next((item for item in report.issues if item["code"] in ("WRONG_DOCUMENT_TYPE", "TYPE_UNCERTAIN", "TYPE_CONFIRMED")), None)


def png_bytes(image):
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


# --- classification units -----------------------------------------------------------------------

@pytest.mark.parametrize("category", ID_TYPES)
def test_each_supported_type_is_recognised_from_a_digital_pdf(category):
    result = classify(extract_text(digital(category), "application/pdf", None).text)
    assert result.detected == category and mismatch(category, result) is None
    for other in ID_TYPES:
        if other != category:
            assert mismatch(other, result) == "OTHER_TYPE_DETECTED"


@requires_tesseract
@pytest.mark.parametrize("category", ID_TYPES)
def test_each_supported_type_is_recognised_from_a_scan_via_ocr(category):
    assert classify(extract_text(scan(category), "image/png", None).text).detected == category


def test_a_single_number_pattern_is_not_enough_to_classify():
    assert classify("ABCPK1234E").detected is None                       # PAN-format token alone
    assert classify("4973 1582 6401").detected is None                   # 12-digit number alone
    assert classify("Ref XXXX XXXX 1234").detected is None               # masked number alone


def test_masked_aadhaar_and_underscored_headings_are_recognised():
    assert classify("AADHAAR TEST DOCUMENT\nName: A Sample\nDate of birth: 14/08/1992\nMasked ID: XXXX XXXX 1234").detected == "AADHAAR_CARD"
    assert classify("DOCUVERIFY | VOTER_ID TEST DOCUMENT\nName: A Sample\nDate of birth: 14/08/1992").detected == "VOTER_ID"
    assert classify("DRIVING_LICENCE TEST DOCUMENT\nName: A Sample\nDate of birth: 14/08/1992").detected == "DRIVING_LICENCE"


def test_address_proof_is_recognised_but_not_enforced():
    bill = classify("SYNTHETIC ELECTRICITY BILL\nConsumer number 12345\nName: Synthetic Person\nAddress: 12 Road, Pune 411001")
    assert bill.detected == "ADDRESS_PROOF" and mismatch("PAN_CARD", bill) == "OTHER_TYPE_DETECTED"
    assert mismatch("ADDRESS_PROOF", bill) is None
    assert mismatch("ADDRESS_PROOF", classify("\n".join(id_document_lines("AADHAAR_CARD")))) is None


def test_weak_evidence_is_uncertain_never_wrong():
    weak = classify("GOVERNMENT OF INDIA\nName: Synthetic Person\nDate of birth: 17/05/1990")
    decision = decide("AADHAAR_CARD", weak, text_is_clear=True)
    assert decision.outcome == "UNCERTAIN" and decision.detected is None
    # Unclear text with no signals: also uncertain, not "wrong document".
    assert decide("PAN_CARD", classify("Name smudged text"), text_is_clear=False).outcome == "UNCERTAIN"
    # Clearly read text with no sign of the selected type at all: a different document.
    assert decide("PAN_CARD", classify("CERTIFICATE OF COMPLETION awarded for the following course"), text_is_clear=True).outcome == "WRONG_TYPE"


def test_thresholds_are_configurable():
    from dataclasses import replace
    strict = replace(DEFAULT_RULES, type_match_score=20)
    assert decide("PAN_CARD", classify("\n".join(id_document_lines("PAN_CARD")), strict), text_is_clear=True, rules=strict).outcome == "UNCERTAIN"


# --- the 15 regression scenarios ------------------------------------------------------------------

def test_01_aadhaar_selected_as_aadhaar():
    issue = type_issue(gate(digital("AADHAAR_CARD"), "application/pdf", "AADHAAR_CARD"))
    assert issue["code"] == "TYPE_CONFIRMED" and issue["message"] == "Aadhaar card detected successfully."


def test_02_pan_selected_as_pan():
    report = gate(digital("PAN_CARD"), "application/pdf", "PAN_CARD")
    assert report.status == "PASSED" and type_issue(report)["message"] == "PAN card detected successfully."


def test_03_aadhaar_uploaded_under_pan():
    issue = type_issue(gate(digital("AADHAAR_CARD"), "application/pdf", "PAN_CARD"))
    assert issue["code"] == "WRONG_DOCUMENT_TYPE" and issue["detected_type"] == "AADHAAR_CARD"
    assert issue["message"] == "This appears to be an Aadhaar card, not a PAN card. Please upload your PAN card."


def test_04_pan_uploaded_under_aadhaar():
    issue = type_issue(gate(digital("PAN_CARD"), "application/pdf", "AADHAAR_CARD"))
    assert issue["message"] == "This appears to be a PAN card, not an Aadhaar card. Please upload your Aadhaar card."


def test_05_passport_uploaded_under_aadhaar():
    issue = type_issue(gate(digital("PASSPORT"), "application/pdf", "AADHAAR_CARD"))
    assert issue["message"] == "This appears to be a passport, not an Aadhaar card. Please upload your Aadhaar card."


def test_06_driving_licence_uploaded_under_pan():
    issue = type_issue(gate(digital("DRIVING_LICENCE"), "application/pdf", "PAN_CARD"))
    assert issue["detected_type"] == "DRIVING_LICENCE" and issue["message"].startswith("This appears to be a driving licence, not a PAN card.")


@requires_tesseract
def test_07_clear_document_with_watermark():
    image = Image.open(io.BytesIO(scan("AADHAAR_CARD"))).convert("RGB")
    draw = ImageDraw.Draw(image)
    draw.text((180, 760), "SYNTHETIC SAMPLE - NOT VALID", fill=(232, 190, 190), font=_font(64))
    report = gate(png_bytes(image), "image/png", "AADHAAR_CARD")
    assert not blocking(report) and type_issue(report)["code"] == "TYPE_CONFIRMED"


@pytest.mark.parametrize("category", ["AADHAAR_CARD", "PAN_CARD"])
def test_08_09_blurry_documents_fail_quality_not_type(category):
    report = gate(scan(category, blur=3), "image/png", category)
    assert [item["code"] for item in blocking(report)] == ["BLURRY"] and type_issue(report) is None


@requires_tesseract
@pytest.mark.parametrize("degrees", [90, 180, 270])
def test_10_rotated_document_is_corrected_and_recognised(degrees):
    report = gate(scan("PAN_CARD", rotate=degrees), "image/png", "PAN_CARD")
    assert not blocking(report) and type_issue(report)["code"] == "TYPE_CONFIRMED"


@requires_tesseract
def test_10b_sideways_document_where_orientation_detection_fails():
    """PAS-03 from the synthetic set: Tesseract's orientation detection gives no answer for it."""
    data = (FIXTURES / "PAS-03_PASSPORT_rotated_sideways.png").read_bytes()
    report = gate(data, "image/png", "PASSPORT")
    assert not blocking(report) and type_issue(report)["code"] == "TYPE_CONFIRMED"


def _scanned_pdf(*images):
    document = pymupdf.open()
    for data in images:
        page = document.new_page(width=595, height=842)
        page.insert_image(page.rect, stream=data)
    output = document.tobytes()
    document.close()
    return output


@requires_tesseract
def test_11_multi_page_scanned_pdf_uses_every_page():
    """Image-only PDF: page 1 has no identifying text, page 2 is the Aadhaar card."""
    cover = card_image(["Customer document upload", "Scanned copy attached on the next page", "Please see page 2"], size=(1400, 1000))
    pdf = _scanned_pdf(cover, scan("AADHAAR_CARD"))
    report = gate(pdf, "application/pdf", "AADHAAR_CARD")
    assert not blocking(report) and type_issue(report)["code"] == "TYPE_CONFIRMED"
    assert type_issue(gate(pdf, "application/pdf", "PAN_CARD"))["detected_type"] == "AADHAAR_CARD"


def test_11b_scanned_pdf_with_a_text_layer_still_gets_image_quality_checks():
    """Scanner apps add a text layer to photos; a blurry scan inside a PDF must still fail as blurry."""
    document = pymupdf.open(stream=_scanned_pdf(scan("PAN_CARD", blur=4)), filetype="pdf")
    document[0].insert_text((20, 20), "INCOME TAX DEPARTMENT Permanent Account Number scanned copy", fontsize=4)
    data = document.tobytes()
    document.close()
    assert [item["code"] for item in blocking(gate(data, "application/pdf", "PAN_CARD"))] == ["BLURRY"]


def test_12_low_resolution_image_blocks_only_when_it_cannot_be_read():
    unreadable = gate(card_image(id_document_lines("PAN_CARD"), size=(420, 270), font_size=6), "image/png", "PAN_CARD")
    assert [item["code"] for item in blocking(unreadable)] == ["TOO_SMALL"] and type_issue(unreadable) is None
    readable = gate(card_image(id_document_lines("PAN_CARD"), size=(420, 270), font_size=12), "image/png", "PAN_CARD")
    assert not blocking(readable) and type_issue(readable)["code"] == "TYPE_CONFIRMED"  # small, but it reads


@requires_tesseract
def test_13_ocr_failure_is_a_readability_error_not_a_wrong_document():
    noise = Image.fromarray((np.random.default_rng(7).random((900, 1400)) * 255).astype("uint8"))
    report = gate(png_bytes(noise), "image/png", "PAN_CARD")
    assert [item["code"] for item in blocking(report)] == ["UNREADABLE"] and type_issue(report) is None
    assert blocking(report)[0]["message"].startswith("We could not read the document. Please check the image quality and upload it again")


def test_13b_ocr_engine_unavailable_never_rejects_as_wrong(monkeypatch):
    from app.verification import quality
    from app.verification.ocr import OcrUnavailable

    def unavailable(*args, **kwargs):
        raise OcrUnavailable("Tesseract OCR is not installed")
    monkeypatch.setattr(quality, "extract_text", unavailable)
    report = gate(scan("PAN_CARD"), "image/png", "AADHAAR_CARD")
    assert not blocking(report) and type_issue(report) is None and not report.readability_assessed


def test_14_unsupported_or_corrupted_files_are_rejected(kyc):
    _, portal, _, _ = start(kyc)
    corrupted_png = scan("PAN_CARD")[:400]
    for data, name, content_type in ((b"MZ\x90\x00 not a document", "pan.exe", "application/octet-stream"),
                                     (corrupted_png, "pan.png", "image/png"),
                                     (b"%PDF-1.4\n%broken", "pan.pdf", "application/pdf")):
        response = portal.post("/api/portal/documents/PAN_CARD", content=data,
                               headers={**HEADERS, "Content-Type": content_type, "X-File-Name": name})
        assert response.status_code in (415, 422), (name, response.status_code)


@requires_tesseract
def test_15_genuine_looking_image_with_low_classification_confidence_asks_for_a_clearer_copy():
    """Readable, but only weak hints (no heading, no number): ask for a clearer copy, never 'wrong document'."""
    weak = card_image(["Government of India", f"Name: {NAME}", f"DOB: {DOB}", "Gender: Female"], size=(1400, 1000))
    issue = type_issue(gate(weak, "image/png", "AADHAAR_CARD"))
    assert issue["code"] == "TYPE_UNCERTAIN" and issue["message"] == UNCERTAIN.format("Aadhaar card")
    assert issue["detected_type"] is None


def test_unrelated_clear_document_is_not_the_selected_type():
    certificate = text_pdf(["CERTIFICATE OF COMPLETION", "This certificate has been awarded to", "Synthetic Person",
                            "for completion of the following course", "Awarded on 2026-10-16"])
    issue = type_issue(gate(certificate, "application/pdf", "PAN_CARD"))
    assert issue["code"] == "WRONG_DOCUMENT_TYPE" and issue["message"] == NOT_PAN and issue["detected_type"] is None


# --- the user's synthetic 25-case dataset (type outcome per manifest) ----------------------------

CASES = list(csv.DictReader(open(FIXTURES / "README_and_test_manifest.csv", encoding="utf-8")))
SELECTED = {"AADHAAR": "AADHAAR_CARD", "PAN": "PAN_CARD", "PASSPORT": "PASSPORT", "DRIVING_LICENCE": "DRIVING_LICENCE",
            "ADDRESS_PROOF": "ADDRESS_PROOF"}


@requires_tesseract
@pytest.mark.parametrize("case", CASES, ids=[case["test_case_id"] for case in CASES])
def test_synthetic_dataset_type_outcomes(case):
    path = next(FIXTURES.glob(f"{case['test_case_id']}_*.png"))
    report = gate(path.read_bytes(), "image/png", SELECTED[case["selected_document_type"]])
    rejected = any(item["code"] in ("WRONG_DOCUMENT_TYPE", "TYPE_UNCERTAIN") for item in blocking(report))
    assert rejected == (case["expected_type_result"] == "FAIL"), report.issues
    if case["expected_type_result"] == "FAIL":
        assert type_issue(report)["code"] == "WRONG_DOCUMENT_TYPE" and type_issue(report)["detected_type"] is not None
    if case["condition"] == "Blurred":
        assert any(item["code"] == "BLURRY" for item in blocking(report))


# --- diagnostics ----------------------------------------------------------------------------------

def test_classification_is_logged_without_document_values(caplog):
    caplog.set_level(logging.INFO, logger="docuverify.classification")
    gate(digital("AADHAAR_CARD"), "application/pdf", "PAN_CARD")
    record = next(item for item in caplog.records if item.name == "docuverify.classification")
    entry = record.classification
    assert entry["selected_type"] == "PAN_CARD" and entry["detected_type"] == "AADHAAR_CARD" and entry["outcome"] == "WRONG_TYPE"
    assert entry["ocr_status"] == "pdf-text" and entry["confidence"] > 0 and entry["reason"]
    assert any(signal.startswith("identifier:") for signal in entry["signals"])
    logged = str(entry)
    assert "4973" not in logged and NAME not in logged and "ABCP" not in logged


# --- end to end through the API -------------------------------------------------------------------

def _pan(application):
    return next(item for item in application["documents"] if item["category"] == "PAN_CARD")


def test_wrong_document_blocks_submission_until_replaced_and_revalidated(kyc):
    record, portal, _, _ = start(kyc)
    application = upload(portal, "PAN_CARD", digital("PASSPORT"), "passport.pdf", "application/pdf")
    issue = _pan(application)["current_version"]["quality"]["issues"][0]
    assert issue["message"] == "This appears to be a passport, not a PAN card. Please upload your PAN card."
    assert issue["detected_type"] == "PASSPORT" and issue["confidence"] > 0
    assert application["quality_failed_documents"] == ["PAN_CARD"]

    version = portal.get("/api/portal/application").json()["details"]["version"]
    refused = portal.post("/api/portal/application/submit", json={"consent": True, "version": version}, headers=HEADERS)
    assert refused.status_code == 409 and "document type" in refused.json()["detail"]
    login(kyc, "review-a")
    assert kyc.get(f"/api/kyc-requests/{record['id']}").json()["status"] == "AWAITING_DOCUMENTS"
    assert kyc.get("/api/review-queue", params={"view": "all"}).json()["total"] == 0
    with Session(kyc.app.state.engine) as db:
        assert db.scalar(select(VerificationJob)) is None
        uploaded = db.scalars(select(AuditEvent).where(AuditEvent.action == "DOCUMENT_UPLOADED")).one()
        assert uploaded.details["quality_issues"] == ["WRONG_DOCUMENT_TYPE"] and "Synthetic" not in str(uploaded.details)

    application = upload(portal, "PAN_CARD", digital("PAN_CARD"), "pan.pdf", "application/pdf")
    quality = _pan(application)["current_version"]["quality"]
    assert quality["status"] == "PASSED" and quality["issues"][0]["message"] == "PAN card detected successfully."
    with Session(kyc.app.state.engine) as db:
        assert db.scalars(select(DocumentVersion).where(DocumentVersion.version_number == 1)).one().deleted_at is not None
    assert submit(portal)["status"] == "VERIFICATION_IN_PROGRESS"
    drain(kyc.app)
    login(kyc, "review-a")
    checks = {item["check_id"]: item for item in verification(kyc, record)["documents"][0]["results"]}
    assert checks["extraction.document_type"]["status"] == "PASSED"


@requires_tesseract
def test_uncertain_documents_also_block_submission(kyc):
    _, portal, _, _ = start(kyc)
    weak = card_image(["Government of India", f"Name: {NAME}", f"DOB: {DOB}"], size=(1400, 1000))
    application = upload(portal, "PAN_CARD", weak, "pan.png", "image/png")
    assert _pan(application)["current_version"]["quality"]["issues"][0]["code"] == "TYPE_UNCERTAIN"
    version = application["details"]["version"]
    assert portal.post("/api/portal/application/submit", json={"consent": True, "version": version}, headers=HEADERS).status_code == 409


def test_staff_uploads_get_the_same_type_check(kyc):
    login(kyc, "admin-a")
    record = create_request(kyc, create_customer(kyc)["id"], ["PAN_CARD"])
    response = kyc.post(f"/api/kyc-requests/{record['id']}/documents/PAN_CARD", content=digital("DRIVING_LICENCE"),
                        headers={**HEADERS, "Content-Type": "application/pdf", "X-File-Name": "dl.pdf"})
    assert response.status_code == 201
    issue = response.json()["current_version"]["quality"]["issues"][0]
    assert issue["detected_type"] == "DRIVING_LICENCE" and "not a PAN card" in issue["message"]


def test_engine_names_the_detected_type_for_reviewers():
    from app.verification.checks import DocumentContext, check_document_type
    from app.verification.fields import extract
    text = extract_text(digital("AADHAAR_CARD"), "application/pdf", None)
    context = DocumentContext(category="PAN_CARD", content_type="application/pdf", data=b"", width=None, height=None, pages=[],
                              text=text, ocr_error=None, extraction=extract("PAN_CARD", text.text, 1.0), rules=DEFAULT_RULES)
    result = check_document_type(context)[0]
    assert result.status == "MANUAL_REVIEW" and result.mismatch and "looks like an Aadhaar card" in result.failure_reason


def _scanner_app_pdf(photo: bytes) -> bytes:
    """Mimics a phone scanner-app PDF: an oversized page, the photo in a narrow strip, and a
    tiny "Scanned by ..." text layer (which once made the file look like a born-digital PDF)."""
    document = pymupdf.open()
    for _ in range(2):
        page = document.new_page(width=1413, height=2000)
        page.insert_image(pymupdf.Rect(304, 28, 1108, 1929), stream=photo)
        page.insert_text((560, 1980), "Scanned by TapScanner", fontsize=14)
    data = document.tobytes()
    document.close()
    return data


@requires_tesseract
def test_scanner_app_pdf_with_grey_photo_on_an_oversized_page_is_read_and_recognised():
    from app.verification.ocr import pdf_is_scanned
    letter = ["Enrolment No.: 1234/56789/01234", "To", NAME, "D/O Synthetic Parent", "12 Synthetic Street",
              "Synthetic Town 600001", "Aadhaar - SPECIMEN, NOT VALID", "Your Aadhaar No.:", "XXXX XXXX 1234"]
    photo = card_image(letter, size=(846, 2000), background=(150, 150, 150), fmt="JPEG", font_size=30)
    pdf = _scanner_app_pdf(photo)
    assert pdf_is_scanned(pdf)
    report = gate(pdf, "application/pdf", "AADHAAR_CARD")
    assert not blocking(report) and type_issue(report)["code"] == "TYPE_CONFIRMED"
    assert type_issue(gate(pdf, "application/pdf", "PAN_CARD"))["detected_type"] == "AADHAAR_CARD"


# --- less noise: warnings only where they mean something ----------------------------------------

def _context(case, category):
    from app.verification.checks import DocumentContext
    from app.verification.fields import extract
    path = next(FIXTURES.glob(f"{case}_*.png"))
    data = path.read_bytes()
    width, height = Image.open(path).size
    text = extract_text(data, "image/png", None)
    return DocumentContext(category=category, content_type="image/png", data=data, width=width, height=height, pages=text.pages,
                           text=text, ocr_error=None, extraction=extract(category, text.text, text.mean_confidence), rules=DEFAULT_RULES)


@requires_tesseract
def test_clean_white_cards_are_not_overexposed_but_washed_out_photos_are():
    from app.verification.checks import check_brightness
    assert check_brightness(_context("AAD-01", "AADHAAR_CARD"))[0].status == "PASSED"
    washed = check_brightness(_context("AAD-03", "AADHAAR_CARD"))[0]
    assert washed.status == "WARNING" and "overexposed" in washed.failure_reason


@requires_tesseract
def test_low_resolution_is_not_flagged_when_the_text_reads_clearly():
    from app.verification.checks import check_resolution
    resolution = check_resolution(_context("PAN-01", "PAN_CARD"))[0]
    assert resolution.status == "PASSED" and "read clearly" in resolution.failure_reason
    report = gate((FIXTURES / "PAN-01_PAN_good_quality.png").read_bytes(), "image/png", "PAN_CARD")
    assert report.status == "PASSED" and [item["code"] for item in report.issues] == ["TYPE_CONFIRMED"]
    # Without OCR the advice stays, because nothing confirmed the text was readable.
    assert check_resolution(_context("PAN-01", "PAN_CARD").__class__(**{**_context("PAN-01", "PAN_CARD").__dict__, "text": None}))[0].status == "WARNING"


@requires_tesseract
def test_reviewer_type_check_agrees_with_the_upload_gate():
    from app.verification.checks import check_document_type
    result = check_document_type(_context("PAN-01", "PAN_CARD"))[0]
    assert result.status == "PASSED" and any(signal.startswith("heading:") for signal in result.details["evidence"])


# --- readability decides: image measurements do not block a document that can be read ------------

def test_a_blurry_photo_whose_text_is_read_is_accepted():
    data = scan("PAN_CARD", blur=2.0)  # below the sharpness limit, but still legible
    from app.verification import imaging
    from app.verification.ocr import page_images
    assert imaging.sharpness(page_images(data, "image/png", 150)[0]) < DEFAULT_RULES.sharpness_fail
    report = gate(data, "image/png", "PAN_CARD")
    assert not blocking(report) and type_issue(report)["code"] == "TYPE_CONFIRMED"


def test_an_illegible_photo_is_still_refused_with_the_image_reason():
    report = gate(scan("PAN_CARD", blur=6), "image/png", "PAN_CARD")
    assert [item["code"] for item in blocking(report)] == ["BLURRY"] and type_issue(report) is None


def test_without_ocr_image_problems_still_block(monkeypatch):
    from app.verification import quality
    from app.verification.ocr import OcrUnavailable

    def unavailable(*args, **kwargs):
        raise OcrUnavailable("Tesseract OCR is not installed")
    monkeypatch.setattr(quality, "extract_text", unavailable)
    report = gate(scan("PAN_CARD", blur=2.0), "image/png", "PAN_CARD")
    assert [item["code"] for item in blocking(report)] == ["BLURRY"]  # nothing can confirm it is readable


def test_reviewer_check_marks_a_readable_blurry_photo_as_a_warning():
    from app.verification.checks import DocumentContext, check_sharpness
    from app.verification.fields import extract as extract_fields
    data = scan("PAN_CARD", blur=2.0)
    text = extract_text(data, "image/png", None)
    context = DocumentContext(category="PAN_CARD", content_type="image/png", data=data, width=1400, height=1000, pages=text.pages,
                              text=text, ocr_error=None, extraction=extract_fields("PAN_CARD", text.field_text, text.mean_confidence),
                              rules=DEFAULT_RULES)
    result = check_sharpness(context)[0]
    assert result.status == "WARNING" and "text was read" in result.failure_reason
