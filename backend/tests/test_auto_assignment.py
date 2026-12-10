import sqlite3

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models import AuditEvent, KycRequest, User
from app.services.assignment import assign_waiting_requests
from app.verification import jobs
from test_bank_portal import HEADERS, client, login  # noqa: F401
from test_kyc_management import kyc, post  # noqa: F401
from test_migration_0004 import alembic
from test_review_compliance import decide, put, settings_payload, verified_request
from test_verification_engine import drain, submit


def patch_user(kyc, user_id, **changes):
    return kyc.patch(f"/api/users/{user_id}", json=changes, headers=HEADERS)


def set_users(kyc, user_ids, **values):
    with Session(kyc.app.state.engine) as db:
        db.execute(update(User).where(User.id.in_(user_ids)).values(**values))
        db.commit()


def submitted(kyc, number, reviewer=None):
    """A request the customer submitted and whose checks finished; unassigned until submission by default."""
    return verified_request(kyc, reviewer=reviewer, auto_assign=True, mobile=f"98765000{number:02}")


def fetch(kyc, record):
    login(kyc, "admin-a")
    return kyc.get(f"/api/kyc-requests/{record['id']}").json()


def sweep(kyc):
    with Session(kyc.app.state.engine) as db:
        assigned = assign_waiting_requests(db)
        jobs.route_waiting_requests(db)
        return assigned


def test_submission_assigns_the_reviewer_with_the_fewest_open_requests(kyc):
    submitted(kyc, 1, reviewer="review-a")
    second, _, _ = submitted(kyc, 2)
    assert second["assigned_reviewer_id"] == "review-other" and second["status"] == "PENDING_REVIEW"
    third, _, _ = submitted(kyc, 3)  # one each: the tie goes by name
    fourth, _, _ = submitted(kyc, 4)
    assert [third["assigned_reviewer_id"], fourth["assigned_reviewer_id"]] == ["review-a", "review-other"]
    login(kyc, "review-a")  # closed requests no longer count
    assert decide(kyc, third, "REJECTED", reason="Document is not acceptable.").status_code == 200
    assert submitted(kyc, 5)[0]["assigned_reviewer_id"] == "review-a"


def test_automatic_assignment_is_audited_and_notifies_the_reviewer_once(kyc):
    record, _, _ = submitted(kyc, 1)
    event = next(item for item in kyc.get(f"/api/kyc-requests/{record['id']}/history").json() if item["action"] == "REVIEWER_ASSIGNED")
    assert event["actor_type"] == "SYSTEM" and event["actor_id"] is None and event["to_reviewer_id"] == "review-a"
    assert event["from_reviewer_id"] is None and event["details"] == {"automatic": True}
    login(kyc, "review-a")
    notices = [item["kind"] for item in kyc.get("/api/notifications").json()["items"] if item["request_id"] == record["id"]]
    assert notices.count("ASSIGNED") == 1


def test_existing_reviewer_is_kept_on_submission_and_after_a_correction(kyc):
    record, portal, _ = submitted(kyc, 1, reviewer="review-other")
    assert record["assigned_reviewer_id"] == "review-other"
    login(kyc, "review-other")
    assert decide(kyc, record, "CORRECTION_REQUIRED", reason="Please confirm your details.").status_code == 200
    set_users(kyc, ["review-other"], is_available=False)  # away reviewers keep the requests they have
    submit(portal)
    assert fetch(kyc, record)["assigned_reviewer_id"] == "review-other"


def test_resubmission_moves_on_from_a_deactivated_reviewer(kyc):
    record, portal, _ = submitted(kyc, 1, reviewer="review-other")
    login(kyc, "review-other")
    decide(kyc, record, "CORRECTION_REQUIRED", reason="Please confirm your details.")
    set_users(kyc, ["review-other"], is_active=False)
    submit(portal)
    assert fetch(kyc, record)["assigned_reviewer_id"] == "review-a"


def test_only_available_signed_in_reviewers_of_the_same_bank_are_chosen(kyc):
    set_users(kyc, ["review-a"], is_available=False)
    set_users(kyc, ["review-other"], must_change_password=True)
    record, _, _ = submitted(kyc, 1)  # bank B's reviewer and the inactive one are never used
    assert record["assigned_reviewer_id"] is None and record["status"] == "VERIFICATION_IN_PROGRESS"
    assert sweep(kyc) == 0
    set_users(kyc, ["review-a"], is_available=True)
    assert sweep(kyc) == 1
    assert fetch(kyc, record)["assigned_reviewer_id"] == "review-a" and fetch(kyc, record)["status"] == "PENDING_REVIEW"
    assert sweep(kyc) == 0


def test_the_setting_turns_assignment_off_and_on(kyc):
    login(kyc, "admin-a")
    current = kyc.get("/api/settings").json()
    assert current["auto_assign_reviewers"] is True
    saved = put(kyc, "/api/settings", settings_payload(current, auto_assign_reviewers=False))
    assert saved.status_code == 200 and saved.json()["auto_assign_reviewers"] is False
    record, _, _ = submitted(kyc, 1)
    assert record["assigned_reviewer_id"] is None and sweep(kyc) == 0
    login(kyc, "admin-a")
    put(kyc, "/api/settings", settings_payload(saved.json(), auto_assign_reviewers=True))
    assert sweep(kyc) == 1


def test_a_request_staff_unassigned_is_left_for_staff(kyc):
    set_users(kyc, ["review-a", "review-other"], is_available=False)
    record, _, _ = submitted(kyc, 1)
    with Session(kyc.app.state.engine) as db:  # checks still running, so staff may unassign
        db.execute(update(KycRequest).where(KycRequest.id == record["id"]).values(status="DOCUMENTS_SUBMITTED"))
        db.commit()
    for reviewer in ("review-a", None):
        record = fetch(kyc, record)
        assert post(kyc, f"/api/kyc-requests/{record['id']}/assign", {"reviewer_id": reviewer, "version": record["version"]}).status_code == 200
    set_users(kyc, ["review-a"], is_available=True)
    assert sweep(kyc) == 0 and fetch(kyc, record)["assigned_reviewer_id"] is None


def test_reviewers_set_their_own_availability(kyc):
    login(kyc, "review-a")
    assert kyc.get("/api/auth/me").json()["is_available"] is True
    for _ in range(2):  # repeating the same choice records nothing new
        assert put(kyc, "/api/auth/availability", {"is_available": False}).status_code == 204
    assert kyc.get("/api/auth/me").json()["is_available"] is False
    assert kyc.put("/api/auth/availability", json={"is_available": True}).status_code == 403  # no Origin header
    assert submitted(kyc, 1)[0]["assigned_reviewer_id"] == "review-other"
    login(kyc, "exec-a")
    assert put(kyc, "/api/auth/availability", {"is_available": False}).status_code == 409
    with Session(kyc.app.state.engine) as db:
        assert len(db.scalars(select(AuditEvent).where(AuditEvent.action == "REVIEWER_AWAY")).all()) == 1


def test_admins_see_and_change_reviewer_availability(kyc):
    login(kyc, "admin-a")
    assert patch_user(kyc, "review-a", is_available=False).json()["is_available"] is False
    assert {item["username"]: item["is_available"] for item in kyc.get("/api/kyc-requests/reviewers").json()} == {"review-a": False, "review-other": True}
    assert patch_user(kyc, "exec-a", is_available=False).status_code == 409
    assert patch_user(kyc, "review-b", is_available=False).status_code == 404  # another bank
    login(kyc, "review-other")
    assert patch_user(kyc, "review-a", is_available=True).status_code == 403


def test_migration_adds_defaults_and_downgrades(tmp_path):
    db_path = tmp_path / "assign.db"
    alembic(db_path, "upgrade", "0010_review_sla")
    with sqlite3.connect(db_path) as db:
        db.execute("INSERT INTO banks (id, name) VALUES ('bank', 'Synthetic Bank')")
        db.execute("INSERT INTO users (id, username, password_hash, role, bank_id, is_active) VALUES ('r', 'r', 'hash', 'BANK_REVIEWER', 'bank', 1)")
    alembic(db_path, "upgrade", "head")
    with sqlite3.connect(db_path) as db:
        assert db.execute("SELECT is_available FROM users").fetchall() == [(1,)]
        assert "auto_assign_reviewers" in {row[1] for row in db.execute("PRAGMA table_info(bank_settings)")}
    alembic(db_path, "downgrade", "0010_review_sla")
    with sqlite3.connect(db_path) as db:
        assert db.execute("SELECT username, is_active FROM users").fetchall() == [("r", 1)]
