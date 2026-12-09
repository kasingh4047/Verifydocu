import base64
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.file_inspection import InvalidFile, inspect, render_preview, safe_filename
from app.models import AuditEvent, DocumentVersion
from app.storage import DocumentStore, StorageError
from samples import huge_png, jpeg, passport_pdf, pdf, png, readable_card
from test_bank_portal import HEADERS, create_customer, create_request, login  # noqa: F401
from test_bank_portal import client  # noqa: F401
from test_kyc_management import DETAILS, issue_link, kyc, portal_client, post, transition  # noqa: F401

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


# --- file inspection (unit) ------------------------------------------------------

def test_inspection_accepts_valid_files_by_content():
    assert inspect(png(), "pan.png", "image/png").content_type == "image/png"
    assert inspect(jpeg(), "photo.JPEG", "image/jpg").width == 900
    result = inspect(pdf(pages=3), "statement.pdf", "application/pdf")
    assert (result.content_type, result.page_count) == ("application/pdf", 3)
    assert inspect(png(), None, None).content_type == "image/png"


@pytest.mark.parametrize("data,filename,declared,message", [
    (b"", "a.png", "image/png", "empty"),
    (b"GIF89a" + b"0" * 100, "a.gif", "image/gif", "Unsupported"),
    (b"<html><script>alert(1)</script>", "a.pdf", "application/pdf", "Unsupported"),
    (png(), "a.pdf", "application/pdf", "extension does not match"),
    (png(), "a.png", "application/pdf", "declared file type"),
    (pdf(), "a.pdf", "image/png", "declared file type"),
    (png(width=150, height=150), "a.png", "image/png", "too small"),
    (PNG_SIGNATURE + b"corrupt-data" * 20, "a.png", "image/png", "could not be read"),
    (b"%PDF-1.7 not really a pdf", "a.pdf", "application/pdf", "could not be read"),
    (pdf(password="synthetic-secret"), "a.pdf", "application/pdf", "Password-protected"),
    (pdf(pages=21), "a.pdf", "application/pdf", "more than 20 pages"),
])
def test_inspection_rejects_unsafe_or_invalid_files(data, filename, declared, message):
    with pytest.raises(InvalidFile, match=message):
        inspect(data, filename, declared)


def test_decompression_bomb_is_rejected():
    with pytest.raises(InvalidFile, match="too large"):
        inspect(huge_png(), "bomb.png", "image/png")


def test_filenames_are_display_only_and_sanitized():
    assert safe_filename("../../etc/passwd") == "passwd"
    assert safe_filename("..\\..\\windows\\system32\\a b.pdf") == "a b.pdf"
    assert safe_filename("<script>.png") == "_script_.png"
    assert safe_filename("") == "document"
    assert len(safe_filename("x" * 500 + ".pdf")) == 120


def test_previews_are_rerendered_png():
    assert render_preview(pdf(pages=2), "application/pdf", 2).startswith(PNG_SIGNATURE)
    assert render_preview(jpeg(), "image/jpeg").startswith(PNG_SIGNATURE)
    with pytest.raises(InvalidFile):
        render_preview(pdf(), "application/pdf", 2)


# --- encrypted storage (unit) ------------------------------------------------------

def test_storage_encrypts_binds_records_and_confines_paths(tmp_path):
    key = base64.b64encode(b"k" * 32).decode()
    store = DocumentStore(str(tmp_path), key, "production")
    data = b"SYNTHETIC-PLAINTEXT-" * 50
    storage_key = store.save("bank-a", "version-1", data)
    files = list((tmp_path / "bank-a").iterdir())
    assert [file.name for file in files] == [f"{storage_key}.bin"]
    assert b"SYNTHETIC-PLAINTEXT" not in files[0].read_bytes()
    assert store.read("bank-a", storage_key, "version-1") == data
    with pytest.raises(StorageError, match="integrity"):
        store.read("bank-a", storage_key, "version-2")  # ciphertext bound to its record
    tampered = bytearray(files[0].read_bytes())
    tampered[-1] ^= 1
    files[0].write_bytes(bytes(tampered))
    with pytest.raises(StorageError, match="integrity"):
        store.read("bank-a", storage_key, "version-1")
    for bank, name in (("../bank-b", storage_key), ("bank-a", "../../secret"), ("bank-a", "A" * 32)):
        with pytest.raises(StorageError, match="Invalid storage reference"):
            store.read(bank, name, "version-1")
    with pytest.raises(StorageError, match="required in production"):
        DocumentStore(str(tmp_path / "other"), None, "production")
    dev = DocumentStore(str(tmp_path / "dev"), None, "development")
    assert dev.read("bank-a", dev.save("bank-a", "v", b"x"), "v") == b"x"
    assert (tmp_path / "dev" / ".dev-storage.key").exists()


# --- API -----------------------------------------------------------------------------

def upload(client, path, data, filename, content_type, headers=HEADERS):
    return client.post(path, content=data, headers={**headers, "Content-Type": content_type, "X-File-Name": quote(filename)})


@pytest.fixture
def onboarding(kyc):  # noqa: F811
    login(kyc, "admin-a")
    record = create_request(kyc, create_customer(kyc)["id"], ["PAN_CARD", "PASSPORT"])
    record = post(kyc, f"/api/kyc-requests/{record['id']}/assign", {"reviewer_id": "review-a", "version": record["version"]}).json()
    link = issue_link(kyc, record)
    portal = portal_client(kyc.app, link["token"])
    saved = portal.put("/api/portal/application/details", json=DETAILS, headers=HEADERS).json()
    return kyc, portal, link["request"], saved["details"]["version"]


def stored_files(app):
    return [path for path in app.state.document_store.root.rglob("*.bin")]


def test_portal_upload_validation_duplicates_and_submission_gate(onboarding):
    staff, portal, record, details_version = onboarding
    application = portal.get("/api/portal/application").json()
    assert application["missing_documents"] == ["PAN_CARD", "PASSPORT"] and application["documents"] == []
    assert portal.post("/api/portal/application/submit", json={"consent": True, "version": details_version}, headers=HEADERS).status_code == 409

    assert upload(portal, "/api/portal/documents/PAN_CARD", png(), "pan.png", "image/png", headers={}).status_code == 403
    assert upload(portal, "/api/portal/documents/VOTER_ID", png(), "voter.png", "image/png").status_code == 422
    assert upload(portal, "/api/portal/documents/UNKNOWN", png(), "x.png", "image/png").status_code == 422
    assert upload(portal, "/api/portal/documents/PAN_CARD", b"MZ\x90\x00 executable", "pan.png", "image/png").status_code == 415
    assert upload(portal, "/api/portal/documents/PAN_CARD", png(), "pan.exe", "image/png").status_code == 422
    too_big = upload(portal, "/api/portal/documents/PAN_CARD", b"\x89PNG" + b"0" * (10 * 1024 * 1024), "big.png", "image/png")
    assert too_big.status_code == 413
    assert stored_files(staff.app) == []

    first = upload(portal, "/api/portal/documents/PAN_CARD", readable_card("PAN"), "../../pan card.png", "image/png")
    assert first.status_code == 201, first.text
    document = first.json()["documents"][0]
    assert document["status"] == "UPLOADED" and document["current_version"]["original_filename"] == "pan card.png"
    assert document["current_version"]["can_delete"] is True and "sha256" not in str(first.json())
    assert upload(portal, "/api/portal/documents/PASSPORT", readable_card("PAN"), "copy.png", "image/png").status_code == 409  # same bytes
    assert upload(portal, "/api/portal/documents/PASSPORT", passport_pdf(pages=2), "passport.pdf", "application/pdf").status_code == 201
    preview = portal.get(f"/api/portal/documents/{document['id']}/preview")
    assert preview.status_code == 200 and preview.content.startswith(PNG_SIGNATURE)
    assert preview.headers["x-content-type-options"] == "nosniff" and preview.headers["cache-control"] == "no-store"

    replaced = upload(portal, "/api/portal/documents/PAN_CARD", readable_card("PAN v2", fmt="JPEG"), "pan-v2.jpg", "image/jpeg").json()
    pan = next(item for item in replaced["documents"] if item["category"] == "PAN_CARD")
    assert pan["current_version"]["original_filename"] == "pan-v2.jpg"
    assert len(stored_files(staff.app)) == 3
    for path in stored_files(staff.app):
        assert path.resolve().is_relative_to(staff.app.state.document_store.root)
        assert not path.read_bytes().startswith((PNG_SIGNATURE, b"%PDF", b"\xff\xd8"))

    submitted = portal.post("/api/portal/application/submit", json={"consent": True, "version": details_version}, headers=HEADERS)
    assert submitted.status_code == 200 and submitted.json()["status"] == "VERIFICATION_IN_PROGRESS"
    assert all(item["current_version"]["submitted"] for item in submitted.json()["documents"])
    assert upload(portal, "/api/portal/documents/PAN_CARD", png(label="late"), "late.png", "image/png").status_code == 409
    version_id = pan["current_version"]["id"]
    assert portal.delete(f"/api/portal/documents/{pan['id']}/versions/{version_id}", headers=HEADERS).status_code == 409

    with Session(staff.app.state.engine) as db:
        events = db.scalars(select(AuditEvent).where(AuditEvent.action.in_(("DOCUMENT_UPLOADED", "DOCUMENT_VIEWED")))).all()
        assert [event.action for event in events].count("DOCUMENT_UPLOADED") == 3
        assert all(event.actor_type == "CUSTOMER" and event.actor_id is None for event in events)
        assert "pan" not in str([event.details for event in events]).lower().replace("pan_card", "")


def test_customer_can_delete_unsubmitted_upload(onboarding):
    staff, portal, record, _ = onboarding
    application = upload(portal, "/api/portal/documents/PAN_CARD", png(), "pan.png", "image/png").json()
    document = application["documents"][0]
    assert len(stored_files(staff.app)) == 1
    other = TestClient(staff.app)
    assert other.delete(f"/api/portal/documents/{document['id']}/versions/{document['current_version']['id']}", headers=HEADERS).status_code == 401
    removed = portal.delete(f"/api/portal/documents/{document['id']}/versions/{document['current_version']['id']}", headers=HEADERS)
    assert removed.status_code == 200
    assert removed.json()["documents"][0]["current_version"] is None
    assert "PAN_CARD" in removed.json()["missing_documents"]
    assert stored_files(staff.app) == []
    with Session(staff.app.state.engine) as db:
        version = db.scalars(select(DocumentVersion)).one()
        assert version.deleted_at is not None and version.storage_key is None
        assert db.scalars(select(AuditEvent.action).where(AuditEvent.action == "DOCUMENT_DELETED")).one()


def submit_all(portal, details_version):
    upload(portal, "/api/portal/documents/PAN_CARD", readable_card("PAN"), "pan.png", "image/png")
    upload(portal, "/api/portal/documents/PASSPORT", passport_pdf(pages=2), "passport.pdf", "application/pdf")
    response = portal.post("/api/portal/application/submit", json={"consent": True, "version": details_version}, headers=HEADERS)
    assert response.status_code == 200, response.text
    return {item["category"]: item for item in response.json()["documents"]}


def test_bank_access_permissions_audit_and_isolation(onboarding):
    staff, portal, record, details_version = onboarding
    documents = submit_all(portal, details_version)
    pan, passport = documents["PAN_CARD"], documents["PASSPORT"]
    pan_version, passport_version = pan["current_version"]["id"], passport["current_version"]["id"]

    login(staff, "exec-a")
    listed = staff.get(f"/api/kyc-requests/{record['id']}/documents").json()
    assert [item["category"] for item in listed] == ["PAN_CARD", "PASSPORT"]
    assert listed[0]["can_view"] is True and listed[0]["can_download"] is False and listed[0]["allowed_decisions"] == []
    assert staff.get(f"/api/documents/{passport['id']}/versions/{passport_version}/preview", params={"page": 2}).content.startswith(PNG_SIGNATURE)
    assert staff.get(f"/api/documents/{passport['id']}/versions/{passport_version}/preview", params={"page": 1}).status_code == 200
    assert staff.get(f"/api/documents/{passport['id']}/versions/{passport_version}/preview", params={"page": 3}).status_code == 404
    assert staff.get(f"/api/documents/{pan['id']}/versions/{pan_version}/download").status_code == 403

    login(staff, "admin-a")
    original = staff.get(f"/api/documents/{passport['id']}/versions/{passport_version}/download")
    assert original.status_code == 200 and original.content.startswith(b"%PDF")
    assert original.headers["content-disposition"].startswith('attachment; filename="passport-v1.pdf"')
    assert original.headers["content-security-policy"] == "default-src 'none'; sandbox"
    assert staff.get(f"/api/documents/{passport['id']}/versions/{pan_version}/download").status_code == 404  # version of another document

    login(staff, "auditor-a")
    assert staff.get(f"/api/kyc-requests/{record['id']}/documents").json()[0]["can_view"] is False
    assert staff.get(f"/api/documents/{pan['id']}").status_code == 200
    assert staff.get(f"/api/documents/{pan['id']}/versions/{pan_version}/preview").status_code == 403

    login(staff, "review-other")
    assert staff.get(f"/api/documents/{pan['id']}").status_code == 404
    assert staff.get(f"/api/documents/{pan['id']}/versions/{pan_version}/preview").status_code == 404
    for user, download_status in (("admin-b", 404), ("exec-b", 403)):  # executives lack download permission for any ID
        login(staff, user)
        assert staff.get(f"/api/kyc-requests/{record['id']}/documents").status_code == 404
        assert staff.get(f"/api/documents/{pan['id']}/versions/{pan_version}/preview").status_code == 404
        assert staff.get(f"/api/documents/{pan['id']}/versions/{pan_version}/download").status_code == download_status

    login(staff, "admin-a")
    actions = [event["action"] for event in staff.get(f"/api/kyc-requests/{record['id']}/history").json()]
    assert "STATUS_CHANGED" in actions  # request timeline unaffected by document events
    with Session(staff.app.state.engine) as db:
        events = db.scalars(select(AuditEvent).where(AuditEvent.entity_id.in_((pan["id"], passport["id"])))).all()
        by_action = {}
        for event in events:
            by_action.setdefault(event.action, []).append(event.actor_id)
        assert by_action["DOCUMENT_VIEWED"] == ["exec-a"]  # one event per opened version, not per page turn
        assert by_action["DOCUMENT_DOWNLOADED"] == ["admin-a"]


def test_reviewer_decisions_resubmission_versions_and_comments(onboarding):
    staff, portal, record, details_version = onboarding
    documents = submit_all(portal, details_version)
    pan, passport = documents["PAN_CARD"], documents["PASSPORT"]

    login(staff, "exec-a")
    assert post(staff, f"/api/documents/{pan['id']}/status", {"status": "ACCEPTED", "version": 1}).status_code == 403
    assert post(staff, f"/api/documents/{pan['id']}/comments", {"body": "Customer called to confirm."}).status_code == 200

    login(staff, "review-a")
    listed = {item["category"]: item for item in staff.get(f"/api/kyc-requests/{record['id']}/documents").json()}
    assert set(listed["PAN_CARD"]["allowed_decisions"]) == {"ACCEPTED", "REJECTED", "RESUBMISSION_REQUIRED"}
    assert listed["PAN_CARD"]["can_download"] is True
    pan_version = listed["PAN_CARD"]["version"]
    assert post(staff, f"/api/documents/{pan['id']}/status", {"status": "RESUBMISSION_REQUIRED", "version": pan_version}).status_code == 422
    assert post(staff, f"/api/documents/{pan['id']}/status", {"status": "PROCESSED", "version": pan_version}).status_code == 409
    flagged = post(staff, f"/api/documents/{pan['id']}/status", {"status": "RESUBMISSION_REQUIRED", "version": pan_version,
                                                                   "comment": "The PAN image is cut off; upload the full card."})
    assert flagged.status_code == 200 and flagged.json()["status"] == "RESUBMISSION_REQUIRED"
    assert post(staff, f"/api/documents/{pan['id']}/status", {"status": "ACCEPTED", "version": pan_version}).status_code == 409  # stale
    accepted = post(staff, f"/api/documents/{passport['id']}/status", {"status": "ACCEPTED", "version": listed["PASSPORT"]["version"]})
    assert accepted.status_code == 200
    current = staff.get(f"/api/kyc-requests/{record['id']}").json()
    corrected = transition(staff, current, "CORRECTION_REQUIRED", "Please re-upload your PAN card.")
    assert corrected.status_code == 200, (current["status"], current["allowed_transitions"], corrected.text)

    application = portal.get("/api/portal/application").json()
    documents = {item["category"]: item for item in application["documents"]}
    assert documents["PAN_CARD"]["resubmission_note"] == "The PAN image is cut off; upload the full card."
    assert documents["PASSPORT"]["can_replace"] is False and documents["PASSPORT"]["resubmission_note"] is None
    assert application["missing_documents"] == ["PAN_CARD"]
    assert upload(portal, "/api/portal/documents/PASSPORT", png(label="new passport"), "p.png", "image/png").status_code == 409
    assert upload(portal, "/api/portal/documents/PAN_CARD", readable_card("full PAN", fmt="JPEG"), "pan-full.jpg", "image/jpeg").status_code == 201
    current_details = portal.get("/api/portal/application").json()["details"]["version"]
    resubmitted = portal.post("/api/portal/application/submit", json={"consent": True, "version": current_details}, headers=HEADERS)
    assert resubmitted.status_code == 200

    detail = staff.get(f"/api/documents/{pan['id']}").json()
    assert detail["status"] == "UPLOADED" and detail["current_version"]["version_number"] == 2
    assert [version["version_number"] for version in detail["versions"]] == [2, 1]
    assert all(version["submitted_at"] for version in detail["versions"])
    assert [(comment["kind"], comment["author_name"]) for comment in detail["comments"]] == [("DECISION", "review-a"), ("COMMENT", "exec-a")]
    old = detail["versions"][1]["id"]
    assert staff.get(f"/api/documents/{pan['id']}/versions/{old}/preview").content.startswith(PNG_SIGNATURE)  # history retained


def test_request_timeline_includes_document_activity_but_not_views(onboarding):
    staff, portal, record, details_version = onboarding
    documents = submit_all(portal, details_version)
    pan = documents["PAN_CARD"]
    login(staff, "admin-a")
    staff.get(f"/api/documents/{pan['id']}/versions/{pan['current_version']['id']}/preview")
    staff.get(f"/api/documents/{pan['id']}/versions/{pan['current_version']['id']}/download")
    actions = [event["action"] for event in staff.get(f"/api/kyc-requests/{record['id']}/history").json()]
    assert actions.count("DOCUMENT_UPLOADED") == 2 and "DOCUMENT_DOWNLOADED" in actions
    assert "DOCUMENT_VIEWED" not in actions
    login(staff, "admin-b")
    assert staff.get(f"/api/kyc-requests/{record['id']}/history").status_code == 404
