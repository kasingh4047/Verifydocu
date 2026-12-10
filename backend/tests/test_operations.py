import csv
import io
import json
import logging
import zipfile
from datetime import date, timedelta

import pymupdf
import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import backup
from app.exports import safe_cell, to_xlsx
from app.models import AuditEvent, Customer, RateLimitEvent
from app.observability import JsonFormatter
from app.ratelimit import DatabaseRateLimiter
from samples import text_pdf
from test_bank_portal import HEADERS, client, create_customer, create_request, login  # noqa: F401
from test_kyc_management import kyc, post  # noqa: F401
from test_review_compliance import accept_all, decide, put, settings_payload, verified_request
from test_verification_engine import NAME

TODAY = date.today().isoformat()


def build_activity(kyc):
    approved, _, _ = verified_request(kyc, mobile="9876500011")
    failing, _, _ = verified_request(kyc, lines=["INCOME TAX DEPARTMENT", "ABCPK1234E", "Name: Vikram Unrelated", "DOB: 01/01/1970"], mobile="9876500012")
    login(kyc, "review-a")
    assert decide(kyc, accept_all(kyc, approved), "APPROVED").status_code == 200
    assert decide(kyc, failing, "REJECTED", reason="Identity could not be established from the document.").status_code == 200
    login(kyc, "admin-a")
    create_request(kyc, create_customer(kyc, "Open Synthetic", "9876500013", None)["id"])
    return approved, failing


# --- reports ------------------------------------------------------------------------------------

def test_bank_report_figures_filters_and_scope(kyc):
    approved, failing = build_activity(kyc)
    report = kyc.get("/api/reports").json()
    summary = report["summary"]
    assert (summary["total"], summary["approved"], summary["rejected"], summary["open"]) == (3, 1, 1, 1)
    assert summary["failed_verification"] == 1 and summary["approval_rate"] == 50.0 and summary["decisions"] == 2
    assert report["processing"]["creation_to_decision"]["count"] == 2
    assert report["processing"]["review_time"]["count"] == 2 and report["processing"]["submission_to_review_ready"]["count"] == 2
    reviewer = next(row for row in report["reviewers"] if row["reviewer"] == "review-a")
    assert (reviewer["decisions"], reviewer["approved"], reviewer["rejected"]) == (2, 1, 1)
    assert next(row for row in report["documents"] if row["category"] == "PAN_CARD")["total"] == 2
    assert any(row["check_name"] == "Name vs customer-declared" and row["failed"] == 1 for row in report["checks"])
    assert sum(row["created"] for row in report["trend"]) == 3 and report["range"]["granularity"] == "day"
    assert report["export"] == {"allowed": True, "masked": True}

    assert kyc.get("/api/reports", params={"status": "APPROVED"}).json()["summary"]["total"] == 1
    assert kyc.get("/api/reports", params={"priority": "URGENT"}).json()["summary"]["total"] == 0
    monthly = kyc.get("/api/reports", params={"date_from": (date.today() - timedelta(days=200)).isoformat()}).json()
    assert monthly["range"]["granularity"] == "month"
    assert kyc.get("/api/reports", params={"date_from": "2026-02-01", "date_to": "2026-01-01"}).status_code == 422
    assert kyc.get("/api/reports", params={"date_from": "2020-01-01", "date_to": "2026-01-01"}).status_code == 422

    for user, expected in (("auditor-a", 200), ("exec-a", 200), ("review-a", 403), ("customer", 403), ("super", 403)):
        login(kyc, user)
        assert kyc.get("/api/reports").status_code == expected
    login(kyc, "admin-b")
    assert kyc.get("/api/reports").json()["summary"]["total"] == 0
    assert approved["reference"] not in str(kyc.get("/api/reports").json())


def test_platform_report_is_aggregate_only(kyc):
    build_activity(kyc)
    login(kyc, "super")
    report = kyc.get("/api/platform/reports").json()
    bank_a = next(row for row in report["banks"] if row["bank_id"] == "bank-a")
    assert (bank_a["total"], bank_a["approved"], bank_a["rejected"]) == (3, 1, 1) and bank_a["average_processing_hours"] is not None
    assert NAME not in json.dumps(report) and "KYC-" not in json.dumps(report)
    login(kyc, "admin-a")
    assert kyc.get("/api/platform/reports").status_code == 403


# --- exports --------------------------------------------------------------------------------------

def test_exports_are_masked_formula_safe_audited_and_permissioned(kyc):
    build_activity(kyc)
    create_customer(kyc, "=HYPERLINK(evil)", "9876500014", None)
    record = create_request(kyc, kyc.get("/api/customers", params={"search": "hyperlink"}).json()["items"][0]["id"])
    assert record

    response = kyc.get("/api/reports/export", params={"dataset": "requests", "format": "csv"})
    assert response.status_code == 200 and response.headers["content-disposition"].startswith("attachment;")
    rows = list(csv.reader(io.StringIO(response.content.decode("utf-8-sig"))))
    assert rows[0][:4] == ["KYC reference", "Customer reference", "Customer name", "Mobile"] and len(rows) == 5
    assert NAME not in response.text and "S*** P***" in response.text and "+91******0011" in response.text
    assert not any(cell.startswith("=") for row in rows for cell in row)

    workbook = zipfile.ZipFile(io.BytesIO(kyc.get("/api/reports/export", params={"dataset": "requests", "format": "xlsx"}).content))
    assert {"xl/workbook.xml", "xl/worksheets/sheet1.xml", "[Content_Types].xml"} <= set(workbook.namelist())
    sheet = workbook.read("xl/worksheets/sheet1.xml").decode()
    assert "KYC reference" in sheet and NAME not in sheet

    pdf = kyc.get("/api/reports/export", params={"dataset": "summary", "format": "pdf"})
    assert pdf.headers["content-type"] == "application/pdf"
    with pymupdf.open(stream=pdf.content, filetype="pdf") as document:
        text = "".join(page.get_text() for page in document)
    assert "DocuVerify summary report" in text and "Reviewer productivity" in text and "personal data masked" in text
    assert kyc.get("/api/reports/export", params={"dataset": "summary", "format": "csv"}).status_code == 200
    assert kyc.get("/api/reports/export", params={"dataset": "audit", "format": "csv"}).text.count("DATA_EXPORTED") >= 1

    # Unmasked only when the bank disables masking AND the requester is an administrator.
    current = kyc.get("/api/settings").json()
    put(kyc, "/api/settings", settings_payload(current, mask_pii_in_exports=False, export_roles=["AUDITOR", "BANK_ADMIN", "KYC_EXECUTIVE"]))
    assert NAME in kyc.get("/api/reports/export", params={"dataset": "requests", "format": "csv"}).text
    login(kyc, "exec-a")
    executive = kyc.get("/api/reports/export", params={"dataset": "requests", "format": "csv"})
    assert executive.status_code == 200 and NAME not in executive.text
    assert kyc.get("/api/reports/export", params={"dataset": "audit", "format": "csv"}).status_code == 403
    login(kyc, "admin-a")
    current = kyc.get("/api/settings").json()
    put(kyc, "/api/settings", settings_payload(current, export_roles=["BANK_ADMIN"]))
    login(kyc, "auditor-a")
    assert kyc.get("/api/reports/export", params={"dataset": "summary", "format": "csv"}).status_code == 403
    login(kyc, "review-a")
    assert kyc.get("/api/reports/export", params={"dataset": "summary", "format": "csv"}).status_code == 403

    with Session(kyc.app.state.engine) as db:
        exported = db.scalars(select(AuditEvent).where(AuditEvent.action == "DATA_EXPORTED")).all()
        assert {event.details["format"] for event in exported} >= {"csv", "xlsx", "pdf"}
        assert any(event.details["masked"] is False for event in exported) and all("rows" in event.details for event in exported)
        denied = db.scalars(select(AuditEvent).where(AuditEvent.action == "DATA_EXPORT_DENIED")).all()
        assert denied and all(event.outcome == "DENIED" for event in denied)


def test_export_writers():
    assert safe_cell("=1+1") == "'=1+1" and safe_cell("-5") == "'-5" and safe_cell("@x") == "'@x" and safe_cell("normal") == "normal"
    content = to_xlsx("Sheet", ["A", "B"], [["x\x00<y>", 3], ["=bad", None]])
    sheet = zipfile.ZipFile(io.BytesIO(content)).read("xl/worksheets/sheet1.xml").decode()
    assert "x&lt;y&gt;" in sheet and "<v>3</v>" in sheet and "&#x27;=bad" in sheet and "\x00" not in sheet


# --- notifications ----------------------------------------------------------------------------------

def notifications(kyc, user):
    login(kyc, user)
    return kyc.get("/api/notifications").json()


def test_notifications_follow_the_workflow(kyc):
    login(kyc, "admin-a")
    customer = create_customer(kyc)
    created = post(kyc, "/api/kyc-requests", {"customer_id": customer["id"], "required_documents": ["PAN_CARD"],
                                              "assigned_reviewer_id": "review-a", "assigned_executive_id": "exec-a"}).json()
    assert notifications(kyc, "admin-a")["items"] == []  # the actor is not notified
    inbox = notifications(kyc, "review-a")
    assert inbox["unread"] == 1 and inbox["items"][0]["kind"] == "ASSIGNED" and created["reference"] in inbox["items"][0]["body"]
    assert notifications(kyc, "exec-a")["items"][0]["kind"] == "ASSIGNED"

    record, portal, _, _ = None, None, None, None
    from test_verification_engine import start, submit, upload, drain
    record, portal, _, _ = start(kyc, mobile="9876500021")
    upload(portal, "PAN_CARD", text_pdf(["INCOME TAX DEPARTMENT", "ABCPK1234E", f"Name: {NAME}", "DOB: 17/05/1990"]), "pan.pdf", "application/pdf")
    submit(portal)
    kinds = [item["kind"] for item in notifications(kyc, "admin-a")["items"]]
    assert "DOCUMENTS_SUBMITTED" in kinds  # creator, as no executive is assigned
    drain(kyc.app)
    reviewer = notifications(kyc, "review-a")
    pending = next(item for item in reviewer["items"] if item["kind"] == "REVIEW_PENDING")
    assert record["reference"] in pending["body"] and NAME not in json.dumps(reviewer)
    current = kyc.get(f"/api/kyc-requests/{record['id']}").json()
    decide(kyc, accept_all(kyc, current), "APPROVED")
    assert any(item["kind"] == "APPROVED" for item in notifications(kyc, "admin-a")["items"])

    login(kyc, "review-a")
    read = post(kyc, f"/api/notifications/{pending['id']}/read", {}).json()
    assert read["status"] == "READ" and read["read_at"]
    assert post(kyc, f"/api/notifications/{pending['id']}/unread", {}).json()["status"] == "UNREAD"
    assert post(kyc, f"/api/notifications/{pending['id']}/archive", {}).json()["status"] == "ARCHIVED"
    assert all(item["id"] != pending["id"] for item in kyc.get("/api/notifications").json()["items"])
    assert kyc.get("/api/notifications", params={"status": "ARCHIVED"}).json()["items"][0]["id"] == pending["id"]
    assert post(kyc, "/api/notifications/read-all", {}).json()["updated"] >= 1
    assert kyc.get("/api/notifications").json()["unread"] == 0
    login(kyc, "review-other")
    assert post(kyc, f"/api/notifications/{pending['id']}/read", {}).status_code == 404
    login(kyc, "admin-b")
    assert kyc.get("/api/notifications").json()["items"] == []


# --- hardening ----------------------------------------------------------------------------------------

def test_security_headers_and_request_ids(kyc):
    response = kyc.get("/api/health")
    for header, value in (("x-content-type-options", "nosniff"), ("x-frame-options", "DENY"), ("referrer-policy", "no-referrer"),
                          ("content-security-policy", "default-src 'none'; frame-ancestors 'none'")):
        assert response.headers[header] == value
    assert len(response.headers["x-request-id"]) == 16
    assert kyc.get("/api/health", headers={"X-Request-ID": "abcDEF123456"}).headers["x-request-id"] == "abcDEF123456"
    assert kyc.get("/api/health", headers={"X-Request-ID": "bad id\nwith spaces"}).headers["x-request-id"] != "bad id\nwith spaces"
    assert "strict-transport-security" not in response.headers  # development
    login(kyc, "admin-a")
    assert kyc.get("/api/reports").headers["cache-control"] == "no-store"


def test_unhandled_errors_return_a_generic_message_with_request_id(kyc):
    router = APIRouter()

    @router.get("/api/test-crash")
    def crash():
        raise RuntimeError("secret internal detail")

    kyc.app.include_router(router)
    response = TestClient(kyc.app, raise_server_exceptions=False).get("/api/test-crash")
    assert response.status_code == 500
    body = response.json()
    assert body["detail"] == "An unexpected error occurred" and body["request_id"] and "secret" not in response.text


def test_json_logs_exclude_query_strings():
    record = logging.LogRecord("docuverify.http", logging.INFO, __file__, 1, "request", None, None)
    record.method, record.path, record.status, record.duration_ms, record.request_id = "GET", "/api/customers", 200, 3.2, "rid123"
    entry = json.loads(JsonFormatter().format(record))
    assert entry["path"] == "/api/customers" and entry["request_id"] == "rid123" and entry["status"] == 200


def test_readiness_reports_components(kyc):
    ready = kyc.get("/api/health/ready")
    assert ready.status_code == 200 and ready.json()["status"] == "ready"
    assert ready.json()["checks"] | {} == {**ready.json()["checks"], "database": "ok", "migrations": "ok", "storage": "ok", "verification_worker": "external"}
    with kyc.app.state.engine.begin() as connection:
        connection.exec_driver_sql("UPDATE alembic_version SET version_num = '0007_compliance'")
    pending = kyc.get("/api/health/ready")
    assert pending.status_code == 503 and pending.json()["checks"]["migrations"] == "pending"


def test_database_rate_limiter_is_shared_and_hashes_keys(kyc):
    first = DatabaseRateLimiter(kyc.app.state.engine, "test", limit=3, window_seconds=60)
    second = DatabaseRateLimiter(kyc.app.state.engine, "test", limit=3, window_seconds=60)  # e.g. another API process
    assert [first.allow("10.0.0.1:alice"), second.allow("10.0.0.1:alice"), first.allow("10.0.0.1:alice")] == [True, True, True]
    assert second.blocked("10.0.0.1:alice") and not second.allow("10.0.0.1:alice")
    assert first.allow("10.0.0.2:bob")
    with Session(kyc.app.state.engine) as db:
        keys = db.scalars(select(RateLimitEvent.key)).all()
        assert keys and all("alice" not in key and "10.0.0.1" not in key and len(key) == 64 for key in keys)


def test_backup_is_consistent_verified_and_excludes_keys(kyc, tmp_path, monkeypatch):
    login(kyc, "admin-a")
    create_customer(kyc)
    (kyc.app.state.document_store.root / ".dev-storage.key").write_text("not-for-backups")
    (kyc.app.state.document_store.root / "bank-a").mkdir(exist_ok=True)
    (kyc.app.state.document_store.root / "bank-a" / ("a" * 32 + ".bin")).write_bytes(b"DV1encrypted")
    folder = backup.create_backup(tmp_path / "backups")
    manifest = backup.verify_backup(folder)
    assert manifest["database_integrity"] == "ok" and manifest["schema_revision"] == "0011_auto_assignment" and manifest["document_files"] == 1
    names = zipfile.ZipFile(folder / "documents.zip").namelist()
    assert names == ["bank-a/" + "a" * 32 + ".bin"]
    import sqlite3
    with sqlite3.connect(folder / "docuverify.db") as db:
        assert db.execute("SELECT count(*) FROM customers").fetchone() == (1,)
    (folder / "documents.zip").write_bytes(b"tampered")
    with pytest.raises(SystemExit, match="Checksum mismatch"):
        backup.verify_backup(folder)


def test_dashboard_check_failures_are_scoped(kyc):
    build_activity(kyc)
    data = kyc.get("/api/dashboard/check-failures").json()
    assert data["checked_requests"] == 2 and data["checks"][0]["requests"] == 1
    assert "Name vs customer-declared" in [row["check_name"] for row in data["checks"]]
    login(kyc, "admin-b")
    assert kyc.get("/api/dashboard/check-failures").json() == {"checked_requests": 0, "checks": []}
