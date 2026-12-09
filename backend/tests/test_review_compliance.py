import sqlite3
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models import AuditEvent, Customer, DeletionRequest, DocumentVersion, KycRequest, ReviewDecision, SystemMarker
from app.models.kyc import utcnow
from samples import text_pdf
from test_bank_portal import HEADERS, PASSWORD, client, create_customer, create_request, login  # noqa: F401
from test_kyc_management import DETAILS, issue_link, kyc, portal_client, post, transition  # noqa: F401
from test_verification_engine import NAME, PAN_LINES, drain, start, submit, upload


def put(client, path, payload):
    return client.put(path, json=payload, headers=HEADERS)


def patch(client, path, payload):
    return client.patch(path, json=payload, headers=HEADERS)


def verified_request(kyc, lines=PAN_LINES, **options):
    record, portal, _, customer = start(kyc, **options)
    upload(portal, "PAN_CARD", text_pdf(lines), "pan.pdf", "application/pdf")
    submit(portal)
    drain(kyc.app)
    return kyc.get(f"/api/kyc-requests/{record['id']}").json(), portal, customer


def accept_all(kyc, record):
    for document in kyc.get(f"/api/kyc-requests/{record['id']}/documents").json():
        assert post(kyc, f"/api/documents/{document['id']}/status", {"status": "ACCEPTED", "version": document["version"]}).status_code == 200
    return kyc.get(f"/api/kyc-requests/{record['id']}").json()


def decide(kyc, record, decision, reason=None, override=None):
    return post(kyc, f"/api/kyc-requests/{record['id']}/decision",
                {"decision": decision, "reason": reason, "override_reason": override, "version": record["version"]})


# --- review policy -------------------------------------------------------------------------

def test_approval_requires_finished_checks_and_accepted_documents(kyc):
    record, _, _ = verified_request(kyc)
    login(kyc, "review-a")
    review = kyc.get(f"/api/kyc-requests/{record['id']}/review").json()
    assert review["policy"]["verification_complete"] is True and review["policy"]["documents_not_accepted"] == ["PAN_CARD"]
    assert review["policy"]["can_approve"] is False
    assert decide(kyc, record, "APPROVED").status_code == 409
    record = accept_all(kyc, record)
    assert kyc.get(f"/api/kyc-requests/{record['id']}/review").json()["policy"]["can_approve"] is True
    assert decide(kyc, record, "APPROVED", override="Not needed but provided anyway").status_code == 422
    approved = decide(kyc, record, "APPROVED")
    assert approved.status_code == 200 and approved.json()["status"] == "APPROVED"
    history = kyc.get(f"/api/kyc-requests/{record['id']}/review").json()["decisions"]
    assert history[0]["decision"] == "APPROVED" and history[0]["override"] is False and history[0]["reviewer_name"] == "review-a"


def test_mandatory_failures_need_a_documented_override(kyc):
    record, _, _ = verified_request(kyc, lines=["INCOME TAX DEPARTMENT", "ABCPK1234E", "Name: Vikram Unrelated", "DOB: 01/01/1970"])
    login(kyc, "review-a")
    record = accept_all(kyc, record)
    policy = kyc.get(f"/api/kyc-requests/{record['id']}/review").json()["policy"]
    assert {item["check_id"] for item in policy["mandatory_failures"]} >= {"matching.name_declared", "matching.dob_declared"}
    assert policy["can_approve"] is False and policy["can_approve_with_override"] is True
    blocked = decide(kyc, record, "APPROVED")
    assert blocked.status_code == 409 and "override" in blocked.json()["detail"]
    assert decide(kyc, record, "APPROVED", override="too short").status_code == 409
    # Via the generic status endpoint there is no override path.
    assert transition(kyc, record, "APPROVED").status_code == 409

    login(kyc, "admin-a")
    current = kyc.get("/api/settings").json()
    assert put(kyc, "/api/settings", {**{k: current[k] for k in current if not k.endswith("_options") and k != "updated_at"}, "allow_override": False}).status_code == 200
    login(kyc, "review-a")
    assert "does not allow overrides" in decide(kyc, record, "APPROVED", override="Verified in branch with original documents.").json()["detail"]
    login(kyc, "admin-a")
    current = kyc.get("/api/settings").json()
    put(kyc, "/api/settings", {**{k: current[k] for k in current if not k.endswith("_options") and k != "updated_at"}, "allow_override": True})

    login(kyc, "review-a")
    reason = "Name change confirmed with gazette notification seen in branch."
    approved = decide(kyc, record, "APPROVED", override=reason)
    assert approved.status_code == 200, approved.text
    with Session(kyc.app.state.engine) as db:
        decision = db.scalars(select(ReviewDecision)).one()
        assert decision.override and decision.override_reason == reason and "matching.name_declared" in decision.overridden_checks
        event = db.scalars(select(AuditEvent).where(AuditEvent.action == "REVIEW_DECISION")).one()
        assert event.details["override"] is True and reason not in str(event.details)


def test_reject_and_correction_need_reasons_and_only_the_assigned_reviewer_decides(kyc):
    record, _, _ = verified_request(kyc)
    login(kyc, "review-a")
    assert decide(kyc, record, "REJECTED").status_code == 422
    assert decide(kyc, record, "REJECTED", reason="short").status_code == 422
    assert decide(kyc, record, "CORRECTION_REQUIRED", reason="fix").status_code == 422
    for user in ("admin-a", "exec-a"):
        login(kyc, user)
        assert decide(kyc, record, "REJECTED", reason="Staff cannot record review decisions.").status_code == 403
    login(kyc, "review-other")
    assert decide(kyc, record, "REJECTED", reason="Not my case but trying anyway.").status_code == 404
    login(kyc, "review-a")
    rejected = decide(kyc, record, "REJECTED", reason="Document appears to belong to a different person.")
    assert rejected.status_code == 200 and rejected.json()["status"] == "REJECTED"
    assert post(kyc, f"/api/kyc-requests/{record['id']}/comments", {"body": "Escalated to compliance."}).status_code == 200
    login(kyc, "auditor-a")
    assert post(kyc, f"/api/kyc-requests/{record['id']}/comments", {"body": "Auditors are read-only"}).status_code == 403
    review = kyc.get(f"/api/kyc-requests/{record['id']}/review").json()
    assert review["comments"][0]["body"] == "Escalated to compliance." and review["decisions"][0]["decision"] == "REJECTED"


# --- verification queue -----------------------------------------------------------------------

def test_queue_views_counts_sorting_and_scope(kyc):
    clean, _, _ = verified_request(kyc, mobile="9876500001")
    failing, _, _ = verified_request(kyc, lines=["INCOME TAX DEPARTMENT", "ABCPK1234E", "Name: Vikram Unrelated"], mobile="9876500002")
    unassigned, _, _ = verified_request(kyc, reviewer=None, mobile="9876500003")
    login(kyc, "admin-a")
    urgent = post(kyc, f"/api/kyc-requests/{failing['id']}/priority", {"priority": "URGENT", "version": failing["version"]}).json()

    queue = kyc.get("/api/review-queue", params={"view": "pending_review"}).json()
    assert queue["counts"]["pending_review"] == 2 and queue["counts"]["unassigned"] == 1 and queue["counts"]["failed_checks"] == 1
    assert queue["counts"]["high_priority"] == 1
    assert [item["reference"] for item in queue["items"]] == [urgent["reference"], clean["reference"]]  # priority first
    assert queue["items"][0]["checks_failed"] > 0 and queue["items"][0]["status_changed_at"]
    assert [item["reference"] for item in kyc.get("/api/review-queue", params={"view": "failed_checks"}).json()["items"]] == [failing["reference"]]
    assert [item["reference"] for item in kyc.get("/api/review-queue", params={"view": "unassigned"}).json()["items"]] == [unassigned["reference"]]
    assert kyc.get("/api/review-queue", params={"view": "pending_review", "search": clean["reference"].lower()}).json()["total"] == 1
    assert kyc.get("/api/review-queue", params={"view": "nonsense"}).status_code == 422

    login(kyc, "review-a")
    mine = kyc.get("/api/review-queue", params={"view": "mine"}).json()
    assert mine["total"] == 2 and mine["counts"]["unassigned"] == 0  # reviewers only see their assignments
    login(kyc, "admin-b")
    assert kyc.get("/api/review-queue", params={"view": "all"}).json()["total"] == 0


# --- audit -------------------------------------------------------------------------------------

def test_login_logout_failures_are_audited_and_rate_limited(kyc):
    anonymous = TestClient(kyc.app)
    for _ in range(3):
        assert anonymous.post("/api/auth/login", json={"username": "admin-a", "password": "wrong-password-123"}, headers=HEADERS).status_code == 401
    login(kyc, "admin-a")
    kyc.post("/api/auth/logout", headers=HEADERS)
    login(kyc, "admin-a")
    events = kyc.get("/api/audit-events", params={"page_size": 50}).json()
    actions = [item["action"] for item in events["items"]]
    assert actions.count("LOGIN_FAILED") == 3 and "LOGIN_SUCCEEDED" in actions and "LOGOUT" in actions
    failed = next(item for item in events["items"] if item["action"] == "LOGIN_FAILED")
    assert failed["outcome"] == "FAILURE" and failed["ip_address"] == "testclient" and failed["signed"] is True
    assert "wrong-password" not in str(events)
    assert kyc.get("/api/audit-events", params={"outcome": "FAILURE"}).json()["total"] == 3

    limited = TestClient(kyc.app)
    codes = [limited.post("/api/auth/login", json={"username": "review-a", "password": "nope-nope-nope"}, headers=HEADERS).status_code for _ in range(11)]
    assert codes[:10] == [401] * 10 and codes[10] == 429
    # The correct password is also refused while the limit applies.
    assert limited.post("/api/auth/login", json={"username": "review-a", "password": PASSWORD}, headers=HEADERS).status_code == 429
    assert TestClient(kyc.app).post("/api/auth/login", json={"username": "admin-b", "password": PASSWORD}, headers=HEADERS).status_code == 204


def test_audit_events_are_immutable_signed_and_scoped(kyc):
    login(kyc, "admin-a")
    create_customer(kyc)
    report = post(kyc, "/api/audit-events/verify", {}).json()
    assert report["verified"] > 0 and report["invalid"] == 0

    with Session(kyc.app.state.engine) as db:
        event = db.scalars(select(AuditEvent).where(AuditEvent.action == "CUSTOMER_CREATED")).one()
        event.action = "TAMPERED"
        with pytest.raises(PermissionError):
            db.commit()
    database = kyc.app.state.settings.database_url.removeprefix("sqlite:///")
    with sqlite3.connect(database) as raw:
        for statement in ("UPDATE audit_events SET action = 'X'", "DELETE FROM audit_events"):
            with pytest.raises(sqlite3.IntegrityError, match="audit events"):
                raw.execute(statement)
        # Simulate a privileged attacker who disables the trigger and edits a row directly.
        raw.execute("DROP TRIGGER audit_events_immutable")
        raw.execute("UPDATE audit_events SET action = 'TAMPERED' WHERE action = 'CUSTOMER_CREATED'")
    tampered = post(kyc, "/api/audit-events/verify", {}).json()
    assert tampered["invalid"] == 1 and len(tampered["invalid_event_ids"]) == 1

    for user, expected in (("auditor-a", 200), ("review-a", 403), ("exec-a", 403), ("customer", 403)):
        login(kyc, user)
        assert kyc.get("/api/audit-events").status_code == expected
    login(kyc, "admin-b")
    assert all(item["action"] != "CUSTOMER_CREATED" for item in kyc.get("/api/audit-events", params={"page_size": 100}).json()["items"])
    login(kyc, "super")
    platform = kyc.get("/api/audit-events", params={"page_size": 100}).json()
    assert all(item["action"] in {"LOGIN_SUCCEEDED", "LOGIN_FAILED", "LOGOUT", "AUDIT_INTEGRITY_VERIFIED"} for item in platform["items"])


# --- settings ------------------------------------------------------------------------------------

def settings_payload(current, **changes):
    return {**{key: value for key, value in current.items() if not key.endswith("_options") and key != "updated_at"}, **changes}


def test_settings_validation_audit_and_effect_on_verification(kyc):
    login(kyc, "admin-a")
    current = kyc.get("/api/settings").json()
    assert current["document_download_roles"] == ["BANK_ADMIN", "BANK_REVIEWER"] and current["allow_override"] is True
    for bad in ({"document_download_roles": ["SUPER_ADMIN"]}, {"name_match_warn": 0.95, "name_match_pass": 0.9},
                {"audit_retention_days": 30}, {"mandatory_checks": ["made.up"]}, {"unknown": 1}):
        assert put(kyc, "/api/settings", settings_payload(current, **bad)).status_code == 422
    assert put(kyc, "/api/settings", settings_payload(current)).status_code == 409  # nothing changed
    updated = put(kyc, "/api/settings", settings_payload(current, name_match_pass=0.6, name_match_warn=0.5,
                                                          document_download_roles=["BANK_ADMIN", "KYC_EXECUTIVE"]))
    assert updated.status_code == 200 and updated.json()["version"] == current["version"] + 1
    assert put(kyc, "/api/settings", settings_payload(current, expiry_warning_days=10)).status_code == 409  # stale version
    event = kyc.get("/api/audit-events", params={"action": "SETTINGS_UPDATED"}).json()["items"][0]
    assert event["details"]["changes"]["name_match_pass"] == {"from": 0.9, "to": 0.6}
    for user, status in (("exec-a", 403), ("auditor-a", 403)):
        login(kyc, user)
        assert put(kyc, "/api/settings", settings_payload(current)).status_code == status
    assert kyc.get("/api/settings").status_code == 200  # read-only access for bank members

    # Thresholds reach the engine: "Synthetic Persn" now passes at the bank's lower threshold.
    record, _, _ = verified_request(kyc, lines=["INCOME TAX DEPARTMENT", "ABCPK1234E", "Name: Synthetic Persn", "DOB: 17/05/1990"])
    login(kyc, "review-a")
    results = kyc.get(f"/api/kyc-requests/{record['id']}/verification").json()["documents"][0]["results"]
    assert next(item for item in results if item["check_id"] == "matching.name_declared")["status"] == "PASSED"
    document = kyc.get(f"/api/kyc-requests/{record['id']}/documents").json()[0]
    version = document["current_version"]["id"]
    assert document["can_download"] is False
    assert kyc.get(f"/api/documents/{document['id']}/versions/{version}/download").status_code == 403
    login(kyc, "exec-a")
    assert kyc.get(f"/api/documents/{document['id']}/versions/{version}/download").status_code == 200


# --- users and banks ------------------------------------------------------------------------------

def test_bank_user_lifecycle(kyc):
    login(kyc, "admin-a")
    created = post(kyc, "/api/users", {"username": "New.Reviewer", "role": "BANK_REVIEWER"})
    assert created.status_code == 201
    temporary, new_user = created.json()["temporary_password"], created.json()["user"]
    assert new_user["username"] == "new.reviewer" and new_user["must_change_password"] is True and len(temporary) >= 12
    assert post(kyc, "/api/users", {"username": "new.reviewer", "role": "AUDITOR"}).status_code == 409
    assert post(kyc, "/api/users", {"username": "x", "role": "SUPER_ADMIN"}).status_code == 422

    person = TestClient(kyc.app)
    assert person.post("/api/auth/login", json={"username": "new.reviewer", "password": temporary}, headers=HEADERS).status_code == 204
    assert person.get("/api/auth/me").json()["must_change_password"] is True
    assert person.get("/api/kyc-requests").status_code == 403  # blocked until the password is changed
    assert person.post("/api/auth/password", json={"current_password": "wrong", "new_password": "a-new-strong-password"}, headers=HEADERS).status_code == 422
    assert person.post("/api/auth/password", json={"current_password": temporary, "new_password": "short"}, headers=HEADERS).status_code == 422
    assert person.post("/api/auth/password", json={"current_password": temporary, "new_password": "a-new-strong-password"}, headers=HEADERS).status_code == 204
    assert person.get("/api/kyc-requests").status_code == 200

    assert patch(kyc, f"/api/users/{new_user['id']}", {"role": "AUDITOR"}).json()["role"] == "AUDITOR"
    assert person.get("/api/kyc-requests").status_code == 401  # role change revoked the session
    assert patch(kyc, f"/api/users/{new_user['id']}", {"is_active": False}).json()["is_active"] is False
    assert person.post("/api/auth/login", json={"username": "new.reviewer", "password": "a-new-strong-password"}, headers=HEADERS).status_code == 401
    reset = post(kyc, f"/api/users/{new_user['id']}/reset-password", {}).json()
    assert reset["user"]["must_change_password"] is True and reset["temporary_password"] != temporary

    assert patch(kyc, "/api/users/admin-a", {"role": "AUDITOR"}).status_code == 409   # no self-demotion
    assert patch(kyc, "/api/users/admin-a", {"is_active": False}).status_code == 409
    assert patch(kyc, "/api/users/admin-b", {"is_active": False}).status_code == 404  # other bank
    actions = [item["action"] for item in kyc.get("/api/audit-events", params={"entity_id": new_user["id"]}).json()["items"]]
    assert {"USER_CREATED", "ROLE_CHANGED", "USER_DEACTIVATED", "PASSWORD_RESET", "PASSWORD_CHANGED"} <= set(actions)
    for user in ("exec-a", "review-a", "auditor-a"):
        login(kyc, user)
        assert kyc.get("/api/users").status_code == 403


def test_last_admin_is_protected_and_super_admin_provisions_banks(kyc):
    login(kyc, "super")
    bank = post(kyc, "/api/platform/banks", {"name": "Synthetic Bank C"})
    assert bank.status_code == 201
    assert post(kyc, "/api/platform/banks", {"name": "Synthetic Bank C"}).status_code == 409
    admin = post(kyc, f"/api/platform/banks/{bank.json()['id']}/admins", {"username": "admin-c"}).json()
    assert admin["user"]["role"] == "BANK_ADMIN"
    assert kyc.get("/api/kyc-requests").status_code == 403  # the super admin never reads bank data
    login(kyc, "admin-a")
    assert post(kyc, "/api/platform/banks", {"name": "Not allowed"}).status_code == 403

    second = TestClient(kyc.app)
    assert second.post("/api/auth/login", json={"username": "admin-c", "password": admin["temporary_password"]}, headers=HEADERS).status_code == 204
    second.post("/api/auth/password", json={"current_password": admin["temporary_password"], "new_password": "bank-c-admin-password"}, headers=HEADERS)
    assert [item["username"] for item in second.get("/api/users").json()] == ["admin-c"]
    assert second.patch(f"/api/users/{admin['user']['id']}", json={"is_active": False}, headers=HEADERS).status_code == 409
    other = second.post("/api/users", json={"username": "admin-c2", "role": "BANK_ADMIN"}, headers=HEADERS).json()
    # With a second admin, demoting one is allowed; demoting the last remaining one is not.
    assert second.patch(f"/api/users/{other['user']['id']}", json={"role": "AUDITOR"}, headers=HEADERS).status_code == 200


# --- erasure and retention --------------------------------------------------------------------------

def test_erasure_needs_a_second_admin_closed_requests_and_retention(kyc):
    record, _, customer = verified_request(kyc)
    login(kyc, "exec-a")
    requested = post(kyc, "/api/compliance/erasure-requests", {"customer_id": customer["id"], "reason": "Customer withdrew consent by letter."})
    assert requested.status_code == 201
    assert post(kyc, "/api/compliance/erasure-requests", {"customer_id": customer["id"], "reason": "Duplicate request for erasure."}).status_code == 409
    item = requested.json()
    login(kyc, "admin-a")
    blocked = post(kyc, f"/api/compliance/erasure-requests/{item['id']}/decision", {"approve": True, "version": item["version"]})
    assert blocked.status_code == 409 and "open KYC requests" in blocked.json()["detail"]
    current = kyc.get(f"/api/kyc-requests/{record['id']}").json()
    assert post(kyc, f"/api/kyc-requests/{record['id']}/cancel", {"version": current["version"], "reason": "Customer withdrew"}).status_code == 200
    approved = post(kyc, f"/api/compliance/erasure-requests/{item['id']}/decision", {"approve": True, "version": item["version"]}).json()
    assert approved["status"] == "COMPLETED" and approved["outcome"]["document_files_erased"] == 1

    with Session(kyc.app.state.engine) as db:
        erased = db.get(Customer, customer["id"])
        assert erased.full_name == "Erased customer" and erased.email is None and erased.status == "INACTIVE" and not erased.mobile.startswith("+91")
        assert all(version.storage_key is None for version in db.scalars(select(DocumentVersion)))
    assert list(kyc.app.state.document_store.root.rglob("*.bin")) == []
    assert NAME not in str(kyc.get(f"/api/kyc-requests/{record['id']}/verification").json())
    assert kyc.get(f"/api/kyc-requests/{record['id']}/applicant").json() is None
    actions = [event["action"] for event in kyc.get("/api/audit-events", params={"entity_id": customer["id"]}).json()["items"]]
    assert {"ERASURE_REQUESTED", "ERASURE_APPROVED", "CUSTOMER_ERASED"} <= set(actions)

    # The same administrator cannot request and approve.
    other = create_customer(kyc, "Other Synthetic", "9876511111", None)
    own = post(kyc, "/api/compliance/erasure-requests", {"customer_id": other["id"], "reason": "Requested at branch counter."}).json()
    assert post(kyc, f"/api/compliance/erasure-requests/{own['id']}/decision", {"approve": True, "version": own["version"]}).status_code == 409


def test_erasure_waits_for_regulatory_retention_after_a_decision(kyc):
    record, _, customer = verified_request(kyc)
    login(kyc, "review-a")
    decide(kyc, accept_all(kyc, record), "APPROVED")
    login(kyc, "exec-a")
    item = post(kyc, "/api/compliance/erasure-requests", {"customer_id": customer["id"], "reason": "Customer closed all accounts."}).json()
    login(kyc, "admin-a")
    approved = post(kyc, f"/api/compliance/erasure-requests/{item['id']}/decision", {"approve": True, "version": item["version"]}).json()
    assert approved["status"] == "APPROVED" and approved["eligible_after"]  # retained for the KYC retention period
    assert post(kyc, "/api/compliance/retention-run", {"execute": True}).json()["erasures_completed"] == 0
    with Session(kyc.app.state.engine) as db:
        # Simulate the retention period elapsing.
        db.execute(update(KycRequest).values(status_changed_at=utcnow() - timedelta(days=2000)))
        db.execute(update(DeletionRequest).values(eligible_after=utcnow() - timedelta(days=1)))
        db.commit()
    preview = post(kyc, "/api/compliance/retention-run", {"execute": False}).json()
    assert preview["erasures_completed"] == 1 and preview["document_files"] == 1
    assert kyc.get(f"/api/customers/{customer['id']}").json()["full_name"] == NAME  # preview changes nothing
    report = post(kyc, "/api/compliance/retention-run", {"execute": True}).json()
    assert report["erasures_completed"] == 1
    assert kyc.get(f"/api/customers/{customer['id']}").json()["full_name"] == "Erased customer"


def test_retention_run_expires_idle_requests_and_purges_old_audit_events(kyc):
    login(kyc, "admin-a")
    idle = create_request(kyc, create_customer(kyc)["id"])
    with Session(kyc.app.state.engine) as db:
        db.execute(update(KycRequest).where(KycRequest.id == idle["id"]).values(status_changed_at=utcnow() - timedelta(days=45)))
        db.add(AuditEvent(actor_type="SYSTEM", bank_id="bank-a", action="OLD_EVENT", entity_type="BANK", entity_id="bank-a",
                          created_at=utcnow() - timedelta(days=3000)))
        db.commit()
    preview = post(kyc, "/api/compliance/retention-run", {}).json()
    assert preview["execute"] is False and preview["requests_expired"] == 1 and preview["audit_events_purged"] == 1
    assert kyc.get(f"/api/kyc-requests/{idle['id']}").json()["status"] == "INITIATED"
    for user in ("exec-a", "auditor-a"):
        login(kyc, user)
        assert post(kyc, "/api/compliance/retention-run", {"execute": True}).status_code == 403
    login(kyc, "admin-a")
    report = post(kyc, "/api/compliance/retention-run", {"execute": True}).json()
    assert report["requests_expired"] == 1 and report["audit_events_purged"] == 1
    expired = kyc.get(f"/api/kyc-requests/{idle['id']}").json()
    assert expired["status"] == "CANCELLED" and expired["status_reason"].startswith("Expired")
    history = kyc.get(f"/api/kyc-requests/{idle['id']}/history").json()
    assert history[-1]["actor_type"] == "SYSTEM"
    with Session(kyc.app.state.engine) as db:
        assert db.scalar(select(AuditEvent).where(AuditEvent.action == "OLD_EVENT")) is None
        assert db.get(SystemMarker, "audit_purge_before:bank-a") is not None
        assert db.scalar(select(AuditEvent).where(AuditEvent.action == "RETENTION_RUN")) is not None
    database = kyc.app.state.settings.database_url.removeprefix("sqlite:///")
    with sqlite3.connect(database) as raw, pytest.raises(sqlite3.IntegrityError):
        raw.execute("DELETE FROM audit_events WHERE action = 'RETENTION_RUN'")  # recent events stay protected
