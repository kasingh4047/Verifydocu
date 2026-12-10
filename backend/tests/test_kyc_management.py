import re
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AuditEvent, KycRequest, OnboardingToken, User
from app.models.kyc import utcnow
from app.security import Role, hash_password, token_digest
from app.services import settings as settings_service, workflow
from app.services.workflow import Actor
from test_bank_portal import HEADERS, PASSWORD, client, create_customer, create_request, login  # noqa: F401


@pytest.fixture
def kyc(client):  # noqa: F811
    with Session(client.app.state.engine) as db:
        hashed = hash_password(PASSWORD)
        db.add_all([
            User(id="exec-a", username="exec-a", password_hash=hashed, role=Role.KYC_EXECUTIVE, bank_id="bank-a", is_active=True),
            User(id="exec-b", username="exec-b", password_hash=hashed, role=Role.KYC_EXECUTIVE, bank_id="bank-b", is_active=True),
            User(id="auditor-a", username="auditor-a", password_hash=hashed, role=Role.AUDITOR, bank_id="bank-a", is_active=True),
        ])
        db.commit()
    return client


def turn_off_auto_assignment(kyc):
    with Session(kyc.app.state.engine) as db:
        settings_service.get_or_create(db, "bank-a").auto_assign_reviewers = False
        db.commit()


def post(client, path, payload):
    return client.post(path, json=payload, headers=HEADERS)


def transition(client, record, status, reason=None):
    return post(client, f"/api/kyc-requests/{record['id']}/status", {"status": status, "version": record["version"], "reason": reason})


def issue_link(client, record):
    response = post(client, f"/api/kyc-requests/{record['id']}/onboarding-link", {"version": record["version"]})
    assert response.status_code == 201, response.text
    return response.json()


def portal_client(app, token=None):
    portal = TestClient(app)
    if token:
        assert portal.post("/api/portal/session", json={"token": token}, headers=HEADERS).status_code == 204
    return portal


DETAILS = {"full_name": "Synthetic Person", "date_of_birth": "1990-05-17", "email": "person@example.com", "address": "12 Synthetic Road, Pune"}


def upload_missing(portal):
    from samples import readable_card
    for index, category in enumerate(portal.get("/api/portal/application").json()["missing_documents"]):
        response = portal.post(f"/api/portal/documents/{category}", content=readable_card(f"{category}-{index}-{id(portal)}", category=category),
                               headers={**HEADERS, "Content-Type": "image/png", "X-File-Name": f"{category}.png"})
        assert response.status_code == 201, response.text


def submit_application(portal):
    upload_missing(portal)
    existing = portal.get("/api/portal/application").json()["details"]
    payload = {**DETAILS, "version": existing["version"]} if existing else DETAILS
    saved = portal.put("/api/portal/application/details", json=payload, headers=HEADERS)
    assert saved.status_code == 200, saved.text
    submitted = portal.post("/api/portal/application/submit", json={"consent": True, "version": saved.json()["details"]["version"]}, headers=HEADERS)
    assert submitted.status_code == 200, submitted.text
    return submitted.json()


# --- workflow engine (unit) -------------------------------------------------------

def test_workflow_transition_table_rules():
    assert workflow.allowed_targets("DRAFT", Actor.STAFF) == ["INITIATED", "CANCELLED"]
    assert workflow.allowed_targets("AWAITING_DOCUMENTS", Actor.STAFF) == ["CANCELLED"]
    assert workflow.allowed_targets("AWAITING_DOCUMENTS", Actor.CUSTOMER) == ["DOCUMENTS_SUBMITTED"]
    assert set(workflow.allowed_targets("PENDING_REVIEW", Actor.REVIEWER)) == {"APPROVED", "REJECTED", "CORRECTION_REQUIRED"}
    # Automated processing and staff can never approve or reject.
    for status in workflow.TRANSITIONS:
        for actor in (Actor.STAFF, Actor.SYSTEM, Actor.CUSTOMER):
            assert not {"APPROVED", "REJECTED"} & set(workflow.allowed_targets(status, actor))
    assert workflow.allowed_targets("PENDING_REVIEW", Actor.REVIEWER, is_assigned_reviewer=False) == []
    assert workflow.allowed_targets("PENDING_REVIEW", None) == []
    assert workflow.TERMINAL_STATUSES == {"APPROVED", "REJECTED", "CANCELLED"}
    with pytest.raises(Exception, match="not permitted"):
        workflow.ensure_transition("APPROVED", "PENDING_REVIEW", Actor.STAFF)
    with pytest.raises(Exception, match="reason is required"):
        workflow.ensure_transition("PENDING_REVIEW", "REJECTED", Actor.REVIEWER)
    with pytest.raises(Exception, match="Assign a reviewer"):
        workflow.ensure_transition("DOCUMENTS_SUBMITTED", "PENDING_REVIEW", Actor.STAFF, has_reviewer=False)
    workflow.ensure_transition("PENDING_REVIEW", "CORRECTION_REQUIRED", Actor.REVIEWER, reason="Upload a clearer copy")


# --- customers -----------------------------------------------------------------------

def test_customer_reference_filters_sorting_and_kyc_history(kyc):
    login(kyc, "exec-a")
    zara = create_customer(kyc, "Zara Synthetic", "9876543210", None)
    amit = create_customer(kyc, "Amit Synthetic", "9876543211", None)
    assert re.fullmatch(r"CUS-[0-9A-HJKMNP-TV-Z]{8}", zara["reference"])
    assert zara["kyc_status"] is None and zara["request_count"] == 0
    create_request(kyc, amit["id"])

    names = lambda **params: [item["full_name"] for item in kyc.get("/api/customers", params=params).json()["items"]]  # noqa: E731
    assert names(sort="full_name", order="asc") == ["Amit Synthetic", "Zara Synthetic"]
    assert names(sort="full_name", order="desc") == ["Zara Synthetic", "Amit Synthetic"]
    assert names(kyc_status="INITIATED") == ["Amit Synthetic"]
    assert names(kyc_status="NONE") == ["Zara Synthetic"]
    assert names(search=zara["reference"].lower()) == ["Zara Synthetic"]
    assert kyc.get("/api/customers", params={"sort": "mobile"}).status_code == 422
    assert kyc.get("/api/customers", params={"kyc_status": "BOGUS"}).status_code == 422

    put = kyc.put(f"/api/customers/{zara['id']}", json={"full_name": "Zara Synthetic", "mobile": zara["mobile"], "status": "INACTIVE", "version": zara["version"]}, headers=HEADERS)
    assert put.status_code == 200 and put.json()["status"] == "INACTIVE"
    assert names(status="INACTIVE") == ["Zara Synthetic"]

    detail = kyc.get(f"/api/customers/{amit['id']}").json()
    assert detail["kyc_status"] == "INITIATED" and detail["request_count"] == 1
    history = kyc.get("/api/kyc-requests", params={"customer_id": amit["id"]}).json()
    assert history["total"] == 1 and history["items"][0]["customer_reference"] == amit["reference"]

    with Session(kyc.app.state.engine) as db:
        event = db.scalars(select(AuditEvent).where(AuditEvent.entity_id == zara["id"], AuditEvent.action == "CUSTOMER_UPDATED")).one()
        assert event.details == {"fields": ["status"]}  # field names only, never values


# --- KYC requests ----------------------------------------------------------------------

def test_request_creation_with_inline_customer_priority_and_assignments(kyc):
    login(kyc, "exec-a")
    created = post(kyc, "/api/kyc-requests", {
        "new_customer": {"full_name": "Inline Synthetic", "mobile": "9876500001"},
        "required_documents": ["PAN_CARD", "VOTER_ID", "ADDRESS_PROOF"], "priority": "HIGH",
        "assigned_executive_id": "exec-a", "assigned_reviewer_id": "review-a",
    })
    assert created.status_code == 201, created.text
    record = created.json()
    assert re.fullmatch(r"KYC-\d{6}-[0-9A-HJKMNP-TV-Z]{6}", record["reference"])
    assert record["status"] == "INITIATED" and record["priority"] == "HIGH"
    assert record["executive_name"] == "exec-a" and record["reviewer_name"] == "review-a"
    assert record["allowed_transitions"] == ["AWAITING_DOCUMENTS", "CANCELLED"]

    # Duplicate mobile on inline creation rolls back the whole request.
    duplicate = post(kyc, "/api/kyc-requests", {"new_customer": {"full_name": "Other", "mobile": "9876500001"}, "required_documents": ["PAN_CARD"]})
    assert duplicate.status_code == 409
    assert kyc.get("/api/kyc-requests").json()["total"] == 1
    assert post(kyc, "/api/kyc-requests", {"customer_id": record["customer_id"], "new_customer": {"full_name": "X", "mobile": "9876500002"},
                                           "required_documents": ["PAN_CARD"]}).status_code == 422
    for field, value in (("assigned_executive_id", "exec-b"), ("assigned_executive_id", "review-a"), ("assigned_reviewer_id", "exec-a")):
        assert post(kyc, "/api/kyc-requests", {"customer_id": record["customer_id"], "required_documents": ["PAN_CARD"], field: value}).status_code == 422
    assert post(kyc, "/api/kyc-requests", {"customer_id": record["customer_id"], "required_documents": ["PAN_CARD"], "priority": "CRITICAL"}).status_code == 422

    draft = post(kyc, "/api/kyc-requests", {"customer_id": record["customer_id"], "required_documents": ["PASSPORT"], "save_as_draft": True, "priority": "URGENT"}).json()
    assert draft["status"] == "DRAFT"
    edited = kyc.put(f"/api/kyc-requests/{draft['id']}", json={"required_documents": ["PASSPORT", "PAN_CARD"], "priority": "LOW", "version": draft["version"]}, headers=HEADERS).json()
    assert edited["priority"] == "LOW"
    initiated = transition(kyc, edited, "INITIATED")
    assert initiated.status_code == 200 and initiated.json()["status"] == "INITIATED"
    prioritised = post(kyc, f"/api/kyc-requests/{draft['id']}/priority", {"priority": "URGENT", "version": initiated.json()["version"]}).json()
    reassigned = post(kyc, f"/api/kyc-requests/{draft['id']}/assign-executive", {"executive_id": None, "version": prioritised["version"]}).json()
    assert reassigned["executive_name"] is None

    by_priority = kyc.get("/api/kyc-requests", params={"sort": "priority", "order": "desc"}).json()["items"]
    assert [item["priority"] for item in by_priority] == ["URGENT", "HIGH"]
    assert kyc.get("/api/kyc-requests", params={"executive": "me"}).json()["total"] == 1
    assert kyc.get("/api/kyc-requests", params={"executive": "unassigned"}).json()["total"] == 1
    assert kyc.get("/api/kyc-requests", params={"reviewer": "unassigned"}).json()["total"] == 1
    assert kyc.get("/api/kyc-requests", params={"priority": "HIGH"}).json()["total"] == 1
    assert kyc.get("/api/kyc-requests", params={"search": record["reference"]}).json()["total"] == 1

    timeline = kyc.get(f"/api/kyc-requests/{draft['id']}/history").json()
    assert [event["action"] for event in timeline] == ["REQUEST_CREATED", "REQUEST_UPDATED", "STATUS_CHANGED", "PRIORITY_CHANGED", "EXECUTIVE_ASSIGNED"]
    assert all(event["actor_name"] == "exec-a" for event in timeline)
    assert timeline[3]["details"] == {"from": "LOW", "to": "URGENT"}


def test_role_permissions_for_executive_auditor_and_reviewer(kyc):
    login(kyc, "admin-a")
    customer = create_customer(kyc)
    record = create_request(kyc, customer["id"])

    login(kyc, "auditor-a")
    assert kyc.get("/api/kyc-requests").json()["total"] == 1
    assert kyc.get(f"/api/kyc-requests/{record['id']}").json()["allowed_transitions"] == []
    assert kyc.get(f"/api/kyc-requests/{record['id']}/history").status_code == 200
    assert kyc.get("/api/dashboard/summary").status_code == 200
    assert kyc.get("/api/customers").status_code == 403
    assert post(kyc, "/api/kyc-requests", {"customer_id": customer["id"], "required_documents": ["PAN_CARD"]}).status_code == 403
    assert transition(kyc, record, "AWAITING_DOCUMENTS").status_code == 409
    assert post(kyc, f"/api/kyc-requests/{record['id']}/onboarding-link", {"version": record["version"]}).status_code == 403
    assert kyc.get(f"/api/kyc-requests/{record['id']}/onboarding-link").status_code == 403

    login(kyc, "review-a")
    assert post(kyc, "/api/kyc-requests", {"customer_id": customer["id"], "required_documents": ["PAN_CARD"]}).status_code == 403
    assert post(kyc, f"/api/kyc-requests/{record['id']}/priority", {"priority": "HIGH", "version": record["version"]}).status_code == 403

    login(kyc, "exec-b")
    assert kyc.get(f"/api/kyc-requests/{record['id']}").status_code == 404
    assert kyc.get(f"/api/customers/{customer['id']}").status_code == 404
    assert post(kyc, f"/api/kyc-requests/{record['id']}/onboarding-link", {"version": record["version"]}).status_code == 404
    assert kyc.get("/api/kyc-requests/executives").json() == [{"id": "exec-b", "username": "exec-b"}]


def test_review_transitions_require_assignment_and_reasons(kyc):
    turn_off_auto_assignment(kyc)
    login(kyc, "admin-a")
    record = create_request(kyc, create_customer(kyc)["id"])
    link = issue_link(kyc, record)
    record = submit_application(portal_client(kyc.app, link["token"])) and kyc.get(f"/api/kyc-requests/{record['id']}").json()
    assert record["status"] == "VERIFICATION_IN_PROGRESS"  # checks are queued on submission
    assert transition(kyc, record, "PENDING_REVIEW").status_code == 409  # no reviewer yet
    record = post(kyc, f"/api/kyc-requests/{record['id']}/assign", {"reviewer_id": "review-a", "version": record["version"]}).json()
    assert transition(kyc, record, "APPROVED").status_code == 409  # staff cannot approve
    record = transition(kyc, record, "PENDING_REVIEW").json()
    assert post(kyc, f"/api/kyc-requests/{record['id']}/assign", {"reviewer_id": None, "version": record["version"]}).status_code == 409

    login(kyc, "review-other")
    assert transition(kyc, record, "APPROVED").status_code == 404  # not assigned, not visible
    login(kyc, "review-a")
    assert set(kyc.get(f"/api/kyc-requests/{record['id']}").json()["allowed_transitions"]) == {"APPROVED", "REJECTED", "CORRECTION_REQUIRED"}
    assert transition(kyc, record, "REJECTED").status_code == 422
    assert transition(kyc, record, "CORRECTION_REQUIRED", "   ").status_code == 422
    corrected = transition(kyc, record, "CORRECTION_REQUIRED", "Please re-enter your address exactly as on your proof.")
    assert corrected.status_code == 200 and corrected.json()["status_reason"].startswith("Please re-enter")

    portal = portal_client(kyc.app, link["token"])
    view = portal.get("/api/portal/application").json()
    assert view["status"] == "CORRECTION_REQUIRED" and view["can_edit"] is True
    assert view["correction_reason"] == "Please re-enter your address exactly as on your proof."
    resubmitted = submit_application(portal)
    assert resubmitted["status"] == "VERIFICATION_IN_PROGRESS" and resubmitted["correction_reason"] is None

    # Approval policy: checks must have finished and every document must be accepted.
    login(kyc, "review-a")
    assert transition(kyc, kyc.get(f"/api/kyc-requests/{record['id']}").json(), "APPROVED").status_code == 409
    from app.verification.jobs import run_pending
    run_pending(kyc.app.state.engine, kyc.app.state.document_store)
    record = kyc.get(f"/api/kyc-requests/{record['id']}").json()
    assert record["status"] == "PENDING_REVIEW"
    blocked = transition(kyc, record, "APPROVED")
    assert blocked.status_code == 409 and "accepted" in blocked.json()["detail"]
    document = kyc.get(f"/api/kyc-requests/{record['id']}/documents").json()[0]
    assert post(kyc, f"/api/documents/{document['id']}/status", {"status": "ACCEPTED", "version": document["version"]}).status_code == 200
    approved = transition(kyc, record, "APPROVED")
    assert approved.status_code == 200 and approved.json()["allowed_transitions"] == []
    assert transition(kyc, approved.json(), "REJECTED", "late").status_code == 409
    assert portal.get("/api/portal/application").json()["status"] == "APPROVED"


# --- onboarding links and portal ---------------------------------------------------------

def test_onboarding_link_lifecycle_and_storage(kyc):
    login(kyc, "exec-a")
    record = create_request(kyc, create_customer(kyc)["id"])
    assert kyc.get(f"/api/kyc-requests/{record['id']}/onboarding-link").json() == {
        "state": "NONE", "created_at": None, "expires_at": None, "revoked_at": None, "last_used_at": None,
    }
    issued = issue_link(kyc, record)
    assert issued["request"]["status"] == "AWAITING_DOCUMENTS"
    token = issued["token"]
    assert len(token) >= 40
    with Session(kyc.app.state.engine) as db:
        stored = db.scalars(select(OnboardingToken)).all()
        assert [row.token_hash for row in stored] == [token_digest(token)]
        assert token not in str(db.scalars(select(AuditEvent.details)).all())
    status = kyc.get(f"/api/kyc-requests/{record['id']}/onboarding-link").json()
    assert status["state"] == "ACTIVE" and "token" not in status
    assert post(kyc, f"/api/kyc-requests/{record['id']}/onboarding-link", {"version": record["version"]}).status_code == 409  # stale version

    reissued = issue_link(kyc, issued["request"])
    assert reissued["token"] != token
    assert TestClient(kyc.app).post("/api/portal/session", json={"token": token}, headers=HEADERS).status_code == 401
    assert portal_client(kyc.app, reissued["token"]).get("/api/portal/application").status_code == 200

    revoked = post(kyc, f"/api/kyc-requests/{record['id']}/onboarding-link/revoke", {})
    assert revoked.status_code == 200 and revoked.json()["state"] == "REVOKED"
    assert post(kyc, f"/api/kyc-requests/{record['id']}/onboarding-link/revoke", {}).status_code == 409
    assert TestClient(kyc.app).post("/api/portal/session", json={"token": reissued["token"]}, headers=HEADERS).status_code == 401

    third = issue_link(kyc, reissued["request"])
    portal = portal_client(kyc.app, third["token"])
    with Session(kyc.app.state.engine) as db:
        db.scalars(select(OnboardingToken).where(OnboardingToken.token_hash == token_digest(third["token"]))).one().expires_at = utcnow() - timedelta(seconds=1)
        db.commit()
    assert portal.get("/api/portal/application").status_code == 401  # existing session ends at expiry
    assert kyc.get(f"/api/kyc-requests/{record['id']}/onboarding-link").json()["state"] == "EXPIRED"

    fourth = issue_link(kyc, third["request"])
    portal = portal_client(kyc.app, fourth["token"])
    cancelled = post(kyc, f"/api/kyc-requests/{record['id']}/cancel", {"version": fourth["request"]["version"], "reason": "Duplicate application"})
    assert cancelled.status_code == 200
    assert portal.get("/api/portal/application").status_code == 401  # cancellation revokes the link
    assert post(kyc, f"/api/kyc-requests/{record['id']}/onboarding-link", {"version": cancelled.json()["version"]}).status_code == 409
    actions = [event["action"] for event in kyc.get(f"/api/kyc-requests/{record['id']}/history").json()]
    assert actions.count("ONBOARDING_LINK_ISSUED") == 4 and "ONBOARDING_LINK_REVOKED" in actions and "PORTAL_ACCESSED" in actions


def test_portal_isolation_validation_and_customer_view(kyc):
    login(kyc, "admin-a")
    customer = create_customer(kyc)
    record = create_request(kyc, customer["id"])
    other = create_request(kyc, customer["id"])
    token = issue_link(kyc, record)["token"]

    anonymous = TestClient(kyc.app)
    assert anonymous.get("/api/portal/application").status_code == 401
    assert anonymous.post("/api/portal/session", json={"token": "x" * 43}, headers=HEADERS).status_code == 401
    assert anonymous.post("/api/portal/session", json={"token": token}).status_code == 403  # origin required
    # A bank session never authenticates the portal.
    assert kyc.get("/api/portal/application").status_code == 401

    portal = portal_client(kyc.app, token)
    cookie_header = portal.post("/api/portal/session", json={"token": token}, headers=HEADERS).headers["set-cookie"]
    assert "HttpOnly" in cookie_header and "SameSite=strict" in cookie_header
    view = portal.get("/api/portal/application")
    assert view.headers["cache-control"] == "no-store"
    body = view.json()
    assert body["reference"] == record["reference"] and body["bank_name"] == "Bank A"
    assert body["masked_mobile"] == "+91******3210" and body["details"] is None and body["can_edit"] is True
    serialized = str(body)
    for internal in (record["id"], customer["id"], "Synthetic test", "admin-a", "review", customer["mobile"]):
        assert internal not in serialized
    # The portal cookie never authenticates bank APIs or other requests.
    for path in ("/api/kyc-requests", f"/api/kyc-requests/{other['id']}", "/api/customers", "/api/auth/me"):
        assert portal.get(path).status_code == 401

    assert portal.post("/api/portal/application/submit", json={"consent": True, "version": 1}, headers=HEADERS).status_code == 409
    invalid = [
        {**DETAILS, "date_of_birth": "2999-01-01"}, {**DETAILS, "full_name": "  "}, {**DETAILS, "address": " "},
        {**DETAILS, "email": "not-an-email"}, {**DETAILS, "mobile": "9876543210"},
    ]
    for payload in invalid:
        assert portal.put("/api/portal/application/details", json=payload, headers=HEADERS).status_code == 422
    assert portal.put("/api/portal/application/details", json=DETAILS).status_code == 403
    saved = portal.put("/api/portal/application/details", json=DETAILS, headers=HEADERS).json()
    assert saved["details"]["full_name"] == "Synthetic Person"
    assert portal.put("/api/portal/application/details", json=DETAILS, headers=HEADERS).status_code == 409  # version required on update
    assert portal.post("/api/portal/application/submit", json={"consent": False, "version": saved["details"]["version"]}, headers=HEADERS).status_code == 422
    # Every requested document is required before submission.
    assert portal.post("/api/portal/application/submit", json={"consent": True, "version": saved["details"]["version"]}, headers=HEADERS).status_code == 409
    upload_missing(portal)
    submitted = portal.post("/api/portal/application/submit", json={"consent": True, "version": saved["details"]["version"]}, headers=HEADERS).json()
    assert submitted["status"] == "VERIFICATION_IN_PROGRESS" and submitted["can_edit"] is False
    assert submitted["details"]["consented_at"] and submitted["details"]["submitted_at"]
    assert portal.put("/api/portal/application/details", json={**DETAILS, "version": submitted["details"]["version"]}, headers=HEADERS).status_code == 409
    assert portal.post("/api/portal/application/submit", json={"consent": True, "version": submitted["details"]["version"]}, headers=HEADERS).status_code == 409

    applicant = kyc.get(f"/api/kyc-requests/{record['id']}/applicant").json()
    assert applicant["address"] == DETAILS["address"] and applicant["consented_at"]
    assert kyc.get(f"/api/kyc-requests/{other['id']}/applicant").json() is None
    login(kyc, "admin-b")
    assert kyc.get(f"/api/kyc-requests/{record['id']}/applicant").status_code == 404

    with Session(kyc.app.state.engine) as db:
        events = db.scalars(select(AuditEvent).where(AuditEvent.entity_id == record["id"], AuditEvent.actor_type == "CUSTOMER")).all()
        assert {event.action for event in events} >= {"PORTAL_ACCESSED", "APPLICANT_DETAILS_SAVED", "STATUS_CHANGED", "CONSENT_RECORDED"}
        assert all(event.actor_id is None and event.bank_id == "bank-a" for event in events)
        assert "Synthetic Road" not in str([event.details for event in events])

    portal.post("/api/portal/session/end", headers=HEADERS)
    assert portal.get("/api/portal/application").status_code == 401


def test_portal_session_exchange_is_rate_limited(kyc):
    anonymous = TestClient(kyc.app)
    codes = [anonymous.post("/api/portal/session", json={"token": f"{index:0>43}"}, headers=HEADERS).status_code for index in range(22)]
    assert codes[:20] == [401] * 20 and codes[20:] == [429, 429]
