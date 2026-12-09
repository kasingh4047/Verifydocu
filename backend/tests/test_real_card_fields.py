"""Field mapping for real Indian KYC card layouts, using SYNTHETIC specimens that copy the
layout and labelling of each real document (front/back, label variants, bilingual noise).
Names, numbers and addresses are made up; passing these does not measure accuracy on
genuine documents."""

import io

import pymupdf
import pytest
from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import DocumentVersion
from app.verification.checks import address_comparison
from app.verification.fields import _beside_front_card, extract
from app.verification.ocr import extract_text, find_tesseract
from samples import aadhaar_number, card_image, passport_mrz, text_pdf
from test_bank_portal import HEADERS, client, create_customer, create_request, login  # noqa: F401
from test_kyc_management import DETAILS, issue_link, kyc, portal_client, post, transition  # noqa: F401
from test_verification_engine import drain, start, submit, upload, verification

requires_tesseract = pytest.mark.skipif(find_tesseract(None) is None, reason="Tesseract OCR is not installed")
NUMBER = aadhaar_number("49731582640")

# Real-card layouts (synthetic values). "Janm Tithi", "Purush" stand in for the regional-script
# labels that English OCR turns into noise before the slash.
LAYOUTS = {
    "pan_new": ("PAN_CARD", "INCOME TAX DEPARTMENT GOVT. OF INDIA\nPermanent Account Number Card\nABCPR1234K\nName\nRAHUL KUMAR RAO\n"
                            "Father's Name\nSURESH KUMAR RAO\nDate of Birth\n14/08/1992\nSignature"),
    "pan_old": ("PAN_CARD", "INCOME TAX DEPARTMENT\nGOVT. OF INDIA\nRAHUL KUMAR RAO\nSURESH KUMAR RAO\n14/08/1992\nPermanent Account Number\nABCPR1234K"),
    "aadhaar_front": ("AADHAAR_CARD", f"Government of India\nRahul Kumar Rao\nJanm Tithi/DOB: 14/08/1992\nPurush/ MALE\n"
                                      f"{NUMBER[:4]} {NUMBER[4:8]} {NUMBER[8:]}\nVID : 9134 5678 9012 3456\nMera Aadhaar, Meri Pehchan"),
    "aadhaar_back": ("AADHAAR_CARD", "Unique Identification Authority of India\nAddress:\nS/O: Suresh Kumar Rao, 24 Lake View Lane,\n"
                                     "Madhapur, Hyderabad,\nTelangana - 500081\n1947\nhelp@uidai.gov.in www.uidai.gov.in"),
    "aadhaar_yob": ("AADHAAR_CARD", "Government of India\nRahul Kumar Rao\nYear of Birth : 1992\nMale\nXXXX XXXX 1234"),
    "passport_data": ("PASSPORT", "REPUBLIC OF INDIA\nType P Country Code IND Passport No. Z1234567\nSurname\nRAO\nGiven Name(s)\nRAHUL KUMAR\n"
                                  "Nationality INDIAN Sex M Date of Birth 14/08/1992\nPlace of Birth\nHYDERABAD\nPlace of Issue\nHYDERABAD\n"
                                  "Date of Issue 14/08/2024 Date of Expiry 13/08/2034\n"
                                  + "\n".join(passport_mrz(number="Z1234567", surname="RAO", given="RAHUL<KUMAR", dob="920814", expiry="340813"))),
    "passport_last": ("PASSPORT", "Name of Father / Legal Guardian\nSURESH KUMAR RAO\nName of Mother\nLATHA RAO\nName of Spouse\n\nAddress\n"
                                  "24 LAKE VIEW LANE, MADHAPUR\nHYDERABAD PIN:500081, TELANGANA, INDIA\n"
                                  "Old Passport No. with Date and Place of Issue\nFile No.\nHYD123456789012"),
    "licence": ("DRIVING_LICENCE", "Indian Union Driving Licence\nIssued by Government of Telangana\nTS09 20190012345\n"
                                   "Issue Date : 14-08-2019 Validity(NT) : 13-08-2039 Validity(TR) : 13-08-2022\nName : RAHUL KUMAR RAO\n"
                                   "Date of Birth : 14-08-1992 Blood Group : O+\nSon/Daughter/Wife of : SURESH KUMAR RAO\n"
                                   "Address : 24 LAKE VIEW LANE, MADHAPUR,\nHYDERABAD, TELANGANA 500081\nCOV: MCWG LMV"),
    "voter_front": ("VOTER_ID", "ELECTION COMMISSION OF INDIA\nIDENTITY CARD\nABC1234567\nElector's Name : Rahul Kumar Rao\n"
                                "Father's Name : Suresh Kumar Rao\nSex : Male\nAge as on 1.1.2008 : 16"),
    "voter_back": ("VOTER_ID", "Address : 24 Lake View Lane, Madhapur,\nHyderabad, Telangana 500081\nDate : 01/01/2010\n"
                               "Electoral Registration Officer"),
}


def fields(layout):
    category, text = LAYOUTS[layout]
    return {key: item.value for key, item in extract(category, text, 0.95).fields.items()}, extract(category, text, 0.95).fields


def test_pan_new_and_old_layouts():
    new, _ = fields("pan_new")
    assert new["name"] == "RAHUL KUMAR RAO" and new["father_name"] == "SURESH KUMAR RAO" and new["date_of_birth"] == "1992-08-14"
    assert new["id_number"] == "ABCPR1234K"
    old, raw = fields("pan_old")  # no labels: name, father's name, DOB in order under "GOVT. OF INDIA"
    assert old["name"] == "RAHUL KUMAR RAO" and old["father_name"] == "SURESH KUMAR RAO" and raw["name"].method == "layout"


def test_aadhaar_front_has_no_name_label_and_back_has_the_address():
    front, raw = fields("aadhaar_front")
    assert front["name"] == "RAHUL KUMAR RAO" and raw["name"].method == "layout"  # the line above the DOB
    assert front["date_of_birth"] == "1992-08-14" and front["gender"] == "MALE"
    assert front["id_number"] == f"XXXX XXXX {NUMBER[-4:]}" and front["vid"] == "XXXX XXXX XXXX 3456"  # never stored in full
    back, _ = fields("aadhaar_back")
    assert "name" not in back  # the back has no holder name; an address line must not be guessed as one
    assert back["father_name"] == "SURESH KUMAR RAO"
    assert back["address"] == "24 LAKE VIEW LANE, MADHAPUR, HYDERABAD, TELANGANA - 500081" and back["pincode"] == "500081"
    older, _ = fields("aadhaar_yob")
    assert older["year_of_birth"] == "1992" and older["name"] == "RAHUL KUMAR RAO"


def test_passport_data_page_and_last_page():
    data, _ = fields("passport_data")
    assert data["name"] == "RAHUL KUMAR RAO" and data["id_number"] == "Z1234567" and data["date_of_birth"] == "1992-08-14"
    assert data["expiry_date"] == "2034-08-13" and data["issue_date"] == "2024-08-14"
    assert data["place_of_birth"] == "HYDERABAD" and data["place_of_issue"] == "HYDERABAD" and data["nationality"] == "IND"
    last, _ = fields("passport_last")
    assert "name" not in last and "place_of_issue" not in last and "spouse_name" not in last
    assert last["father_name"] == "SURESH KUMAR RAO" and last["mother_name"] == "LATHA RAO" and last["file_number"] == "HYD123456789012"
    assert last["address"] == "24 LAKE VIEW LANE, MADHAPUR HYDERABAD 500081, TELANGANA, INDIA"


def test_driving_licence_smart_card():
    licence, _ = fields("licence")
    assert licence["id_number"] == "TS09 20190012345" and licence["name"] == "RAHUL KUMAR RAO" and licence["date_of_birth"] == "1992-08-14"
    assert licence["expiry_date"] == "2039-08-13" and licence["transport_validity"] == "2022-08-13"  # NT and TR kept apart
    assert licence["issue_date"] == "2019-08-14" and licence["vehicle_classes"] == "LMV, MCWG"
    assert licence["father_name"] == "SURESH KUMAR RAO" and licence["address"].endswith("TELANGANA 500081")


def test_voter_id_front_age_and_back_address():
    front, raw = fields("voter_front")
    assert front["name"] == "RAHUL KUMAR RAO" and front["father_name"] == "SURESH KUMAR RAO" and front["gender"] == "MALE"
    assert front["year_of_birth"] == "1992" and raw["year_of_birth"].method == "age"  # 2008 - 16, an estimate
    back, _ = fields("voter_back")
    assert "name" not in back and back["address"] == "24 LAKE VIEW LANE, MADHAPUR, HYDERABAD, TELANGANA 500081"


def test_age_derived_year_allows_one_year_either_way():
    from app.verification.checks import DocumentContext, check_dob_match
    from app.verification.rules import DEFAULT_RULES
    from app.verification.ocr import TextResult
    category, text = LAYOUTS["voter_front"]
    context = DocumentContext(category=category, content_type="application/pdf", data=b"", width=None, height=None, pages=[],
                              text=TextResult(text, "pdf-text", 1.0, 20), ocr_error=None, extraction=extract(category, text, 0.95),
                              rules=DEFAULT_RULES, declared={"date_of_birth": "1991-12-30"}, bank_record={})
    assert check_dob_match(context)[0].status == "PASSED"


def test_address_comparison():
    assert address_comparison("24 LAKE VIEW LANE, MADHAPUR, HYDERABAD, TELANGANA - 500081", "24, Lake View Lane, Madhapur, Hyderabad 500081")[0] == "PASSED"
    status, _, reason = address_comparison("24 LAKE VIEW LANE, MADHAPUR, HYDERABAD 500081", "24 Lake View Lane, Madhapur, Hyderabad 500032")
    assert status == "FAILED" and "PIN codes differ" in reason
    assert address_comparison("FLAT 9, OLD TOWN, PUNE 411001", "24 Lake View Lane, Madhapur, Hyderabad")[0] == "WARNING"


# --- front and back through the API -----------------------------------------------------------

AADHAAR_FRONT_LINES = ["Government of India", DETAILS["full_name"], "DOB: 17/05/1990", "MALE",
                       f"{NUMBER[:4]} {NUMBER[4:8]} {NUMBER[8:]}", "Aadhaar - SPECIMEN NOT VALID"]
AADHAAR_BACK_LINES = ["Unique Identification Authority of India", "Address:", "S/O: Suresh Kumar,", "12 Synthetic Road,", "Pune 411001"]


def _aadhaar(card):
    return next(item for item in card["documents"] if item["category"] == "AADHAAR_CARD")


@requires_tesseract
def test_front_only_aadhaar_suggests_the_back_and_the_back_is_combined(kyc):
    record, portal, _, _ = start(kyc, documents=("AADHAAR_CARD",))
    front = upload(portal, "AADHAAR_CARD", card_image(AADHAAR_FRONT_LINES, size=(1400, 900)), "aadhaar-front.png", "image/png")
    quality = _aadhaar(front)["current_version"]["quality"]
    assert any(item["code"] == "ADDRESS_ON_BACK" and item["severity"] == "WARNING" for item in quality["issues"])  # a tip, not a block
    assert front["quality_failed_documents"] == []

    back = portal.post("/api/portal/documents/AADHAAR_CARD/back", content=card_image(AADHAAR_BACK_LINES, size=(1400, 900)),
                       headers={**HEADERS, "Content-Type": "image/png", "X-File-Name": "aadhaar-back.png"})
    assert back.status_code == 201, back.text
    combined = _aadhaar(back.json())["current_version"]
    assert combined["page_count"] == 2 and combined["content_type"] == "application/pdf"
    assert combined["original_filename"] == "aadhaar-front (front and back).pdf"
    assert not any(item["code"] == "ADDRESS_ON_BACK" for item in combined["quality"]["issues"])
    assert any(item["code"] == "TYPE_CONFIRMED" for item in combined["quality"]["issues"])

    submit(portal)
    drain(kyc.app)
    login(kyc, "review-a")
    document = verification(kyc, record)["documents"][0]
    checks = {item["check_id"]: item for item in document["results"]}
    assert checks["matching.name_declared"]["status"] == "PASSED"
    assert checks["matching.address_declared"]["status"] == "PASSED"  # the address came from the back side
    comparison = {row["field"]: row for row in document["comparison"]}
    assert comparison["address"]["document_value"].endswith("PUNE 411001") and comparison["gender"]["document_value"] == "MALE"


@requires_tesseract
def test_back_side_rules(kyc):
    _, portal, _, _ = start(kyc, documents=("AADHAAR_CARD", "PAN_CARD"))
    send = lambda category, data: portal.post(f"/api/portal/documents/{category}/back", content=data,  # noqa: E731
                                              headers={**HEADERS, "Content-Type": "image/png", "X-File-Name": "back.png"})
    assert send("AADHAAR_CARD", card_image(AADHAAR_BACK_LINES)).status_code == 409  # no front yet
    upload(portal, "AADHAAR_CARD", card_image(AADHAAR_FRONT_LINES, size=(1400, 900)), "front.png", "image/png")
    blurry = send("AADHAAR_CARD", card_image(AADHAAR_BACK_LINES, size=(1400, 900), blur=4))
    assert blurry.status_code == 422 and blurry.json()["detail"].startswith("Back side: The document is too blurry")
    assert send("PAN_CARD", card_image(AADHAAR_BACK_LINES)).status_code == 422  # a PAN card has nothing on the back to read
    assert send("AADHAAR_CARD", card_image(AADHAAR_BACK_LINES, size=(1400, 900))).status_code == 201
    assert send("AADHAAR_CARD", card_image(AADHAAR_BACK_LINES, size=(1401, 900))).status_code == 409  # already two pages


def test_combined_pdf_keeps_both_sides_in_order():
    from app.file_inspection import combine_pages
    front, back = card_image(["FRONT SIDE"], size=(900, 600)), card_image(["BACK SIDE"], size=(900, 600))
    pdf = combine_pages([(front, "image/png"), (back, "image/png")])
    with pymupdf.open(stream=pdf, filetype="pdf") as document:
        assert document.page_count == 2 and len(document[0].get_images()) == 1


@requires_tesseract
def test_aadhaar_front_image_name_is_read_from_the_layout():
    image = card_image(["Government of India", "Rahul Kumar Rao", "DOB: 14/08/1992", "MALE",
                        f"{NUMBER[:4]} {NUMBER[4:8]} {NUMBER[8:]}", "SPECIMEN - NOT VALID"], size=(1400, 900))
    text = extract_text(image, "image/png", None)
    found = extract("AADHAAR_CARD", text.field_text, text.mean_confidence).fields
    assert found["name"].value == "RAHUL KUMAR RAO" and found["name"].method == "layout"
    assert found["date_of_birth"].value == "1992-08-14" and found["gender"].value == "MALE"


# --- look-alikes of published sample layouts (made-up values), read end to end with OCR -----------
# Layouts noted from public "sample" images: an old PAN with a two-column header and unlabelled
# name / father's name / DOB; a business PAN (entity name, date of incorporation); a passport
# data page with small bilingual labels above values in a grid; an Aadhaar front without a
# "Name" label and a back whose address runs from "S/O" to "State - PIN". No values were copied.

from samples import layout_image  # noqa: E402

MRZ1, MRZ2 = passport_mrz(number="Z1234567", surname="VARMA", given="ASHA<LATA", dob="900817", expiry="341231")

LOOKALIKES = {
    # Old PAN: header split over two columns on one row, unlabelled name / father / DOB, label above the number.
    "PAN old (personal)": ("PAN_CARD", layout_image([
        (40, 40, "Aaykar Vibhag", 30), (900, 40, "Bharat Sarkar", 30),
        (40, 90, "INCOME TAX DEPARTMENT", 30), (900, 90, "GOVT. OF INDIA", 30),
        (40, 200, "ASHA LATA VARMA", 34), (40, 270, "MOHAN LAL VARMA", 34), (40, 340, "17/08/1990", 34),
        (40, 410, "Permanent Account Number", 26), (40, 450, "ABCPV1234K", 38), (40, 560, "Signature", 24)], size=(1400, 640))),
    "PAN old (business)": ("PAN_CARD", layout_image([
        (40, 40, "INCOME TAX DEPARTMENT", 30), (900, 40, "GOVT. OF INDIA", 30),
        (40, 200, "GREEN LEAF TRADERS", 34), (40, 270, "16/04/2010", 34),
        (40, 340, "Permanent Account Number", 26), (40, 380, "ABCFG1234K", 38), (40, 500, "Signature", 24)], size=(1400, 600))),
    # Passport data page: small bilingual labels above values, several per row; MRZ at the bottom.
    "Passport data page": ("PASSPORT", layout_image([
        (300, 30, "Bharat Ganrajya  REPUBLIC OF INDIA", 34),
        (300, 100, "Prakar / Type", 18), (520, 100, "Kod / Country Code", 18), (900, 100, "Passport No.", 18),
        (300, 130, "P", 28), (560, 130, "IND", 28), (900, 130, "Z1234567", 32),
        (300, 180, "Upnam / Surname", 18), (300, 210, "VARMA", 28),
        (300, 260, "Diya Gaya Nam / Given Name(s)", 18), (300, 290, "ASHA LATA", 28),
        (300, 340, "Rashtriyata / Nationality", 18), (640, 340, "Ling / Sex", 18), (860, 340, "Janmtithi / Date of Birth", 18),
        (300, 370, "INDIAN", 28), (660, 370, "F", 28), (860, 370, "17/08/1990", 28),
        (300, 420, "Janm Sthan / Place of Birth", 18), (300, 450, "HYDERABAD", 28),
        (560, 500, "Jari Karne ka Sthan / Place of Issue", 18), (560, 530, "HYDERABAD", 28),
        (560, 580, "Date of Issue", 18), (900, 580, "Date of Expiry", 18),
        (560, 610, "01/01/2025", 28), (900, 610, "31/12/2034", 28),
        (60, 700, MRZ1, 30), (60, 750, MRZ2, 30)], size=(1600, 820))),
    # Aadhaar front: no Name label; regional line, English name, DOB, gender, number, VID.
    "Aadhaar front": ("AADHAAR_CARD", layout_image([
        (40, 40, "Bharat Sarkar", 26), (40, 80, "Government of India", 30),
        (380, 200, "Asha Lata Varma (regional script)", 26), (380, 250, "Asha Lata Varma", 32),
        (380, 310, "Janm Tarikh/DOB: 17/08/1990", 30), (380, 370, "Mahila/ FEMALE", 30),
        (380, 480, f"{NUMBER[:4]} {NUMBER[4:8]} {NUMBER[8:]}", 40), (380, 540, "VID : 9134 5678 9012 3456", 26)], size=(1400, 640))),
    # Aadhaar back: regional "Patta:" block, then "Address:" and the English address from S/O to "State - PIN".
    "Aadhaar back": ("AADHAAR_CARD", layout_image([
        (40, 40, "Unique Identification Authority of India", 30),
        (40, 120, "Patta: (regional script)", 24),
        (40, 200, "Address:", 28), (40, 245, "S/O: Mohan Lal Varma, 24 Lake View Lane,", 28),
        (40, 290, "opp City Park, Madhapur, Hyderabad,", 28), (40, 335, "Telangana - 500081", 28),
        (40, 460, f"{NUMBER[:4]} {NUMBER[4:8]} {NUMBER[8:]}", 36), (40, 520, "VID : 9134 5678 9012 3456", 24)], size=(1400, 600))),
}



def _read(name):
    category, image = LOOKALIKES[name]
    text = extract_text(image, "image/png", None)
    return {key: item.value for key, item in extract(category, text.field_text, text.mean_confidence).fields.items()}


@requires_tesseract
def test_lookalike_old_pan_personal_and_business():
    personal = _read("PAN old (personal)")
    assert personal["name"] == "ASHA LATA VARMA" and personal["father_name"] == "MOHAN LAL VARMA"
    assert personal["date_of_birth"] == "1990-08-17" and personal["id_number"] == "ABCPV1234K"
    business = _read("PAN old (business)")
    assert business["name"] == "GREEN LEAF TRADERS" and business["date_of_incorporation"] == "2010-04-16"
    assert "date_of_birth" not in business and "father_name" not in business  # not a person


@requires_tesseract
def test_lookalike_passport_grid_and_ocr_corrected_number():
    passport = _read("Passport data page")
    assert passport["id_number"] == "Z1234567"  # OCR reads Z as 2; corrected only because the check digit then agrees
    assert passport["name"] == "ASHA LATA VARMA" and passport["gender"] == "FEMALE" and passport["date_of_birth"] == "1990-08-17"
    assert passport["issue_date"] == "2025-01-01" and passport["expiry_date"] == "2034-12-31"  # grid columns kept apart
    assert passport["place_of_birth"] == "HYDERABAD" and passport["place_of_issue"] == "HYDERABAD"


@requires_tesseract
def test_lookalike_aadhaar_front_and_back():
    front = _read("Aadhaar front")
    assert front["name"] == "ASHA LATA VARMA" and front["date_of_birth"] == "1990-08-17" and front["gender"] == "FEMALE"
    assert front["id_number"].startswith("XXXX XXXX") and front["vid"].startswith("XXXX XXXX XXXX")
    back = _read("Aadhaar back")
    assert back["address"] == "24 LAKE VIEW LANE, OPP CITY PARK, MADHAPUR, HYDERABAD, TELANGANA - 500081"
    assert back["father_name"] == "MOHAN LAL VARMA" and back["pincode"] == "500081"


def test_mrz_number_correction_needs_the_check_digit():
    from app.verification.fields import parse_mrz
    line1, line2 = passport_mrz(number="Z1234567", surname="VARMA", given="ASHA")
    assert parse_mrz(line1 + "\n2" + line2[1:])["number"] == "Z1234567"  # 2 -> Z restores a valid check digit
    bad = "2" + line2[1:9] + str((int(line2[9]) + 1) % 10) + line2[10:]
    assert parse_mrz(line1 + "\n" + bad)["checks"]["number"] is False  # no correction makes it pass: left as read


@requires_tesseract
def test_coloured_card_photographed_on_a_white_scanner_page():
    """Phone scanner apps save the card photo on a large white page. A single global threshold turned
    the whole mid-tone card dark and OCR found only the app's footer; the poor read is now retried
    cropped to the content with local thresholds."""
    import numpy as np
    from PIL import ImageDraw, ImageFilter
    from samples import _font
    width, height = 2048, 1320
    x = np.linspace(0, 1, width)[None, :, None]
    card = Image.fromarray(np.clip((1 - x) * np.array([232, 214, 236]) + x * np.array([120, 200, 238]), 0, 255)
                           .astype("uint8").repeat(height, axis=0), "RGB")
    draw = ImageDraw.Draw(card)
    for (left, top, text, size) in ((40, 230, "INCOME TAX DEPARTMENT", 70), (1350, 230, "GOVT. OF INDIA", 70),
                                    (100, 380, "KAVYA NAIR MENON", 58), (100, 560, "NAIR GOPAL MENON", 58),
                                    (100, 750, "21/03/1988", 58), (100, 840, "Permanent Account Number", 44),
                                    (100, 920, "ABCPM4321K", 64), (100, 1230, "Signature", 44)):
        draw.text((left, top), text, fill=(15, 15, 20), font=_font(size))
    page = Image.new("RGB", (2048, 2898), (255, 255, 255))
    page.paste(card.filter(ImageFilter.GaussianBlur(0.6)), (0, 790))
    ImageDraw.Draw(page).text((1420, 2830), "Scanned by DemoScanner", fill=(0, 0, 0), font=_font(44))
    buffer = io.BytesIO()
    page.save(buffer, format="JPEG", quality=92)
    text = extract_text(buffer.getvalue(), "image/jpeg", None)
    found = {key: item.value for key, item in extract("PAN_CARD", text.field_text, text.mean_confidence).fields.items()}
    assert found["id_number"] == "ABCPM4321K" and found["name"] == "KAVYA NAIR MENON"
    assert found["father_name"] == "NAIR GOPAL MENON" and found["date_of_birth"] == "1988-03-21"


def test_bill_address_spans_lines_and_ocr_o_in_month_dates():
    bill = ("SYNTHETIC ELECTRICITY BOARD\nElectricity Bill\nConsumer Name : Aarav Kumar Mehta\nConsumer No : 1002345678\n"
            "Service Address : 14 Rose Garden Road,\nKothrud, Pune,\nMaharashtra - 411038\n"
            "Billing Period : 01-OCT-2026 TO 31-OCT-2026\nBill Date : O5-NOV-2026\nAmount Due: Rs 1,245.00")
    found = {key: item.value for key, item in extract("ADDRESS_PROOF", bill, 0.95).fields.items()}
    assert found["name"] == "AARAV KUMAR MEHTA"
    assert found["address"] == "14 ROSE GARDEN ROAD, KOTHRUD, PUNE, MAHARASHTRA - 411038"
    assert found["issue_date"] == "2026-11-05"  # "O5" read by OCR for "05"


def test_licence_rto_code_ocr_correction_is_limited():
    corrected = extract("DRIVING_LICENCE", "Indian Union Driving Licence\nTNO9 20151234568\nName : Diya Iyer", 0.95).fields["id_number"]
    assert corrected.value == "TN09 20151234568" and corrected.confidence < 0.85 * 0.95  # corrected, so less certain
    garbled = extract("DRIVING_LICENCE", "Indian Union Driving Licence\nTNOS9 20151234568\nName : Diya Iyer", 0.95).fields
    assert "id_number" not in garbled  # an extra character is not guessed away


def test_diagnostic_masks_every_value():
    from app.verification.diagnose import mask
    assert mask("ABCPV1234K") == "A********K"
    assert mask("RAHUL KUMAR RAO") == "R**** ***** **O"
    assert mask("1990-08-17") == "1***-**-*7"


# --- patterns observed on real cards (reproduced with synthetic values) --------------------------

def test_dob_label_misread_by_ocr_and_glued_to_the_regional_label():
    text = "Government of India\nRahul Kumar Rao\nTRALDOS: 14/08/1992\nPurush/ MALE\nXXXX XXXX 1234"
    fields = extract("AADHAAR_CARD", text, 0.9).fields
    assert fields["date_of_birth"].value == "1992-08-14" and fields["name"].value == "RAHUL KUMAR RAO"
    assert "date_of_birth" not in extract("AADHAAR_CARD", "Government of India\nRahul Kumar Rao\nDOS Mumbai office", 0.9).fields


def test_e_aadhaar_letter_columns_use_the_reading_order():
    # Visual rows merge the letter's two columns (card front | card back); OCR's reading order keeps them apart.
    rows = ("Government of India\nTo\nRahul Kumar Rao\nS/O Suresh Rao 14 Lake Road Pune - 411037\n"
            "Rahul Kumar Rao Address: 14 Lake Road,\nTRALDOS: 14/08/1992 Pune - 411037\nMALE 9876 5432 1012")
    order = ("Government of India\nTo\nRahul Kumar Rao\nS/O Suresh Rao\n14 Lake Road\nPune - 411037\n"
             "Rahul Kumar Rao\nTRALDOS: 14/08/1992\nMALE\nAddress:\nS/O Suresh Rao, 14 Lake Road,\nPune - 411037")
    fields = extract("AADHAAR_CARD", rows, 0.9, alternative_text=order).fields
    assert fields["name"].value == "RAHUL KUMAR RAO" and fields["date_of_birth"].value == "1992-08-14"


@pytest.mark.parametrize("regional", ["", "ILILI LI LIL"])
def test_e_aadhaar_letter_name_skips_the_information_column_and_regional_script_noise(regional):
    # English OCR drops (or garbles) the regional-script name, so the line after "To" is the
    # right-hand INFORMATION column; the front card's name row is merged with the back's address.
    order = ("Unique Identification Authority of India\nGovernment of India\nEnrolment No.: 2006/12739/15025\nTo\n"
             + (f"{regional}\n" if regional else "") +
             "INFORMATION\nAadhaar is a proof of identity, not of citizenship.\nAnanya Suresh Kulkarni\n"
             "S/O Suresh Mohan Kulkarni\n17 Shanti Nagar\nPune\nMaharashtra - 411014\n"
             "Government of India Unique Identification Authority of India\n"
             "Ananya Suresh Kulkarni S/O Suresh Mohan Kulkarni, 17 Shanti Nagar,\n"
             "Janm Tarikh/DOB: 07/02/1994 Kharadi, Pune,\nMahila/ FEMALE Maharashtra - 411014")
    fields = extract("AADHAAR_CARD", order, 0.9, alternative_text=order).fields
    assert fields["name"].value == "ANANYA SURESH KULKARNI" and fields["date_of_birth"].value == "1994-02-07"


def test_e_aadhaar_letter_address_shares_rows_with_the_front_card():
    # Card front | card back side by side: the address continues to the right of the DOB and gender
    # entries, and the first address row starts with the front card's name.
    text = ("Government of India Unique Identification Authority of India\n- - = 7a - Address:\n"
            "Sneha Rajesh Patil $/O Rajesh Vasant Patil, Flat 12 Sai Krupa Residency\n"
            "Janm Tarikh/DOB: 22/08/1995 Kothrud, Pune,\nMahila/ FEMALE Maharashtra - 411038\n5473 1582 6406 5473 1582 6406")
    fields = extract("AADHAAR_CARD", text, 0.9).fields
    assert fields["address"].value == "FLAT 12 SAI KRUPA RESIDENCY KOTHRUD, PUNE MAHARASHTRA - 411038"
    assert address_comparison(fields["address"].value, "Flat 12 Sai Krupa Residency, Kothrud, Pune, Maharashtra - 411038")[0] == "PASSED"
    # Only address-like text (a comma or a PIN) is taken from beside a DOB: "BG : B+" is not an address.
    assert _beside_front_card("DOB : 07-02-1994 BG : B+") is None
    assert _beside_front_card("Purush/ MALE Pune - 411014") == "Pune - 411014"


def test_passport_grid_label_with_spaces_lost_still_counts_as_a_column():
    # OCR read "Date of Issue" as "Dateofissue": the expiry must still take the second date, not the issue date.
    # The MRZ has a stray OCR character, so its check digits fail and its nationality is not used.
    text = ("REPUBLIC OF INDIA\nType / Country Code / Passport No.\nP IND K7351846\nSurname\nJOSHI\nGiven Name(s)\nISHAAN VIKRAM\n"
            "Nationality Sex / Date of Birth\nINDIAN M 18/06/1990\n"
            "ITIIlILIR AL Com /Dateofissue IIIT III II LIX / Date of Expiry\n10/10/2024 09/10/2034\n"
            "P<INDJOSHI<<ISHAAN<VIKRAM<<<<<<<<<<<<<<<<<<<\nK7351846<61IND9006186M3410093<<<<<<<<<<<<<<04")
    fields = extract("PASSPORT", text, 0.9).fields
    assert fields["expiry_date"].value == "2034-10-09" and fields["date_of_birth"].value == "1990-06-18"
    assert "nationality" not in fields or fields["nationality"].value.isalpha()


def test_passport_dob_from_the_nationality_sex_dob_row_when_labels_are_lost():
    text = "REPUBLIC OF INDIA\nP IND Z1234567\nGiven Name(s)\nRAHUL KUMAR\nxxxx / Nationality\nINDIAN M 14/08/1992\nHYDERABAD"
    fields = extract("PASSPORT", text, 0.9).fields
    assert fields["date_of_birth"].value == "1992-08-14" and fields["date_of_birth"].method == "layout"


def test_name_match_tolerates_a_missing_part_with_a_small_ocr_slip_as_a_warning():
    from app.verification.checks import name_similarity
    assert name_similarity("SITA MAHA LAKSHML", "Sita Maha Lakshmi Ramadugula") == 0.85  # warning: reviewer compares
    assert name_similarity("RAHUL KUMAR", "Rahul Kumar Rao") == 0.92  # missing part, exact words: pass
    assert name_similarity("ASHA RAO", "Asha Lata Varma") < 0.75  # a different surname is still a mismatch


def test_brightest_channel_whitens_a_coloured_card_background():
    from app.verification.ocr import page_images
    card = Image.new("RGB", (900, 600), (120, 200, 238))  # light blue laminate
    from PIL import ImageDraw
    ImageDraw.Draw(card).text((50, 50), "SAMPLE TEXT", fill=(10, 10, 10))
    buffer = io.BytesIO()
    card.save(buffer, format="PNG")
    luma, bright = page_images(buffer.getvalue(), "image/png")[0], page_images(buffer.getvalue(), "image/png", channel="max")[0]
    assert bright[300, 450] > luma[300, 450] + 30  # background much lighter
    assert bright[55:65, 50:120].min() < 40  # black print stays black
