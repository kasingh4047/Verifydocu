import sqlite3
from datetime import datetime, timedelta

import pytest
from sqlalchemy import update
from sqlalchemy.orm import Session

from app.models import KycRequest
from app.models.kyc import utcnow
from test_bank_portal import client, login  # noqa: F401
from test_kyc_management import kyc, post  # noqa: F401
from test_migration_0004 import alembic
from test_review_compliance import decide, put, settings_payload, verified_request
from test_verification_engine import drain, submit


def fetch(kyc, record):
    return kyc.get(f"/api/kyc-requests/{record['id']}").json()


def hours_allowed(kyc, record):
    """The stored time limit, in hours."""
    with Session(kyc.app.state.engine) as db:
        stored = db.get(KycRequest, record["id"])
        return (stored.review_due_at - stored.review_started_at) / timedelta(hours=1)


def backdate(kyc, record, hours):
    """Pretend the customer submitted this many hours earlier."""
    with Session(kyc.app.state.engine) as db:
        stored = db.get(KycRequest, record["id"])
        shift = timedelta(hours=hours)
        db.execute(update(KycRequest).where(KycRequest.id == record["id"]).values(
            review_started_at=stored.review_started_at - shift, review_due_at=stored.review_due_at - shift))
        db.commit()


def references(kyc, **params):
    return [item["reference"] for item in kyc.get("/api/review-queue", params=params).json()["items"]]


def test_status_moves_from_on_time_to_due_soon_to_overdue(kyc):
    record, _, _ = verified_request(kyc)
    assert record["priority"] == "NORMAL" and record["sla_status"] == "ON_TIME" and hours_allowed(kyc, record) == 24
    backdate(kyc, record, 17)
    assert fetch(kyc, record)["sla_status"] == "ON_TIME"
    backdate(kyc, record, 2)  # 19 of 24 hours used: inside the last quarter
    assert fetch(kyc, record)["sla_status"] == "DUE_SOON"
    backdate(kyc, record, 6)
    late = fetch(kyc, record)
    assert late["sla_status"] == "OVERDUE" and datetime.fromisoformat(late["sla_due_at"]) < utcnow()


def test_clock_runs_while_unassigned_and_stops_at_the_decision(kyc):
    unassigned, _, _ = verified_request(kyc, reviewer=None, mobile="9876500003")
    assert unassigned["status"] == "VERIFICATION_IN_PROGRESS" and unassigned["sla_status"] == "ON_TIME"
    due = unassigned["sla_due_at"]
    login(kyc, "admin-a")
    assigned = post(kyc, f"/api/kyc-requests/{unassigned['id']}/assign", {"reviewer_id": "review-a", "version": unassigned["version"]}).json()
    assert assigned["status"] == "PENDING_REVIEW" and assigned["sla_due_at"] == due  # assignment does not restart the clock
    login(kyc, "review-a")
    rejected = decide(kyc, assigned, "REJECTED", reason="Document is not acceptable.").json()
    assert rejected["status"] == "REJECTED" and rejected["sla_status"] is None and rejected["sla_due_at"] is None


def test_correction_pauses_and_resubmission_restarts_the_clock(kyc):
    record, portal, _ = verified_request(kyc)
    backdate(kyc, record, 30)
    login(kyc, "review-a")
    returned = decide(kyc, fetch(kyc, record), "CORRECTION_REQUIRED", reason="Please confirm your details.").json()
    assert returned["status"] == "CORRECTION_REQUIRED" and returned["sla_status"] is None
    submit(portal)
    drain(kyc.app)
    assert fetch(kyc, record)["sla_status"] == "ON_TIME"


def test_queue_overdue_and_due_soon_views_and_deadline_sort(kyc):
    on_time, _, _ = verified_request(kyc, mobile="9876500001")
    soon, _, _ = verified_request(kyc, mobile="9876500002")
    late, _, _ = verified_request(kyc, mobile="9876500003")
    backdate(kyc, soon, 20)
    backdate(kyc, late, 25)
    login(kyc, "admin-a")
    counts = kyc.get("/api/review-queue").json()["counts"]
    assert counts["overdue"] == 1 and counts["due_soon"] == 1 and counts["pending_review"] == 3
    assert references(kyc, view="overdue") == [late["reference"]]
    assert references(kyc, view="due_soon") == [soon["reference"]]
    assert references(kyc, sort="deadline") == [late["reference"], soon["reference"], on_time["reference"]]
    login(kyc, "admin-b")
    assert kyc.get("/api/review-queue").json()["counts"]["overdue"] == 0  # other banks see nothing


def test_priority_change_recalculates_from_the_original_start(kyc):
    record, _, _ = verified_request(kyc)
    backdate(kyc, record, 5)
    login(kyc, "admin-a")
    urgent = post(kyc, f"/api/kyc-requests/{record['id']}/priority", {"priority": "URGENT", "version": fetch(kyc, record)["version"]}).json()
    assert hours_allowed(kyc, record) == 4 and urgent["sla_status"] == "OVERDUE"  # submitted 5 hours ago


def test_bank_settings_apply_to_new_submissions_only(kyc):
    existing, _, _ = verified_request(kyc, mobile="9876500001")
    login(kyc, "admin-a")
    current = kyc.get("/api/settings").json()
    assert [current[f"sla_{name}_hours"] for name in ("urgent", "high", "normal", "low")] == [4, 8, 24, 72]
    for bad in ({"sla_urgent_hours": 0}, {"sla_low_hours": 721}, {"sla_urgent_hours": 12}):  # 12 h urgent exceeds 8 h high
        assert put(kyc, "/api/settings", settings_payload(current, **bad)).status_code == 422
    assert put(kyc, "/api/settings", settings_payload(current, sla_normal_hours=48)).status_code == 200
    change = kyc.get("/api/audit-events", params={"action": "SETTINGS_UPDATED"}).json()["items"][0]["details"]["changes"]
    assert change == {"sla_normal_hours": {"from": 24, "to": 48}}
    new, _, _ = verified_request(kyc, mobile="9876500002")
    assert hours_allowed(kyc, existing) == 24 and hours_allowed(kyc, new) == 48


@pytest.mark.parametrize("status, expected", [
    ("PENDING_REVIEW", ("2025-02-03 04:05:06", "2025-02-03 12:05:06")), ("APPROVED", (None, None))])
def test_migration_gives_open_reviews_a_deadline_and_keeps_related_rows(tmp_path, status, expected):
    db_path = tmp_path / "sla.db"
    alembic(db_path, "upgrade", "0009_upload_quality")
    with sqlite3.connect(db_path) as db:
        db.execute("INSERT INTO banks (id, name) VALUES ('bank', 'Synthetic Bank')")
        db.execute("INSERT INTO users (id, username, password_hash, role, bank_id, is_active) VALUES ('admin', 'admin', 'hash', 'BANK_ADMIN', 'bank', 1)")
        db.execute("INSERT INTO customers (id, reference, bank_id, full_name, normalized_name, mobile, status, created_at, updated_at, version) "
                   "VALUES ('cust', 'CUS-AAAAAAAA', 'bank', 'S', 's', '+919876543210', 'ACTIVE', '2025-01-01 00:00:00', '2025-01-01 00:00:00', 1)")
        db.execute("INSERT INTO kyc_requests (id, reference, bank_id, customer_id, created_by, priority, required_documents, status, status_changed_at, "
                   "checks_failed, checks_flagged, created_at, updated_at, version) VALUES ('req', 'KYC-250101-AAAAAA', 'bank', 'cust', 'admin', 'HIGH', "
                   "'[\"PAN_CARD\"]', ?, '2025-02-03 09:00:00', 0, 0, '2025-01-01 00:00:00', '2025-01-01 00:00:00', 2)", (status,))
        db.execute("INSERT INTO review_comments (id, bank_id, request_id, author_id, body, created_at) "
                   "VALUES ('note', 'bank', 'req', 'admin', 'Keep me', '2025-02-03 09:00:00')")
        db.execute("INSERT INTO audit_events (id, actor_type, bank_id, action, entity_type, entity_id, to_status, outcome, created_at) "
                   "VALUES ('e1', 'CUSTOMER', 'bank', 'STATUS_CHANGED', 'KYC_REQUEST', 'req', 'DOCUMENTS_SUBMITTED', 'SUCCESS', '2025-02-03 04:05:06')")
    alembic(db_path, "upgrade", "head")
    with sqlite3.connect(db_path) as db:
        stored = db.execute("SELECT review_started_at, review_due_at FROM kyc_requests").fetchone()
        assert tuple(value and value.split(".")[0] for value in stored) == expected
        assert db.execute("SELECT COUNT(*) FROM review_comments").fetchone() == (1,)
    alembic(db_path, "downgrade", "0009_upload_quality")
    with sqlite3.connect(db_path) as db:
        assert "review_due_at" not in {row[1] for row in db.execute("PRAGMA table_info(kyc_requests)")}
        assert db.execute("SELECT COUNT(*) FROM review_comments").fetchone() == (1,)
