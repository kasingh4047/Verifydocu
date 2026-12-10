import sqlite3
from datetime import timedelta
from urllib.parse import quote

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AuditEvent, DocumentExtraction, VerificationJob, VerificationResult
from app.models.kyc import utcnow
from app.verification import jobs
from app.verification.ocr import find_tesseract
from samples import aadhaar_number, card_image, text_pdf
from test_bank_portal import HEADERS, client, create_customer, create_request, login  # noqa: F401
from test_kyc_management import DETAILS, issue_link, kyc, portal_client, post, transition, turn_off_auto_assignment  # noqa: F401

requires_tesseract = pytest.mark.skipif(find_tesseract(None) is None, reason="Tesseract OCR is not installed")
NAME = DETAILS["full_name"]  # "Synthetic Person"
PAN_LINES = ["INCOME TAX DEPARTMENT", "GOVT. OF INDIA", "Permanent Account Number", "ABCPK1234E", f"Name: {NAME}", "DOB: 17/05/1990"]


def drain(app):
    return jobs.run_pending(app.state.engine, app.state.document_store, app.state.settings.tesseract_cmd)


def upload(portal, category, data, name, content_type):
    response = portal.post(f"/api/portal/documents/{category}", content=data,
                           headers={**HEADERS, "Content-Type": content_type, "X-File-Name": quote(name)})
    assert response.status_code == 201, response.text
    return response.json()


def start(kyc, documents=("PAN_CARD",), reviewer="review-a", customer=None, mobile="9876543210", auto_assign=False):  # noqa: F811
    """With ``reviewer=None`` the request stays unassigned unless ``auto_assign`` is set."""
    login(kyc, "admin-a")
    if not reviewer and not auto_assign:
        turn_off_auto_assignment(kyc)
    customer = customer or create_customer(kyc, mobile=mobile)
    record = create_request(kyc, customer["id"], list(documents))
    if reviewer:
        record = post(kyc, f"/api/kyc-requests/{record['id']}/assign", {"reviewer_id": reviewer, "version": record["version"]}).json()
    link = issue_link(kyc, record)
    portal = portal_client(kyc.app, link["token"])
    details = portal.put("/api/portal/application/details", json=DETAILS, headers=HEADERS).json()["details"]
    return record, portal, details, customer


def submit(portal):
    version = portal.get("/api/portal/application").json()["details"]["version"]
    response = portal.post("/api/portal/application/submit", json={"consent": True, "version": version}, headers=HEADERS)
    assert response.status_code == 200, response.text
    return response.json()


def verification(kyc, record):
    response = kyc.get(f"/api/kyc-requests/{record['id']}/verification")
    assert response.status_code == 200, response.text
    return response.json()


def test_submission_queues_jobs_processes_in_background_and_routes_to_review(kyc):
    record, portal, _, _ = start(kyc)
    upload(portal, "PAN_CARD", text_pdf(PAN_LINES), "pan.pdf", "application/pdf")
    submitted = submit(portal)
    assert submitted["status"] == "VERIFICATION_IN_PROGRESS"  # returned immediately; no OCR in the request
    login(kyc, "review-a")
    queued = verification(kyc, record)
    assert queued["state"] == "QUEUED" and queued["documents"][0]["job"]["status"] == "QUEUED"

    assert drain(kyc.app) == 1
    result = verification(kyc, record)
    assert result["state"] == "COMPLETED"
    document = result["documents"][0]
    checks = {item["check_id"]: item for item in document["results"]}
    assert checks["extraction.ocr"]["status"] == "PASSED" and "pdf-text" in checks["extraction.ocr"]["extracted_value"]
    assert checks["quality.sharpness"]["status"] == "NOT_APPLICABLE"  # digital PDF
    assert checks["validation.id_format"]["status"] == "PASSED" and checks["validation.id_format"]["extracted_value"] == "ABCPK1234E"
    assert checks["matching.name_declared"]["status"] == "PASSED"
    assert checks["matching.dob_declared"]["status"] == "PASSED"
    assert checks["matching.name_bank"]["status"] == "PASSED"
    for item in document["results"]:
        assert set(item) >= {"check_id", "check_name", "status", "confidence", "extracted_value", "expected_value", "mismatch", "failure_reason", "processed_at", "document_id"}
    rows = {row["field"]: row for row in document["comparison"]}
    assert rows["name"]["document_value"] == NAME.upper() and rows["name"]["declared_value"] == NAME and rows["name"]["status"] == "PASSED"
    assert {item["check_id"] for item in result["request_checks"]} == {"duplicates.customer", "duplicates.request", "biometric.face_match"}
    assert result["face_verification"]["enabled"] is False

    request = kyc.get(f"/api/kyc-requests/{record['id']}").json()
    assert request["status"] == "PENDING_REVIEW"  # routed to a human
    assert document["document_status"] == "PROCESSED"
    actions = [(event["action"], event["actor_type"]) for event in kyc.get(f"/api/kyc-requests/{record['id']}/history").json()]
    assert ("STATUS_CHANGED", "SYSTEM") in actions
    with Session(kyc.app.state.engine) as db:
        system_moves = db.scalars(select(AuditEvent.to_status).where(AuditEvent.actor_type == "SYSTEM", AuditEvent.to_status.is_not(None))).all()
        assert set(system_moves) <= {"VERIFICATION_IN_PROGRESS", "PENDING_REVIEW"}  # automation never decides


def test_engine_never_approves_even_when_everything_passes_and_waits_for_reviewer(kyc):
    record, portal, _, _ = start(kyc, reviewer=None)
    upload(portal, "PAN_CARD", text_pdf(PAN_LINES), "pan.pdf", "application/pdf")
    submit(portal)
    drain(kyc.app)
    login(kyc, "admin-a")
    current = kyc.get(f"/api/kyc-requests/{record['id']}").json()
    assert current["status"] == "VERIFICATION_IN_PROGRESS"  # no reviewer: stays until staff assigns one
    assert "APPROVED" not in current["allowed_transitions"]
    current = post(kyc, f"/api/kyc-requests/{record['id']}/assign", {"reviewer_id": "review-a", "version": current["version"]}).json()
    # Assigning the reviewer routes the finished request to review (previously a manual step);
    # it still waits for the reviewer's decision.
    assert current["status"] == "PENDING_REVIEW"
    assert current["status"] not in ("APPROVED", "REJECTED")


def test_mismatches_failures_and_document_status(kyc):
    record, portal, _, _ = start(kyc)
    wrong = ["INCOME TAX DEPARTMENT", "ABCPK1234E", "Name: Vikram Unrelated", "DOB: 01/01/1970"]
    upload(portal, "PAN_CARD", text_pdf(wrong), "pan.pdf", "application/pdf")
    submit(portal)
    drain(kyc.app)
    login(kyc, "review-a")
    document = verification(kyc, record)["documents"][0]
    checks = {item["check_id"]: item for item in document["results"]}
    assert checks["matching.name_declared"]["status"] == "FAILED" and checks["matching.name_declared"]["mismatch"] is True
    assert checks["matching.dob_declared"]["status"] == "FAILED" and checks["matching.dob_declared"]["expected_value"] == DETAILS["date_of_birth"]
    assert document["document_status"] == "VERIFICATION_FAILED"
    assert kyc.get(f"/api/kyc-requests/{record['id']}").json()["status"] == "PENDING_REVIEW"  # failures still go to a human
    assert next(row for row in document["comparison"] if row["field"] == "name")["mismatch"] is True


def test_aadhaar_numbers_are_never_stored_and_text_is_encrypted(kyc):
    number = aadhaar_number()
    record, portal, _, _ = start(kyc, documents=("AADHAAR_CARD",))
    lines = ["Government of India", f"Name: {NAME}", "DOB: 17/05/1990", f"{number[:4]} {number[4:8]} {number[8:]}", "Aadhaar"]
    upload(portal, "AADHAAR_CARD", text_pdf(lines), "aadhaar.pdf", "application/pdf")
    submit(portal)
    drain(kyc.app)
    login(kyc, "review-a")
    document = verification(kyc, record)["documents"][0]
    assert document["extraction"]["fields"]["id_number"]["value"] == f"XXXX XXXX {number[-4:]}"
    text = kyc.get(f"/api/documents/{document['document_id']}/text").json()
    assert f"XXXX XXXX {number[-4:]}" in text["text"] and number[:4] + " " + number[4:8] not in text["text"]

    database = kyc.app.state.settings.database_url.removeprefix("sqlite:///")
    with sqlite3.connect(database) as raw:
        dump = "\n".join(raw.iterdump())
    assert number not in dump and f"{number[:4]} {number[4:8]}" not in dump
    with Session(kyc.app.state.engine) as db:
        extraction = db.scalars(select(DocumentExtraction)).one()
        assert b"Government" not in extraction.text_ciphertext and extraction.id_fingerprint and number not in extraction.id_fingerprint
        assert db.scalars(select(AuditEvent).where(AuditEvent.action == "DOCUMENT_TEXT_VIEWED")).one().actor_id == "review-a"


def test_duplicates_are_detected_within_a_bank_only(kyc):
    shared = text_pdf(PAN_LINES)  # byte-identical file reused across applications
    first, portal, _, _ = start(kyc, mobile="9876543210")
    upload(portal, "PAN_CARD", shared, "pan.pdf", "application/pdf")
    submit(portal)
    drain(kyc.app)
    # Another customer in the same bank submits the identical file.
    second, portal_b, _, _ = start(kyc, mobile="9876543299")
    upload(portal_b, "PAN_CARD", shared, "pan.pdf", "application/pdf")
    submit(portal_b)
    drain(kyc.app)
    login(kyc, "review-a")
    checks = {item["check_id"]: item for item in verification(kyc, second)["documents"][0]["results"]}
    assert checks["duplicates.file"]["status"] == "MANUAL_REVIEW" and checks["duplicates.file"]["details"]["requests"] == [first["reference"]]
    assert checks["duplicates.identity"]["status"] == "MANUAL_REVIEW"
    request_checks = {item["check_id"]: item for item in verification(kyc, second)["request_checks"]}
    assert request_checks["duplicates.customer"]["status"] == "PASSED"  # bank records have no matching DOB

    # The same file in another bank is not detected, and nothing about bank A leaks to bank B.
    login(kyc, "admin-b")
    customer_b = create_customer(kyc, mobile="9876543210")
    record_b = create_request(kyc, customer_b["id"], ["PAN_CARD"])
    record_b = post(kyc, f"/api/kyc-requests/{record_b['id']}/assign", {"reviewer_id": "review-b", "version": record_b["version"]}).json()
    portal_c = portal_client(kyc.app, issue_link(kyc, record_b)["token"])
    portal_c.put("/api/portal/application/details", json=DETAILS, headers=HEADERS)
    upload(portal_c, "PAN_CARD", shared, "pan.pdf", "application/pdf")
    submit(portal_c)
    drain(kyc.app)
    login(kyc, "review-b")
    result = verification(kyc, record_b)
    checks_b = {item["check_id"]: item for item in result["documents"][0]["results"]}
    assert checks_b["duplicates.file"]["status"] == "PASSED" and checks_b["duplicates.identity"]["status"] == "PASSED"
    assert first["reference"] not in str(result) and second["reference"] not in str(result)


def test_permissions_rerun_and_value_visibility(kyc):
    record, portal, _, _ = start(kyc)
    upload(portal, "PAN_CARD", text_pdf(PAN_LINES), "pan.pdf", "application/pdf")
    submit(portal)
    drain(kyc.app)
    login(kyc, "auditor-a")
    audited = verification(kyc, record)
    assert audited["values_visible"] is False and audited["can_rerun"] is False
    assert all(item["extracted_value"] is None and item["expected_value"] is None for item in audited["documents"][0]["results"])
    assert audited["documents"][0]["comparison"] == []
    assert all(field["value"] is None for field in audited["documents"][0]["extraction"]["fields"].values())
    document_id = audited["documents"][0]["document_id"]
    assert kyc.get(f"/api/documents/{document_id}/text").status_code == 403
    assert post(kyc, f"/api/kyc-requests/{record['id']}/verification/rerun", {}).status_code == 403
    login(kyc, "review-other")
    assert kyc.get(f"/api/kyc-requests/{record['id']}/verification").status_code == 404
    assert kyc.get(f"/api/documents/{document_id}/text").status_code == 404
    login(kyc, "admin-b")
    assert kyc.get(f"/api/kyc-requests/{record['id']}/verification").status_code == 404

    login(kyc, "review-a")
    rerun = post(kyc, f"/api/kyc-requests/{record['id']}/verification/rerun", {})
    assert rerun.status_code == 200 and rerun.json()["state"] == "QUEUED"
    assert post(kyc, f"/api/kyc-requests/{record['id']}/verification/rerun", {}).status_code == 409  # already queued
    drain(kyc.app)
    assert len(verification(kyc, record)["history"]) == 2
    assert kyc.get(f"/api/kyc-requests/{record['id']}").json()["status"] == "PENDING_REVIEW"  # rerun does not move it back


def test_failing_jobs_are_retried_then_routed_to_manual_review(kyc, monkeypatch):
    record, portal, _, _ = start(kyc)
    upload(portal, "PAN_CARD", text_pdf(PAN_LINES), "pan.pdf", "application/pdf")
    submit(portal)

    def explode(*args, **kwargs):
        raise RuntimeError("engine crashed")

    monkeypatch.setattr(jobs, "run_job", explode)
    assert drain(kyc.app) == jobs.MAX_ATTEMPTS
    login(kyc, "review-a")
    result = verification(kyc, record)
    document = result["documents"][0]
    assert document["job"]["status"] == "FAILED" and document["job"]["attempts"] == jobs.MAX_ATTEMPTS
    assert document["job"]["error"] == "Processing error; see server logs"  # internals are not exposed
    assert document["results"][0]["status"] == "MANUAL_REVIEW" and document["document_status"] == "PENDING_REVIEW"
    assert kyc.get(f"/api/kyc-requests/{record['id']}").json()["status"] == "PENDING_REVIEW"


def test_stale_running_jobs_are_recovered(kyc):
    record, portal, _, _ = start(kyc)
    upload(portal, "PAN_CARD", text_pdf(PAN_LINES), "pan.pdf", "application/pdf")
    submit(portal)
    with Session(kyc.app.state.engine) as db:
        job = db.scalars(select(VerificationJob)).one()
        job.status, job.started_at = "RUNNING", utcnow() - timedelta(hours=1)
        db.commit()
        assert jobs.recover_stale(db) == 1
    assert drain(kyc.app) == 1


def test_a_failure_right_after_claiming_requeues_the_job_instead_of_stranding_it(kyc, monkeypatch):
    # e.g. "database is locked" while marking the document PROCESSING: the job must not stay RUNNING.
    record, portal, _, _ = start(kyc)
    upload(portal, "PAN_CARD", text_pdf(PAN_LINES), "pan.pdf", "application/pdf")
    submit(portal)
    engine, store = kyc.app.state.engine, kyc.app.state.document_store
    with monkeypatch.context() as patch:
        patch.setattr(jobs, "Document", object())  # makes the document lookup itself raise
        assert jobs.process_next(engine, store, None) is True
    with Session(engine) as db:
        job = db.scalars(select(VerificationJob)).one()
        assert job.status == "QUEUED" and job.attempts == 1 and job.error
    assert drain(kyc.app) == 1
    login(kyc, "review-a")
    assert verification(kyc, record)["state"] == "COMPLETED"


def test_background_worker_thread_processes_jobs(kyc):
    record, portal, _, _ = start(kyc)
    upload(portal, "PAN_CARD", text_pdf(PAN_LINES), "pan.pdf", "application/pdf")
    submit(portal)
    worker = jobs.Worker(kyc.app.state.engine, kyc.app.state.document_store, None, poll_seconds=0.05)
    worker.start()
    try:
        login(kyc, "review-a")
        for _ in range(200):
            if verification(kyc, record)["state"] == "COMPLETED":
                break
            import time
            time.sleep(0.05)
    finally:
        worker.stop()
    assert verification(kyc, record)["state"] == "COMPLETED"


# --- real OCR (skipped without Tesseract) ---------------------------------------------------

@requires_tesseract
def test_real_ocr_on_a_scanned_card_image(kyc):
    record, portal, _, _ = start(kyc)
    upload(portal, "PAN_CARD", card_image(PAN_LINES), "pan-scan.png", "image/png")
    submit(portal)
    drain(kyc.app)
    login(kyc, "review-a")
    document = verification(kyc, record)["documents"][0]
    checks = {item["check_id"]: item for item in document["results"]}
    assert checks["extraction.ocr"]["status"] == "PASSED" and checks["extraction.ocr"]["confidence"] >= 0.7
    assert document["extraction"]["engine"].startswith("tesseract")
    assert checks["validation.id_format"]["extracted_value"] == "ABCPK1234E"
    assert checks["matching.name_declared"]["status"] == "PASSED"
    assert checks["quality.sharpness"]["status"] == "PASSED"


@requires_tesseract
def test_real_ocr_corrects_rotated_scans_and_flags_them(kyc):
    record, portal, _, _ = start(kyc)
    upload(portal, "PAN_CARD", card_image(PAN_LINES, rotate=90), "pan-rotated.png", "image/png")
    submit(portal)
    drain(kyc.app)
    login(kyc, "review-a")
    checks = {item["check_id"]: item for item in verification(kyc, record)["documents"][0]["results"]}
    assert checks["quality.orientation"]["status"] == "WARNING"
    assert checks["validation.id_format"]["extracted_value"] == "ABCPK1234E"  # still read after correction


# --- routing to review when the reviewer is assigned after checks finish ----------------------

def test_assigning_a_reviewer_after_checks_finish_moves_the_request_to_review(kyc):
    record, portal, _, _ = start(kyc, reviewer=None)
    upload(portal, "PAN_CARD", text_pdf(PAN_LINES), "pan.pdf", "application/pdf")
    submit(portal)
    drain(kyc.app)
    login(kyc, "admin-a")
    current = kyc.get(f"/api/kyc-requests/{record['id']}").json()
    assert current["status"] == "VERIFICATION_IN_PROGRESS"  # finished, but nobody to review it yet
    assigned = post(kyc, f"/api/kyc-requests/{record['id']}/assign", {"reviewer_id": "review-a", "version": current["version"]})
    assert assigned.status_code == 200 and assigned.json()["status"] == "PENDING_REVIEW"
    with Session(kyc.app.state.engine) as db:
        moved = db.scalars(select(AuditEvent).where(AuditEvent.action == "STATUS_CHANGED", AuditEvent.to_status == "PENDING_REVIEW")).one()
        assert moved.actor_type == "SYSTEM" and moved.actor_id is None  # automation routes, a human decides
    login(kyc, "review-a")
    assert record["reference"] in [item["reference"] for item in kyc.get("/api/review-queue", params={"view": "mine"}).json()["items"]]


def test_assigning_a_reviewer_while_checks_run_waits_for_them(kyc):
    record, portal, _, _ = start(kyc, reviewer=None)
    upload(portal, "PAN_CARD", text_pdf(PAN_LINES), "pan.pdf", "application/pdf")
    submit(portal)  # jobs queued, not processed yet
    login(kyc, "admin-a")
    current = kyc.get(f"/api/kyc-requests/{record['id']}").json()
    assigned = post(kyc, f"/api/kyc-requests/{record['id']}/assign", {"reviewer_id": "review-a", "version": current["version"]}).json()
    assert assigned["status"] == "VERIFICATION_IN_PROGRESS"
    drain(kyc.app)
    assert kyc.get(f"/api/kyc-requests/{record['id']}").json()["status"] == "PENDING_REVIEW"


def test_worker_sweep_routes_requests_that_are_already_stuck(kyc):
    from sqlalchemy import update as sql_update
    from app.models import KycRequest
    record, portal, _, _ = start(kyc, reviewer=None)
    upload(portal, "PAN_CARD", text_pdf(PAN_LINES), "pan.pdf", "application/pdf")
    submit(portal)
    drain(kyc.app)
    with Session(kyc.app.state.engine) as db:  # e.g. assigned before this fix existed
        db.execute(sql_update(KycRequest).where(KycRequest.id == record["id"]).values(assigned_reviewer_id="review-a"))
        db.commit()
        assert jobs.route_waiting_requests(db) == 1
        assert db.get(KycRequest, record["id"]).status == "PENDING_REVIEW"
        assert jobs.route_waiting_requests(db) == 0
