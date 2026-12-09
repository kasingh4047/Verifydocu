from datetime import UTC, date, datetime, timedelta

from sqlalchemy.orm import Session

from app.models import AuditEvent, KycRequest
from app.services.analytics import TrendPeriod, _bucket_starts
from test_bank_portal import HEADERS, client, create_customer, create_request, login  # noqa: F401


def record_decision(client, request_id, actor_id, bank_id, status, created_at, decided_at):
    """Simulate a decision: no decision API exists yet, so write the same rows a future workflow would."""
    with Session(client.app.state.engine) as db:
        record = db.get(KycRequest, request_id)
        record.created_at = created_at
        record.status = status
        db.add(AuditEvent(
            actor_id=actor_id, bank_id=bank_id, action="STATUS_CHANGED", entity_type="KYC_REQUEST",
            entity_id=request_id, from_status="INITIATED", to_status=status, created_at=decided_at,
        ))
        db.commit()


def test_bucket_starts_cover_each_period():
    today = date(2026, 3, 18)  # a Wednesday
    daily = _bucket_starts(TrendPeriod.DAILY, today)
    assert len(daily) == 14 and daily[-1] == today and daily[0] == date(2026, 3, 5)
    weekly = _bucket_starts(TrendPeriod.WEEKLY, today)
    assert len(weekly) == 12 and weekly[-1] == date(2026, 3, 16)
    assert all(start.weekday() == 0 for start in weekly)
    monthly = _bucket_starts(TrendPeriod.MONTHLY, today)
    assert len(monthly) == 12 and monthly[0] == date(2025, 4, 1) and monthly[-1] == date(2026, 3, 1)


def test_trends_count_created_and_decided_requests(client):
    login(client, "admin-a")
    customer = create_customer(client)
    first = create_request(client, customer["id"])
    create_request(client, customer["id"])
    now = datetime.now(UTC).replace(tzinfo=None)
    record_decision(client, first["id"], "admin-a", "bank-a", "APPROVED", now, now)

    for period in ("daily", "weekly", "monthly"):
        response = client.get("/api/dashboard/trends", params={"period": period})
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        body = response.json()
        assert body["period"] == period
        current = body["buckets"][-1]
        assert current == {"start": current["start"], "created": 2, "approved": 1, "rejected": 0}
        assert sum(bucket["created"] for bucket in body["buckets"]) == 2

    assert client.get("/api/dashboard/trends", params={"period": "yearly"}).status_code == 422


def test_performance_reports_rates_and_turnaround(client):
    login(client, "admin-a")
    empty = client.get("/api/dashboard/performance").json()
    assert empty == {
        "approved": 0, "rejected": 0, "decided": 0,
        "approval_rate": None, "average_turnaround_hours": None, "turnaround_sample_size": 0,
    }
    customer = create_customer(client)
    approved = create_request(client, customer["id"])
    rejected = create_request(client, customer["id"])
    create_request(client, customer["id"])
    start = datetime(2026, 1, 1, 9, 0, 0)
    record_decision(client, approved["id"], "admin-a", "bank-a", "APPROVED", start, start + timedelta(hours=10))
    record_decision(client, rejected["id"], "admin-a", "bank-a", "REJECTED", start, start + timedelta(hours=20))

    body = client.get("/api/dashboard/performance").json()
    assert body["approved"] == 1 and body["rejected"] == 1 and body["decided"] == 2
    assert body["approval_rate"] == 50.0
    assert body["average_turnaround_hours"] == 15.0
    assert body["turnaround_sample_size"] == 2


def test_analytics_respect_bank_and_reviewer_scope(client):
    login(client, "admin-a")
    customer = create_customer(client)
    assigned = create_request(client, customer["id"])
    create_request(client, customer["id"])
    assert client.post(f"/api/kyc-requests/{assigned['id']}/assign", json={
        "reviewer_id": "review-a", "version": assigned["version"],
    }, headers=HEADERS).status_code == 200
    start = datetime.now(UTC).replace(tzinfo=None)
    record_decision(client, assigned["id"], "admin-a", "bank-a", "APPROVED", start, start)

    login(client, "admin-b")
    trend = client.get("/api/dashboard/trends").json()
    assert sum(bucket["created"] + bucket["approved"] for bucket in trend["buckets"]) == 0
    assert client.get("/api/dashboard/performance").json()["decided"] == 0

    login(client, "review-a")
    trend = client.get("/api/dashboard/trends").json()
    assert sum(bucket["created"] for bucket in trend["buckets"]) == 1
    assert client.get("/api/dashboard/performance").json()["approved"] == 1

    login(client, "review-other")
    assert sum(bucket["created"] for bucket in client.get("/api/dashboard/trends").json()["buckets"]) == 0
    assert client.get("/api/dashboard/performance").json()["decided"] == 0


def test_analytics_require_bank_role(client):
    for path in ("/api/dashboard/trends", "/api/dashboard/performance"):
        assert client.get(path).status_code == 401
    for username in ("super", "customer"):
        login(client, username)
        for path in ("/api/dashboard/trends", "/api/dashboard/performance"):
            assert client.get(path).status_code == 403


def test_me_includes_bank_name_only_for_bank_users(client):
    login(client, "admin-a")
    assert client.get("/api/auth/me").json()["bank_name"] == "Bank A"
    login(client, "super")
    assert client.get("/api/auth/me").json()["bank_name"] is None
