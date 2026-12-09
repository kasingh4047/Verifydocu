import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import create_database_engine
from app.main import create_app
from app.models import AuditEvent, Bank, KycRequest, User
from app.security import Role, hash_password


BACKEND_DIR = Path(__file__).resolve().parents[1]
ORIGIN = "http://localhost:5173"
HEADERS = {"Origin": ORIGIN}
PASSWORD = "synthetic-password-for-tests"


@pytest.fixture
def client(monkeypatch, tmp_path, migrated_template):
    url = f"sqlite:///{(tmp_path / 'bank.db').as_posix()}"
    monkeypatch.setenv("DOCUVERIFY_DATABASE_URL", url)
    monkeypatch.setenv("DOCUVERIFY_ALLOWED_ORIGINS", ORIGIN)
    monkeypatch.setenv("DOCUVERIFY_ENVIRONMENT", "development")
    monkeypatch.setenv("DOCUVERIFY_STORAGE_DIR", str(tmp_path / "storage"))
    # Tests drive the verification queue explicitly instead of racing a background thread.
    monkeypatch.setenv("DOCUVERIFY_VERIFICATION_WORKER", "off")
    shutil.copyfile(migrated_template, tmp_path / "bank.db")  # migrated once per session
    engine = create_database_engine()
    with Session(engine) as db:
        db.add_all([Bank(id="bank-a", name="Bank A"), Bank(id="bank-b", name="Bank B")])
        hashed = hash_password(PASSWORD)
        db.add_all([
            User(id="admin-a", username="admin-a", password_hash=hashed, role=Role.BANK_ADMIN, bank_id="bank-a", is_active=True),
            User(id="admin-b", username="admin-b", password_hash=hashed, role=Role.BANK_ADMIN, bank_id="bank-b", is_active=True),
            User(id="review-a", username="review-a", password_hash=hashed, role=Role.BANK_REVIEWER, bank_id="bank-a", is_active=True),
            User(id="review-other", username="review-other", password_hash=hashed, role=Role.BANK_REVIEWER, bank_id="bank-a", is_active=True),
            User(id="review-b", username="review-b", password_hash=hashed, role=Role.BANK_REVIEWER, bank_id="bank-b", is_active=True),
            User(id="inactive", username="inactive", password_hash=hashed, role=Role.BANK_REVIEWER, bank_id="bank-a", is_active=False),
            User(id="customer", username="customer", password_hash=hashed, role=Role.CUSTOMER, is_active=True),
            User(id="super", username="super", password_hash=hashed, role=Role.SUPER_ADMIN, is_active=True),
        ])
        db.commit()
    engine.dispose()
    with TestClient(create_app()) as test_client:
        yield test_client


def login(client, username):
    response = client.post("/api/auth/login", json={"username": username, "password": PASSWORD}, headers=HEADERS)
    assert response.status_code == 204


def create_customer(client, name="Synthetic Person", mobile="9876543210", email="shared@example.com"):
    response = client.post("/api/customers", json={"full_name": name, "mobile": mobile, "email": email}, headers=HEADERS)
    assert response.status_code == 201, response.text
    return response.json()


def create_request(client, customer_id, documents=None):
    response = client.post("/api/kyc-requests", json={
        "customer_id": customer_id, "required_documents": documents or ["PAN_CARD"], "remarks": "Synthetic test",
    }, headers=HEADERS)
    assert response.status_code == 201, response.text
    return response.json()


def test_customer_validation_duplicates_search_and_audit(client):
    login(client, "admin-a")
    first = create_customer(client)
    assert first["mobile"] == "+919876543210"
    assert first["email"] == "shared@example.com"
    duplicate = client.post("/api/customers", json={"full_name": "Different", "mobile": "+91 98765-43210"}, headers=HEADERS)
    assert duplicate.status_code == 409
    second = create_customer(client, "Synthetic Person", "9876543211", "SHARED@example.com")
    warnings = client.get("/api/customers/duplicates", params={"full_name": "synthetic person", "email": "shared@example.com"}).json()
    assert {item["id"] for item in warnings} == {first["id"], second["id"]}
    assert client.post("/api/customers", json={"full_name": " ", "mobile": "1234", "email": "bad"}, headers=HEADERS).status_code == 422
    assert client.post("/api/customers", json={"full_name": "Valid", "mobile": "9876543212", "email": "invalid"}, headers=HEADERS).status_code == 422
    assert client.post("/api/customers", json={"full_name": "Valid", "mobile": "+1 9876543212"}, headers=HEADERS).status_code == 422
    assert client.post("/api/customers", json={"full_name": "Valid"}, headers=HEADERS).status_code == 422
    assert client.post("/api/customers", json={"full_name": "Test", "mobile": "9876543212", "bank_id": "bank-b"}, headers=HEADERS).status_code == 422
    response = client.get("/api/customers", params={"search": "SYNTHETIC", "page_size": 1})
    assert response.json()["total"] == 2 and len(response.json()["items"]) == 1
    assert client.get("/api/customers", params={"search": "missing"}).json()["total"] == 0
    updated = client.put(f"/api/customers/{first['id']}", json={
        "full_name": "Updated Person", "mobile": first["mobile"], "email": None,
        "status": "ACTIVE", "version": first["version"],
    }, headers=HEADERS)
    assert updated.status_code == 200 and updated.json()["version"] == 2
    assert client.put(f"/api/customers/{first['id']}", json={
        "full_name": "Stale", "mobile": first["mobile"], "version": first["version"],
    }, headers=HEADERS).status_code == 409
    with Session(client.app.state.engine) as db:
        events = db.scalars(select(AuditEvent).where(AuditEvent.entity_id == first["id"]).order_by(AuditEvent.created_at)).all()
        assert [event.action for event in events] == ["CUSTOMER_CREATED", "CUSTOMER_UPDATED"]
        assert all(event.actor_id == "admin-a" and event.bank_id == "bank-a" for event in events)


def test_customer_mutation_rolls_back_if_audit_fails(client, monkeypatch):
    from app.services import customers

    login(client, "admin-a")

    def fail_audit(*args, **kwargs):
        raise RuntimeError("Audit unavailable")

    monkeypatch.setattr(customers, "audit", fail_audit)
    with pytest.raises(RuntimeError, match="Audit unavailable"):
        client.post("/api/customers", json={"full_name": "Synthetic", "mobile": "9876543210"}, headers=HEADERS)
    assert client.get("/api/customers").json()["total"] == 0


def test_requests_assignment_transitions_cancellation_and_history(client):
    login(client, "admin-a")
    customer = create_customer(client)
    for docs in ([], ["PAN_CARD", "PAN_CARD"], ["UNKNOWN"]):
        assert client.post("/api/kyc-requests", json={"customer_id": customer["id"], "required_documents": docs}, headers=HEADERS).status_code == 422
    record = create_request(client, customer["id"], ["PAN_CARD", "PASSPORT"])
    assert record["status"] == "INITIATED"
    assert set(record["required_documents"]) == {"PAN_CARD", "PASSPORT"}
    request_id = record["id"]
    for reviewer in ("review-b", "inactive", "admin-a"):
        assert client.post(f"/api/kyc-requests/{request_id}/assign", json={"reviewer_id": reviewer, "version": record["version"]}, headers=HEADERS).status_code == 422
    assigned = client.post(f"/api/kyc-requests/{request_id}/assign", json={"reviewer_id": "review-a", "version": record["version"]}, headers=HEADERS)
    assert assigned.status_code == 200
    record = assigned.json()
    assert record["reviewer_name"] == "review-a"
    assert client.post(f"/api/kyc-requests/{request_id}/status", json={"status": "APPROVED", "version": record["version"]}, headers=HEADERS).status_code == 409
    edited = client.put(f"/api/kyc-requests/{request_id}", json={
        "required_documents": ["AADHAAR_CARD"], "remarks": "updated", "version": record["version"],
    }, headers=HEADERS)
    assert edited.status_code == 200
    record = edited.json()
    awaiting = client.post(f"/api/kyc-requests/{request_id}/status", json={"status": "AWAITING_DOCUMENTS", "version": record["version"]}, headers=HEADERS)
    assert awaiting.status_code == 200
    record = awaiting.json()
    assert client.put(f"/api/kyc-requests/{request_id}", json={"required_documents": ["PAN_CARD"], "version": record["version"]}, headers=HEADERS).status_code == 409
    cancelled = client.post(f"/api/kyc-requests/{request_id}/cancel", json={"version": record["version"]}, headers=HEADERS)
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "CANCELLED"
    assert client.post(f"/api/kyc-requests/{request_id}/cancel", json={"version": cancelled.json()["version"]}, headers=HEADERS).status_code == 409
    history = client.get(f"/api/kyc-requests/{request_id}/history").json()
    assert [event["action"] for event in history] == [
        "REQUEST_CREATED", "REVIEWER_ASSIGNED", "REQUEST_UPDATED", "STATUS_CHANGED", "REQUEST_CANCELLED",
    ]
    assert history[-1]["from_status"] == "AWAITING_DOCUMENTS" and history[-1]["to_status"] == "CANCELLED"
    assert history[1]["from_reviewer_id"] is None and history[1]["to_reviewer_id"] == "review-a"
    assert all(event["bank_id"] == "bank-a" for event in history)
    assert "Synthetic test" not in str(history) and PASSWORD not in str(history)


def test_tenant_reviewer_and_role_isolation(client):
    login(client, "admin-a")
    customer = create_customer(client)
    assigned = create_request(client, customer["id"])
    unassigned = create_request(client, customer["id"])
    response = client.post(f"/api/kyc-requests/{assigned['id']}/assign", json={"reviewer_id": "review-a", "version": assigned["version"]}, headers=HEADERS)
    assert response.status_code == 200
    login(client, "review-a")
    assert client.get("/api/customers").status_code == 403
    assert client.get(f"/api/kyc-requests/{assigned['id']}").status_code == 200
    assert client.get(f"/api/kyc-requests/{unassigned['id']}").status_code == 404
    assert client.post(f"/api/kyc-requests/{assigned['id']}/cancel", json={"version": response.json()["version"]}, headers=HEADERS).status_code == 403
    assert client.get("/api/kyc-requests").json()["total"] == 1
    assert client.get("/api/dashboard/summary").json()["total"] == 1
    login(client, "admin-b")
    assert client.get(f"/api/customers/{customer['id']}").status_code == 404
    assert client.get(f"/api/kyc-requests/{assigned['id']}").status_code == 404
    assert client.post(f"/api/kyc-requests/{assigned['id']}/cancel", json={"version": 1}, headers=HEADERS).status_code == 404
    assert client.put(f"/api/customers/{customer['id']}", json={
        "full_name": "Other", "mobile": "9876543210", "version": customer["version"],
    }, headers=HEADERS).status_code == 404
    assert client.post("/api/kyc-requests", json={"customer_id": customer["id"], "required_documents": ["PAN_CARD"]}, headers=HEADERS).status_code == 404
    assert client.get("/api/dashboard/summary").json()["total"] == 0
    create_customer(client, mobile="9876543210")
    for role in ("customer", "super"):
        login(client, role)
        assert client.get("/api/customers").status_code == 403
        assert client.get("/api/kyc-requests").status_code == 403
        assert client.get("/api/dashboard/summary").status_code == 403
    client.cookies.clear()
    assert client.get("/api/kyc-requests").status_code == 401
    assert client.post("/api/customers", json={"full_name": "Synthetic", "mobile": "9876543210"}, headers=HEADERS).status_code == 401


def test_database_rejects_cross_bank_customer_reference(client):
    login(client, "admin-a")
    customer = create_customer(client)
    with Session(client.app.state.engine) as db:
        db.add(KycRequest(
            id="KYC-invalid", bank_id="bank-b", customer_id=customer["id"],
            created_by="admin-b", required_documents=["PAN_CARD"], status="INITIATED",
        ))
        with pytest.raises(IntegrityError):
            db.commit()


def test_dashboard_filters_counts_and_csrf(client):
    login(client, "admin-a")
    assert client.post("/api/customers", json={"full_name": "Synthetic", "mobile": "9876543210"}).status_code == 403
    customer = create_customer(client)
    record = create_request(client, customer["id"])
    with Session(client.app.state.engine) as db:
        for index, status in enumerate(["VERIFICATION_IN_PROGRESS", "PENDING_REVIEW", "APPROVED", "REJECTED", "CANCELLED"]):
            db.add(KycRequest(id=f"KYC-TEST-{index}", bank_id="bank-a", customer_id=customer["id"],
                              created_by="admin-a", required_documents=["PASSPORT"], status=status,
                              created_at=datetime(2024, 1, index + 1), updated_at=datetime(2024, 1, index + 1)))
        db.commit()
    summary = client.get("/api/dashboard/summary").json()
    assert summary == {"total": 6, "pending": 1, "in_progress": 1, "completed": 1, "rejected": 1, "requiring_review": 1,
                       "awaiting_customer": 0, "correction_required": 0}
    filtered = client.get("/api/dashboard/recent-requests", params={"status": "APPROVED", "search": "synthetic", "date_from": "2024-01-03", "date_to": "2024-01-03"}).json()
    assert filtered["total"] == 1 and filtered["items"][0]["id"] == "KYC-TEST-2"
    assert client.get("/api/kyc-requests", params={"date_from": "2024-02-01", "date_to": "2024-01-01"}).status_code == 422
    assert client.get("/api/kyc-requests", params={"search": record["id"]}).json()["total"] == 1
    assert client.get("/api/kyc-requests", params={"page_size": 2, "page": 2}).json()["total"] == 6
