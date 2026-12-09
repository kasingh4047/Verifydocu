"""Upload quality gate: blurry or unreadable documents are caught at upload, explained to the
customer, must be replaced, and never reach the bank's review queue."""

import io

import numpy as np
import pytest
from PIL import Image
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models import AuditEvent, DocumentVersion, KycRequest, VerificationJob
from app.verification.ocr import find_tesseract
from app.verification.quality import assess
from app.verification.rules import DEFAULT_RULES
from samples import card_image, jpeg, png, readable_card, text_pdf
from test_bank_portal import HEADERS, client, create_customer, create_request, login  # noqa: F401
from test_kyc_management import DETAILS, issue_link, kyc, portal_client, post, transition  # noqa: F401
from test_verification_engine import NAME, PAN_LINES, drain, start, submit, upload, verification

requires_tesseract = pytest.mark.skipif(find_tesseract(None) is None, reason="Tesseract OCR is not installed")


def _png(image: Image.Image) -> bytes:
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def quality_of(data, content_type="image/png"):
    width = height = None
    if content_type != "application/pdf":
        width, height = Image.open(io.BytesIO(data)).size
    return assess(data, content_type, width, height, DEFAULT_RULES, None)


def codes(report):
    return [item["code"] for item in report.issues]


# --- unit: the gate itself ------------------------------------------------------------------

def test_clear_documents_pass_and_digital_pdfs_need_no_image_checks():
    assert quality_of(card_image(PAN_LINES)).status != "FAILED"
    assert quality_of(card_image(PAN_LINES, fmt="JPEG"), "image/jpeg").status != "FAILED"
    assert quality_of(card_image(PAN_LINES, rotate=90)).status != "FAILED"  # rotation is corrected, not rejected
    digital = quality_of(text_pdf(PAN_LINES), "application/pdf")
    assert digital.status == "PASSED" and digital.issues == [] and digital.readability_assessed


@pytest.mark.parametrize("data, expected", [
    (card_image(PAN_LINES, blur=6), "BLURRY"),  # illegible; a slightly blurred but readable photo is accepted
    (card_image(PAN_LINES, blur=4), "BLURRY"),
    (png(), "BLANK"),
    (card_image(PAN_LINES, size=(420, 270), font_size=6), "TOO_SMALL"),  # too small to read; a small readable card passes
    (_png(Image.fromarray((np.array(Image.open(io.BytesIO(card_image(PAN_LINES))).convert("L")) * 0.15).astype("uint8"))), "TOO_DARK"),
])
def test_unusable_images_fail_with_a_customer_friendly_reason(data, expected):
    report = quality_of(data)
    assert report.status == "FAILED" and codes(report)[0] == expected
    message = report.issues[0]["message"]
    assert len(message) > 40 and "upload" in message.lower()  # says what is wrong and what to do
    assert "sharpness" not in message.lower() and "laplacian" not in message.lower()  # no internal scores


@requires_tesseract
def test_sharp_images_without_readable_text_fail_as_unreadable():
    noise = Image.fromarray((np.random.default_rng(7).random((900, 1400)) * 255).astype("uint8"))
    report = quality_of(_png(noise))
    assert report.status == "FAILED" and codes(report) == ["UNREADABLE"] and report.readability_assessed


def test_without_ocr_readability_is_reported_as_not_assessed(monkeypatch):
    from app.verification import quality
    from app.verification.ocr import OcrUnavailable

    def unavailable(*args, **kwargs):
        raise OcrUnavailable("Tesseract OCR is not installed")
    monkeypatch.setattr(quality, "extract_text", unavailable)
    report = quality_of(card_image(PAN_LINES))
    assert report.status != "FAILED" and not report.readability_assessed
    assert "READABILITY_NOT_ASSESSED" in [item["code"] for item in report.stored_issues()]


# --- end to end: customer to bank ------------------------------------------------------------

def _queue_references(kyc, view="all"):
    return [item["reference"] for item in kyc.get("/api/review-queue", params={"view": view, "page_size": 100}).json()["items"]]


def test_blurry_upload_is_explained_blocks_submission_and_can_be_replaced(kyc):
    record, portal, _, _ = start(kyc)

    # 1. Upload a blurry PAN: accepted as a file, but the quality check fails immediately.
    application = upload(portal, "PAN_CARD", card_image(PAN_LINES, blur=6), "pan-blurry.png", "image/png")  # too blurry to read
    pan = application["documents"][0]
    quality = pan["current_version"]["quality"]
    assert quality["status"] == "FAILED" and quality["issues"][0]["code"] == "BLURRY"
    assert "too blurry" in quality["issues"][0]["message"] and quality["checked_at"]
    assert application["quality_failed_documents"] == ["PAN_CARD"] and application["missing_documents"] == ["PAN_CARD"]
    assert pan["can_replace"] is True

    # 2. Submission is refused with an explanation; nothing reaches the bank.
    version = portal.get("/api/portal/application").json()["details"]["version"]
    refused = portal.post("/api/portal/application/submit", json={"consent": True, "version": version}, headers=HEADERS)
    assert refused.status_code == 409 and "PAN Card" in refused.json()["detail"] and "quality check" in refused.json()["detail"]
    login(kyc, "admin-a")
    assert kyc.get(f"/api/kyc-requests/{record['id']}").json()["status"] == "AWAITING_DOCUMENTS"
    assert record["reference"] not in _queue_references(kyc)
    with Session(kyc.app.state.engine) as db:
        assert db.scalar(select(VerificationJob).where(VerificationJob.request_id == record["id"])) is None
        blocked = db.scalars(select(AuditEvent).where(AuditEvent.action == "SUBMISSION_BLOCKED")).one()
        assert blocked.actor_type == "CUSTOMER" and blocked.details == {"reason": "quality_check_failed", "documents": ["PAN_CARD"]}
        uploaded = db.scalars(select(AuditEvent).where(AuditEvent.action == "DOCUMENT_UPLOADED")).one()
        assert uploaded.details["quality"] == "FAILED" and uploaded.details["quality_issues"] == ["BLURRY"]

    # Bank staff see why the document is not ready, too.
    staff_view = kyc.get(f"/api/kyc-requests/{record['id']}/documents").json()[0]
    assert staff_view["current_version"]["quality"]["status"] == "FAILED"

    # 3. Replace it with a clear scan: re-checked at upload, and the unusable copy is deleted.
    files_before = list(kyc.app.state.document_store.root.rglob("*.bin"))
    application = upload(portal, "PAN_CARD", card_image(PAN_LINES), "pan-clear.png", "image/png")
    pan = application["documents"][0]
    assert pan["current_version"]["quality"]["status"] in ("PASSED", "WARNING")
    assert application["quality_failed_documents"] == [] and application["missing_documents"] == []
    assert len(list(kyc.app.state.document_store.root.rglob("*.bin"))) == len(files_before)  # old file removed, new one stored
    with Session(kyc.app.state.engine) as db:
        versions = db.scalars(select(DocumentVersion).order_by(DocumentVersion.version_number)).all()
        assert versions[0].deleted_at is not None and versions[0].storage_key is None and versions[1].deleted_at is None
        deleted = db.scalars(select(AuditEvent).where(AuditEvent.action == "DOCUMENT_DELETED")).one()
        assert deleted.details["reason"] == "replaced_after_quality_failure" and deleted.actor_type == "CUSTOMER"

    # 4. Now the customer can submit, and the request reaches the review queue after checks.
    submitted = submit(portal)
    assert submitted["status"] == "VERIFICATION_IN_PROGRESS"
    drain(kyc.app)
    login(kyc, "review-a")
    assert kyc.get(f"/api/kyc-requests/{record['id']}").json()["status"] == "PENDING_REVIEW"
    assert record["reference"] in _queue_references(kyc, "mine")
    checks = {item["check_id"]: item for item in verification(kyc, record)["documents"][0]["results"]}
    assert checks["quality.sharpness"]["status"] == "PASSED"


def test_uploads_from_before_the_gate_are_checked_at_submission(kyc):
    record, portal, _, _ = start(kyc)
    upload(portal, "PAN_CARD", card_image(PAN_LINES, blur=3), "pan.png", "image/png")
    with Session(kyc.app.state.engine) as db:  # simulate a version stored before revision 0009
        db.execute(update(DocumentVersion).values(quality_status=None, quality_issues=None, quality_checked_at=None))
        db.commit()
    application = portal.get("/api/portal/application").json()
    assert application["quality_failed_documents"] == [] and application["documents"][0]["current_version"]["quality"]["status"] is None

    version = application["details"]["version"]
    refused = portal.post("/api/portal/application/submit", json={"consent": True, "version": version}, headers=HEADERS)
    assert refused.status_code == 409
    application = portal.get("/api/portal/application").json()
    assert application["quality_failed_documents"] == ["PAN_CARD"]
    assert application["documents"][0]["current_version"]["quality"]["issues"][0]["code"] == "BLURRY"
    with Session(kyc.app.state.engine) as db:
        assessed = db.scalars(select(AuditEvent).where(AuditEvent.action == "DOCUMENT_QUALITY_ASSESSED")).one()
        assert assessed.actor_type == "SYSTEM" and assessed.details["quality"] == "FAILED"


def test_every_mandatory_document_must_pass(kyc):
    record, portal, _, _ = start(kyc, documents=("PAN_CARD", "PASSPORT"))
    upload(portal, "PAN_CARD", card_image(PAN_LINES), "pan.png", "image/png")
    upload(portal, "PASSPORT", jpeg(label="blank passport"), "passport.jpg", "image/jpeg")
    application = portal.get("/api/portal/application").json()
    assert application["quality_failed_documents"] == ["PASSPORT"]
    version = application["details"]["version"]
    refused = portal.post("/api/portal/application/submit", json={"consent": True, "version": version}, headers=HEADERS)
    assert refused.status_code == 409 and "Passport" in refused.json()["detail"] and "PAN" not in refused.json()["detail"]
    upload(portal, "PASSPORT", text_pdf(["REPUBLIC OF INDIA", "PASSPORT", f"Name: {NAME}", "Synthetic specimen for tests"]),
           "passport.pdf", "application/pdf")
    assert submit(portal)["status"] == "VERIFICATION_IN_PROGRESS"


def test_staff_uploads_go_through_the_same_gate(kyc):
    login(kyc, "admin-a")
    record = create_request(kyc, create_customer(kyc)["id"], ["PAN_CARD"])
    response = kyc.post(f"/api/kyc-requests/{record['id']}/documents/PAN_CARD", content=png(), headers={
        **HEADERS, "Content-Type": "image/png", "X-File-Name": "scan.png"})
    assert response.status_code == 201
    assert response.json()["current_version"]["quality"]["status"] == "FAILED"
    assert response.json()["current_version"]["quality"]["issues"][0]["code"] == "BLANK"


def test_review_queue_contains_only_submitted_requests(kyc):
    waiting, _, _, _ = start(kyc, mobile="9876500011")                  # link issued, nothing submitted
    login(kyc, "admin-a")
    draft = create_request(kyc, create_customer(kyc, mobile="9876500012")["id"])
    post(kyc, f"/api/kyc-requests/{draft['id']}/priority", {"priority": "URGENT", "version": draft["version"]})
    submitted, portal, _, _ = start(kyc, mobile="9876500013")
    upload(portal, "PAN_CARD", text_pdf(PAN_LINES), "pan.pdf", "application/pdf")
    submit(portal)
    drain(kyc.app)

    login(kyc, "admin-a")
    for view in ("all", "high_priority", "unassigned"):
        assert waiting["reference"] not in _queue_references(kyc, view) and draft["reference"] not in _queue_references(kyc, view)
    assert _queue_references(kyc, "all") == [submitted["reference"]]
    login(kyc, "review-a")
    assert _queue_references(kyc, "mine") == [submitted["reference"]]  # assigned but unsubmitted requests are not review work

    # Sent back for correction: leaves the queue until the customer resubmits, then shows as resubmitted.
    current = kyc.get(f"/api/kyc-requests/{submitted['id']}").json()
    corrected = post(kyc, f"/api/kyc-requests/{submitted['id']}/decision",
                     {"decision": "CORRECTION_REQUIRED", "reason": "Please upload a clearer PAN card.", "version": current["version"]})
    assert corrected.status_code == 200
    assert _queue_references(kyc, "all") == [] and _queue_references(kyc, "correction") == []
    upload(portal, "PAN_CARD", card_image(PAN_LINES), "pan-clear.png", "image/png")
    submit(portal)
    drain(kyc.app)
    login(kyc, "review-a")
    assert _queue_references(kyc, "correction") == [submitted["reference"]]
    with Session(kyc.app.state.engine) as db:
        assert db.get(KycRequest, submitted["id"]).status == "PENDING_REVIEW"


def test_the_same_file_can_be_retried_after_a_failed_check(kyc):
    _, portal, _, _ = start(kyc)
    blurry = card_image(PAN_LINES, blur=3)
    first = upload(portal, "PAN_CARD", blurry, "pan.png", "image/png")
    assert first["quality_failed_documents"] == ["PAN_CARD"]
    retried = portal.post("/api/portal/documents/PAN_CARD", content=blurry,
                          headers={**HEADERS, "Content-Type": "image/png", "X-File-Name": "pan.png"})
    assert retried.status_code == 201  # not "already uploaded": the failed copy is replaced (and deleted)
    with Session(kyc.app.state.engine) as db:
        versions = db.scalars(select(DocumentVersion).order_by(DocumentVersion.version_number)).all()
        assert versions[0].deleted_at is not None and versions[1].deleted_at is None
    # A file that passed is still refused as a duplicate.
    clear = text_pdf(PAN_LINES)  # text_pdf output differs per call; reuse the same bytes
    upload(portal, "PAN_CARD", clear, "pan.pdf", "application/pdf")
    again = portal.post("/api/portal/documents/PAN_CARD", content=clear,
                        headers={**HEADERS, "Content-Type": "application/pdf", "X-File-Name": "pan.pdf"})
    assert again.status_code == 409
