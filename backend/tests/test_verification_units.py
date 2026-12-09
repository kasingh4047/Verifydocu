from datetime import date

import pytest

from app.verification import checks
from app.verification.checks import DocumentContext, name_similarity
from app.verification.fields import (
    extract, labelled_date, mask_aadhaar, mrz_check_digit, parse_mrz, redact_text, type_evidence, verhoeff_valid,
)
from app.verification.ocr import TextResult, page_images
from app.verification.rules import DEFAULT_RULES
from samples import aadhaar_number, card_image, passport_mrz, text_pdf

TODAY = date(2026, 11, 18)


# --- field extraction ------------------------------------------------------------------

def test_pan_extraction_with_ocr_confusion_correction():
    text = "INCOME TAX DEPARTMENT GOVT. OF INDIA\nPermanent Account Number Card\nABCPK12З4E\nABCPKI234E\nName\nAsha Synthetic Rao\nDate of Birth\n17/08/1990"
    extraction = extract("PAN_CARD", text, 0.95)
    assert extraction.fields["id_number"].value == "ABCPK1234E"  # 'I' read as '1'
    assert extraction.fields["id_number"].confidence < 0.9          # corrected values are less certain
    assert extraction.fields["name"].value == "ASHA SYNTHETIC RAO"
    assert extraction.fields["date_of_birth"].value == "1990-08-17"
    assert "INCOME TAX" in type_evidence("PAN_CARD", text, extraction)


def test_aadhaar_is_checksum_validated_masked_and_redacted():
    number = aadhaar_number()
    spaced = f"{number[:4]} {number[4:8]} {number[8:]}"
    assert verhoeff_valid(number) and not verhoeff_valid(number[:-1] + str((int(number[-1]) + 1) % 10))
    text = f"Government of India\nName: Asha Synthetic\nDOB: 17/08/1990\n{spaced}\nAadhaar - Aam Aadmi ka Adhikar"
    extraction = extract("AADHAAR_CARD", text, 0.9)
    assert extraction.fields["id_number"].value == mask_aadhaar(number) == f"XXXX XXXX {number[-4:]}"
    assert extraction.id_number_valid is True
    assert number not in str(extraction.public_fields())
    assert redact_text(f"id {spaced} and {number}") == f"id XXXX XXXX {number[-4:]} and XXXX XXXX {number[-4:]}"
    invalid = extract("AADHAAR_CARD", "AADHAAR\n2345 6789 0123", 0.9)
    assert invalid.id_number_valid is False and invalid.fields["id_number"].value == "XXXX XXXX 0123"


def test_passport_mrz_parsing_and_check_digits():
    assert mrz_check_digit("L898902C3") == 6  # ICAO 9303 specimen
    line1, line2 = passport_mrz()
    parsed = parse_mrz(f"REPUBLIC OF INDIA\n{line1}\n{line2}")
    assert parsed["number"] == "Z1234567" and parsed["name"] == "ASHA SYNTHETIC"
    assert parsed["dob"] == date(1990, 8, 17) and parsed["expiry"] == date(2034, 12, 31)
    assert all(parsed["checks"].values())
    extraction = extract("PASSPORT", f"{line1}\n{line2}", 0.9)
    assert extraction.fields["id_number"].method == "mrz" and extraction.id_number_valid
    bad1, bad2 = passport_mrz(corrupt=True)
    corrupted = extract("PASSPORT", f"{bad1}\n{bad2}", 0.9)
    assert corrupted.id_number_valid is False and "invalid" in corrupted.notes[0]


def test_other_document_types_and_dates():
    licence = extract("DRIVING_LICENCE", "Driving Licence\nDL No: MH12 2015 0012345\nName: Asha Synthetic\nDOB: 17-08-1990\nValid Till: 01/01/2024", 0.9)
    assert licence.fields["id_number"].value == "MH12 20150012345" and licence.fields["expiry_date"].value == "2024-01-01"
    voter = extract("VOTER_ID", "ELECTION COMMISSION OF INDIA\nABC1234567\nElector's Name: Asha Synthetic", 0.9)
    assert voter.fields["id_number"].value == "ABC1234567" and voter.fields["name"].value == "ASHA SYNTHETIC"
    bill = extract("ADDRESS_PROOF", "Electricity Bill\nName: Asha Synthetic\nAddress: 7 Synthetic Lane, Pune 411001\nBill date 01/10/2026", 0.9)
    assert bill.fields["pincode"].value == "411001" and bill.fields["address"].value.endswith("411001")
    assert labelled_date("DATE OF BIRTH\n17/08/1990", ("DATE OF BIRTH",)) == date(1990, 8, 17)
    assert labelled_date("DOB 31/02/1990", ("DOB",)) is None  # impossible dates are ignored


def test_name_similarity():
    assert name_similarity("ASHA SYNTHETIC RAO", "Asha Synthetic Rao") == 1.0
    assert name_similarity("RAO ASHA SYNTHETIC", "Asha Synthetic Rao") == 1.0         # order-insensitive
    assert name_similarity("ASHA RAO", "Asha Synthetic Rao") >= 0.9                   # missing middle name
    assert 0.75 <= name_similarity("ASHA SYNTHETC RAO", "Asha Synthetic Rao") < 0.99  # OCR typo
    assert name_similarity("VIKRAM SHAH", "Asha Synthetic Rao") < 0.6


# --- checks ------------------------------------------------------------------------------

def context(category="PAN_CARD", text="", content_type="image/png", data=None, pages=None, declared=None, bank=None, **extra):
    text_result = TextResult(text, "tesseract test", extra.pop("confidence", 0.92), len(text.split()), extra.pop("rotation", 0)) if text is not None else None
    extraction = extract(category, text, text_result.mean_confidence) if text_result else None
    image = data or card_image(["SAMPLE"])
    return DocumentContext(category=category, content_type=content_type, data=image, width=extra.pop("width", 1400), height=extra.pop("height", 900),
                           pages=pages if pages is not None else page_images(image, content_type), text=text_result, ocr_error=extra.pop("ocr_error", None),
                           extraction=extraction, rules=DEFAULT_RULES, declared=declared or {}, bank_record=bank or {}, today=TODAY, **extra)


def by_id(results):
    return {item.check_id: item for item in results}


PAN_TEXT = "INCOME TAX DEPARTMENT\nABCPK1234E\nName: Asha Synthetic Rao\nDOB: 17/08/1990"


def test_matching_reports_mismatches_with_reasons():
    results = by_id(checks.run_checks(checks.DOCUMENT_CHECKS, context(
        text=PAN_TEXT, declared={"full_name": "Asha Synthetic Rao", "date_of_birth": "1990-08-17"},
        bank={"full_name": "Vikram Shah", "date_of_birth": "1985-01-01"})))
    assert results["matching.name_declared"].status == "PASSED"
    bank_name = results["matching.name_bank"]
    assert bank_name.status == "FAILED" and bank_name.mismatch and bank_name.expected_value == "Vikram Shah"
    assert "differs" in bank_name.failure_reason and "similarity" in bank_name.failure_reason
    assert results["matching.dob_declared"].status == "PASSED"
    assert results["matching.dob_bank"].status == "FAILED" and results["matching.dob_bank"].extracted_value == "1990-08-17"
    assert results["validation.id_format"].status == "PASSED"
    assert checks.document_status(list(results.values())) == "VERIFICATION_FAILED"


def test_expired_documents_missing_fields_and_unrecognised_type():
    line1, line2 = passport_mrz(expiry="250101")
    results = by_id(checks.run_checks(checks.DOCUMENT_CHECKS, context("PASSPORT", text=f"PASSPORT\n{line1}\n{line2}")))
    assert results["validation.expiry"].status == "FAILED" and "expired on 01 Jan 2025" in results["validation.expiry"].failure_reason
    soon = by_id(checks.run_checks(checks.DOCUMENT_CHECKS, context("PASSPORT", text=f"PASSPORT\n{passport_mrz(expiry='261201')[0]}\n{passport_mrz(expiry='261201')[1]}")))
    assert soon["validation.expiry"].status == "WARNING"
    partial = by_id(checks.run_checks(checks.DOCUMENT_CHECKS, context("PAN_CARD", text="INCOME TAX DEPARTMENT\nABCPK1234E\nsome other text here")))
    assert partial["validation.fields"].status == "WARNING" and "Name" in partial["validation.fields"].failure_reason
    wrong = by_id(checks.run_checks(checks.DOCUMENT_CHECKS, context("PASSPORT", text="ELECTRICITY BILL consumer number 1234 amount due 500")))
    assert wrong["extraction.document_type"].status == "MANUAL_REVIEW" and "could not be confirmed" in wrong["extraction.document_type"].failure_reason


def test_ocr_unavailable_and_low_confidence_need_manual_review():
    unavailable = by_id(checks.run_checks(checks.DOCUMENT_CHECKS, context(text=None, ocr_error="Tesseract OCR is not installed")))
    assert unavailable["extraction.ocr"].status == "MANUAL_REVIEW" and "not installed" in unavailable["extraction.ocr"].failure_reason
    assert checks.document_status(list(unavailable.values())) == "PENDING_REVIEW"
    low = by_id(checks.run_checks(checks.DOCUMENT_CHECKS, context(text=PAN_TEXT, confidence=0.3)))
    assert low["extraction.ocr"].status == "MANUAL_REVIEW"


def test_image_quality_checks():
    clear = by_id(checks.run_checks(checks.DOCUMENT_CHECKS, context(text=PAN_TEXT, data=card_image(["INCOME TAX DEPARTMENT", "ABCPK1234E"] * 4))))
    assert clear["quality.sharpness"].status == "PASSED" and clear["quality.resolution"].status == "PASSED"
    blurry_image = card_image(["INCOME TAX DEPARTMENT", "ABCPK1234E"] * 4, blur=6)
    blurry = by_id(checks.run_checks(checks.DOCUMENT_CHECKS, context(text=PAN_TEXT, data=blurry_image)))
    assert blurry["quality.sharpness"].status in {"FAILED", "WARNING"} and "blur" in blurry["quality.sharpness"].failure_reason
    dark_image = card_image(["TEXT"], background=(25, 25, 25))
    assert by_id(checks.check_brightness(context(text=PAN_TEXT, data=dark_image)))["quality.brightness"].status == "WARNING"
    small = by_id(checks.check_resolution(context(text=PAN_TEXT, width=420, height=300)))
    assert small["quality.resolution"].status == "WARNING" and "text was read" in small["quality.resolution"].failure_reason
    unread = by_id(checks.check_resolution(context(text=None, width=420, height=300, ocr_error="Tesseract OCR is not installed")))
    assert unread["quality.resolution"].status == "FAILED"  # nothing confirmed it could be read
    rotated = by_id(checks.check_orientation(context(text=PAN_TEXT, rotation=90)))
    assert rotated["quality.orientation"].status == "WARNING" and "90" in rotated["quality.orientation"].failure_reason
    digital = checks.run_checks(checks.DOCUMENT_CHECKS, context(text=PAN_TEXT, content_type="application/pdf", data=text_pdf(PAN_TEXT.splitlines()),
                                                                pages=[]))
    digital_by_id = by_id(digital)
    digital_by_id["extraction.ocr"]  # noqa: B018 - present
    assert all(digital_by_id[key].status in {"NOT_APPLICABLE", "MANUAL_REVIEW"} for key in ("quality.sharpness", "quality.brightness"))


def test_alteration_indicators_are_warnings_never_failures():
    edited = by_id(checks.check_alteration(context(text=PAN_TEXT, data=card_image(["X"], fmt="JPEG", software="Adobe Photoshop 25.0"))))
    assert edited["integrity.alteration"].status == "WARNING"
    assert "Photoshop" in edited["integrity.alteration"].failure_reason and "not proof" in edited["integrity.alteration"].failure_reason
    clean = by_id(checks.check_alteration(context(text=PAN_TEXT, data=card_image(["X"], fmt="JPEG"))))
    assert clean["integrity.alteration"].status == "PASSED" and "does not prove" in clean["integrity.alteration"].details["note"]
    pdf = by_id(checks.check_alteration(context(text=PAN_TEXT, content_type="application/pdf", data=text_pdf(["x"], producer="GIMP 2.10"), pages=[])))
    assert pdf["integrity.alteration"].status == "WARNING"
    for result in (edited, pdf):
        assert all(item.status != "FAILED" for item in result.values())


def test_duplicates_and_request_checks():
    ctx = context(text=PAN_TEXT, file_matches=[{"request_reference": "KYC-261101-AAAAAA", "same_customer": False}],
                  identity_matches=[{"customer_reference": "CUS-OTHER001", "same_customer": False}])
    results = by_id(checks.run_checks(checks.DOCUMENT_CHECKS, ctx))
    assert results["duplicates.file"].status == "MANUAL_REVIEW" and results["duplicates.file"].details["requests"] == ["KYC-261101-AAAAAA"]
    assert results["duplicates.identity"].status == "MANUAL_REVIEW" and results["duplicates.identity"].details["customers"] == ["CUS-OTHER001"]
    same = by_id(checks.check_duplicate_file(context(text=PAN_TEXT, file_matches=[{"request_reference": "KYC-1", "same_customer": True}])))
    assert same["duplicates.file"].status == "PASSED"
    request = by_id(checks.run_checks(checks.REQUEST_CHECKS, checks.RequestContext("CUS-1", [{"reference": "CUS-2"}], [{"reference": "KYC-2"}])))
    assert request["duplicates.customer"].status == "WARNING" and request["duplicates.request"].status == "WARNING"
    assert request["biometric.face_match"].status == "NOT_APPLICABLE" and "Disabled" in request["biometric.face_match"].failure_reason


def test_a_crashing_check_becomes_manual_review():
    def broken(_context):
        raise ValueError("boom")
    results = checks.run_checks((broken,), context(text=PAN_TEXT))
    assert results[0].status == "MANUAL_REVIEW" and "could not run" in results[0].failure_reason


@pytest.mark.parametrize("status_set,expected", [({"PASSED", "WARNING"}, "PROCESSED"), ({"PASSED", "MANUAL_REVIEW"}, "PENDING_REVIEW"),
                                                 ({"FAILED", "MANUAL_REVIEW"}, "VERIFICATION_FAILED")])
def test_document_status_mapping(status_set, expected):
    assert checks.document_status([checks.result("x", "x", "X", status) for status in status_set]) == expected


# --- form layouts: labels and values in separate columns --------------------------------------

def test_visual_rows_put_labels_back_beside_their_values():
    from app.verification.ocr import visual_rows
    words = [(335, 340, 16, "DATE"), (390, 340, 16, "OF"), (420, 340, 16, "BIRTH"), (600, 338, 22, "08-09-1992"),
             (335, 280, 16, "NAME"), (600, 278, 22, "Ananya"), (690, 279, 21, "Rao")]
    assert visual_rows(words).splitlines() == ["NAME Ananya Rao", "DATE OF BIRTH 08-09-1992"]


def test_names_dates_and_addresses_from_form_rows():
    from app.verification.fields import extract
    passport = extract("PASSPORT", "PASSPORT-STYLE SPECIMEN\nSURNAME RAO\nGIVEN NAME ANANYA\nDATE OF BIRTH 08-09-1992\nDATE OF EXPIRY 13-08-2034", 0.95)
    assert passport.fields["name"].value == "ANANYA RAO" and passport.fields["date_of_birth"].value == "1992-09-08"
    bill = extract("ADDRESS_PROOF", "ADDRESS PROOF-STYLE SPECIMEN\nACCOUNT HOLDER Ananya Rao\nSERVICE ADDRESS 24 Sample Lane, Madhapur, Hyderabad\n"
                                    "STATEMENT PERIOD 01-OCT-2026 TO 31-OCT-2026\nISSUE DATE 05-NOV-2026\nPOSTAL CODE 500081", 0.95)
    assert bill.fields["name"].value == "ANANYA RAO" and bill.fields["name"].method == "label"
    assert bill.fields["address"].value == "24 SAMPLE LANE, MADHAPUR, HYDERABAD 500081"
    assert bill.fields["issue_date"].value == "2026-11-05"
    licence = extract("DRIVING_LICENCE", "DRIVING LICENCE-STYLE SPECIMEN\nNAME Ananya Rao\nDATE OF BIRTH 08-09-1992\nVALID UNTIL 13-08-2034", 0.95)
    assert licence.fields["date_of_birth"].value == "1992-09-08" and licence.fields["expiry_date"].value == "2034-08-13"


def test_unlabelled_name_fallback_skips_document_wording():
    from app.verification.fields import extract
    pan = extract("PAN_CARD", "PAN-STYLE SPECIMEN\nSAMPLE / NOT VALID\nPAN PATTERN ABCDE1234F\nAnanya Rao\nFATHER'S NAME Ramesh Rao\n"
                              "DATE OF BIRTH 08-09-1992\nPORTRAIT PLACEHOLDER", 0.95)
    assert pan.fields["name"].value == "ANANYA RAO" and pan.fields["name"].method == "heuristic"
    assert pan.fields["name"].confidence < 0.5  # a guess stays flagged for the reviewer


@pytest.mark.skipif(__import__("app.verification.ocr", fromlist=["find_tesseract"]).find_tesseract(None) is None, reason="Tesseract OCR is not installed")
def test_two_column_card_is_read_by_rows():
    """A synthetic form card whose labels and values sit in separate columns, as many cards do."""
    from PIL import Image, ImageDraw
    from samples import _font
    from app.verification.fields import extract
    from app.verification.ocr import extract_text
    image = Image.new("RGB", (1200, 780), (240, 244, 252))
    draw = ImageDraw.Draw(image)
    draw.text((85, 85), "DRIVING LICENCE-STYLE SPECIMEN", fill=(20, 30, 60), font=_font(30))
    rows = [("LICENCE NUMBER", "TS-SAMPLE-000123"), ("NAME", "Ananya Rao"), ("DATE OF BIRTH", "08-09-1992"),
            ("DATE OF ISSUE", "14-08-2024"), ("VALID UNTIL", "13-08-2034")]
    for index, (label, value) in enumerate(rows):
        draw.text((335, 210 + index * 61), label, fill=(80, 80, 90), font=_font(16))
        draw.text((600, 206 + index * 61), value, fill=(10, 10, 10), font=_font(22))
    buffer = __import__("io").BytesIO()
    image.save(buffer, format="PNG")
    text = extract_text(buffer.getvalue(), "image/png", None)
    fields = extract("DRIVING_LICENCE", text.field_text, text.mean_confidence).fields
    assert fields["name"].value == "ANANYA RAO"
    assert fields["date_of_birth"].value == "1992-09-08" and fields["expiry_date"].value == "2034-08-13"
