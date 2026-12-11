import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.models import AuditEvent, Customer, KycRequest
from app.models.kyc import utcnow
from app.services import rekyc
from test_bank_portal import HEADERS, client, create_customer, create_request, login  # noqa: F401
from test_kyc_management import DETAILS, kyc, portal_client, post  # noqa: F401
from test_migration_0004 import alembic
from test_review_compliance import accept_all, decide, put, settings_payload, verified_request
from test_verification_engine import PAN_LINES, drain, submit, upload
from samples import text_pdf


def approved(kyc, mobile="9876500001"):
    """A customer whose KYC was approved today; signed in as the admin afterwards."""
    record, _, customer = verified_request(kyc, mobile=mobile)
    login(kyc, "review-a")
    assert decide(kyc, accept_all(kyc, record), "APPROVED").status_code == 200
    login(kyc, "admin-a")
    return customer["id"], record


def get(kyc, customer_id):
    return kyc.get(f"/api/customers/{customer_id}").json()


def due_in(kyc, customer_id, days):
    with Session(kyc.app.state.engine) as db:
        db.execute(update(Customer).where(Customer.id == customer_id).values(next_kyc_due=utcnow().date() + timedelta(days=days)))
        db.commit()


def listed(kyc, **params):
    response = kyc.get("/api/re-kyc", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def start_rekyc(kyc, customer_id):
    return post(kyc, f"/api/customers/{customer_id}/re-kyc", {})


def set_risk(kyc, customer, level):
    return put(kyc, f"/api/customers/{customer['id']}/risk", {"risk_level": level, "version": customer["version"]})


def test_years_are_added_on_the_calendar():
    assert rekyc.add_years(date(2026, 12, 11), 2) == date(2028, 12, 11)
    assert rekyc.add_years(date(2024, 2, 29), 2) == date(2026, 2, 28) and rekyc.add_years(date(2024, 2, 29), 8) == date(2032, 2, 29)


def test_only_an_approval_sets_the_due_date(kyc):
    record, _, customer = verified_request(kyc)
    login(kyc, "admin-a")
    before = get(kyc, customer["id"])
    assert before["risk_level"] == "MEDIUM" and before["next_kyc_due"] is None and before["rekyc_status"] is None
    login(kyc, "review-a")
    decide(kyc, record, "REJECTED", reason="Document is not acceptable.")
    login(kyc, "admin-a")
    assert get(kyc, customer["id"])["next_kyc_due"] is None
    customer_id, _ = approved(kyc, mobile="9876500002")
    after = get(kyc, customer_id)
    assert after["next_kyc_due"] == rekyc.add_years(utcnow().date(), 8).isoformat() and after["rekyc_status"] == "CURRENT"


def test_risk_level_changes_the_due_date_and_is_audited(kyc):
    customer_id, _ = approved(kyc)
    customer = get(kyc, customer_id)
    high = set_risk(kyc, customer, "HIGH")
    assert high.status_code == 200 and high.json()["next_kyc_due"] == rekyc.add_years(utcnow().date(), 2).isoformat()
    assert set_risk(kyc, customer, "LOW").status_code == 409  # old version
    assert set_risk(kyc, high.json(), "EXTREME").status_code == 422
    assert set_risk(kyc, high.json(), "HIGH").status_code == 200  # no change, no event
    events = kyc.get("/api/audit-events", params={"action": "CUSTOMER_RISK_CHANGED"}).json()["items"]
    assert [item["details"] for item in events] == [{"from": "MEDIUM", "to": "HIGH"}]


def test_editing_a_customer_keeps_the_risk_level(kyc):
    customer_id, _ = approved(kyc)
    customer = set_risk(kyc, get(kyc, customer_id), "HIGH").json()
    fields = {key: customer[key] for key in ("full_name", "email", "mobile", "date_of_birth", "status", "version")}
    edited = put(kyc, f"/api/customers/{customer_id}", {**fields, "address": "9 New Road, Pune"}).json()
    assert edited["risk_level"] == "HIGH" and edited["next_kyc_due"] == customer["next_kyc_due"] and edited["rekyc_status"] == "CURRENT"


def test_new_intervals_move_existing_due_dates_without_touching_the_record(kyc):
    customer_id, _ = approved(kyc)
    before = get(kyc, customer_id)
    current = kyc.get("/api/settings").json()
    assert [current[f"rekyc_{name}"] for name in ("high_years", "medium_years", "low_years", "due_soon_days")] == [2, 8, 10, 60]
    for bad in ({"rekyc_high_years": 0}, {"rekyc_low_years": 11}, {"rekyc_high_years": 9}, {"rekyc_due_soon_days": 366}):
        assert put(kyc, "/api/settings", settings_payload(current, **bad)).status_code == 422
    assert put(kyc, "/api/settings", settings_payload(current, rekyc_medium_years=5)).status_code == 200
    after = get(kyc, customer_id)
    assert after["next_kyc_due"] == rekyc.add_years(utcnow().date(), 5).isoformat()
    assert (after["version"], after["updated_at"]) == (before["version"], before["updated_at"])


@pytest.mark.parametrize("days, status", [(-1, "OVERDUE"), (0, "DUE_SOON"), (60, "DUE_SOON"), (61, None)])
def test_the_list_shows_customers_on_the_right_side_of_each_limit(kyc, days, status):
    customer_id, _ = approved(kyc)
    due_in(kyc, customer_id, days)
    data = listed(kyc)
    assert [item["rekyc_status"] for item in data["items"]] == ([status] if status else [])
    assert data["counts"] == {"all": int(bool(status)), "overdue": int(status == "OVERDUE"), "due_soon": int(status == "DUE_SOON"), "in_progress": 0}


def test_list_order_filters_and_who_is_left_out(kyc):
    late, _ = approved(kyc, "9876500001")
    soon, _ = approved(kyc, "9876500002")
    inactive, _ = approved(kyc, "9876500003")
    due_in(kyc, soon, 5), due_in(kyc, late, -400), due_in(kyc, inactive, -10)
    with Session(kyc.app.state.engine) as db:
        db.execute(update(Customer).where(Customer.id == inactive).values(status="INACTIVE"))
        db.execute(update(Customer).where(Customer.id == late).values(risk_level="HIGH"))
        db.commit()
    assert [item["id"] for item in listed(kyc)["items"]] == [late, soon]
    assert [item["id"] for item in listed(kyc, view="due_soon")["items"]] == [soon]
    assert [item["id"] for item in listed(kyc, risk_level="HIGH")["items"]] == [late]
    assert listed(kyc, search="no such person")["total"] == 0 and listed(kyc, page=2, page_size=1)["items"][0]["id"] == soon
    login(kyc, "admin-b")
    assert listed(kyc)["counts"]["all"] == 0  # other banks see nothing
    assert start_rekyc(kyc, late).status_code == 404


def test_rekyc_runs_to_approval_and_starts_the_next_period(kyc):
    customer_id, first = approved(kyc)
    set_risk(kyc, get(kyc, customer_id), "HIGH")
    with Session(kyc.app.state.engine) as db:  # approved two years and a bit ago
        old = utcnow() - timedelta(days=750)
        db.execute(update(Customer).where(Customer.id == customer_id).values(last_kyc_at=old, next_kyc_due=rekyc.add_years(old.date(), 2)))
        db.commit()
    assert listed(kyc)["items"][0]["rekyc_status"] == "OVERDUE"

    started = start_rekyc(kyc, customer_id)
    assert started.status_code == 201, started.text
    record = started.json()
    assert record["status"] == "INITIATED" and record["required_documents"] == ["PAN_CARD"] and first["reference"] in record["remarks"]
    again = start_rekyc(kyc, customer_id)
    assert again.status_code == 409 and record["reference"] in again.json()["detail"]
    item = listed(kyc, view="in_progress")["items"][0]
    assert item["open_request"]["reference"] == record["reference"] and item["rekyc_status"] == "OVERDUE"  # late until approved

    link = post(kyc, f"/api/kyc-requests/{record['id']}/onboarding-link", {"version": record["version"]}).json()
    portal = portal_client(kyc.app, link["token"])
    assert portal.put("/api/portal/application/details", json=DETAILS, headers=HEADERS).status_code == 200
    upload(portal, "PAN_CARD", text_pdf(PAN_LINES), "pan.pdf", "application/pdf")  # the same PAN card as the first time
    submit(portal)
    drain(kyc.app)
    record = kyc.get(f"/api/kyc-requests/{record['id']}").json()
    assert record["status"] == "PENDING_REVIEW" and record["assigned_reviewer_id"] and record["sla_status"] == "ON_TIME"
    login(kyc, record["reviewer_name"])
    policy = kyc.get(f"/api/kyc-requests/{record['id']}/review").json()["policy"]
    assert policy["mandatory_failures"] == []  # reusing their own document is not a duplicate
    assert decide(kyc, accept_all(kyc, record), "APPROVED").status_code == 200
    login(kyc, "admin-a")
    assert get(kyc, customer_id)["next_kyc_due"] == rekyc.add_years(utcnow().date(), 2).isoformat() and listed(kyc)["total"] == 0


def test_rekyc_needs_an_approved_active_customer(kyc):
    login(kyc, "admin-a")
    assert start_rekyc(kyc, create_customer(kyc)["id"]).status_code == 409
    customer_id, _ = approved(kyc)
    with Session(kyc.app.state.engine) as db:
        db.execute(update(Customer).where(Customer.id == customer_id).values(status="INACTIVE"))
        db.commit()
    assert start_rekyc(kyc, customer_id).status_code == 409
    with Session(kyc.app.state.engine) as db:  # a refused start leaves nothing behind
        assert db.scalar(select(func.count()).where(AuditEvent.action == "REKYC_STARTED")) == 0


def test_two_clicks_at_once_create_one_request(kyc):
    customer_id, _ = approved(kyc)
    with ThreadPoolExecutor(4) as pool:
        statuses = sorted(pool.map(lambda _: start_rekyc(kyc, customer_id).status_code, range(4)))
    assert statuses == [201, 409, 409, 409]
    with Session(kyc.app.state.engine) as db:
        assert db.scalar(select(func.count()).select_from(KycRequest).where(KycRequest.customer_id == customer_id)) == 2


def test_access_is_limited_to_bank_staff(kyc):
    customer_id, _ = approved(kyc)
    customer = get(kyc, customer_id)
    assert kyc.post(f"/api/customers/{customer_id}/re-kyc").status_code == 403  # no Origin header
    assert "no-store" in kyc.get("/api/re-kyc").headers["cache-control"]
    for user in ("review-a", "auditor-a"):
        login(kyc, user)
        assert kyc.get("/api/re-kyc").status_code == 403
        assert start_rekyc(kyc, customer_id).status_code == 403 and set_risk(kyc, customer, "LOW").status_code == 403
    login(kyc, "exec-a")
    assert kyc.get("/api/re-kyc").status_code == 200 and set_risk(kyc, customer, "LOW").status_code == 200


def test_migration_sets_due_dates_from_the_latest_approval(tmp_path):
    db_path = tmp_path / "rekyc.db"
    alembic(db_path, "upgrade", "0011_auto_assignment")
    with sqlite3.connect(db_path) as db:
        db.execute("INSERT INTO banks (id, name) VALUES ('bank', 'Synthetic Bank')")
        db.execute("INSERT INTO users (id, username, password_hash, role, bank_id, is_active) VALUES ('admin', 'admin', 'hash', 'BANK_ADMIN', 'bank', 1)")
        for number, name in enumerate(("done", "open")):
            db.execute("INSERT INTO customers (id, reference, bank_id, full_name, normalized_name, mobile, status, created_at, updated_at, version) "
                       "VALUES (?, ?, 'bank', 'S', 's', ?, 'ACTIVE', '2020-01-01 00:00:00', '2020-01-01 00:00:00', 1)", (name, f"CUS-{number}", f"+91987654321{number}"))
        for number, (customer, status, at) in enumerate((("done", "APPROVED", "2020-02-29 10:00:00"), ("done", "APPROVED", "2019-05-05 10:00:00"),
                                                         ("done", "REJECTED", "2024-05-05 10:00:00"), ("open", "PENDING_REVIEW", "2024-05-05 10:00:00"))):
            db.execute("INSERT INTO kyc_requests (id, reference, bank_id, customer_id, created_by, priority, required_documents, status, status_changed_at, "
                       "checks_failed, checks_flagged, created_at, updated_at, version) VALUES (?, ?, 'bank', ?, 'admin', 'LOW', '[\"PAN_CARD\"]', ?, ?, 0, 0, "
                       "'2019-01-01 00:00:00', '2019-01-01 00:00:00', 1)", (f"r{number}", f"KYC-{number}", customer, status, at))
    alembic(db_path, "upgrade", "head")
    with sqlite3.connect(db_path) as db:
        rows = dict((row[0], row[1:]) for row in db.execute("SELECT id, risk_level, last_kyc_at, next_kyc_due FROM customers"))
        assert rows["open"] == ("MEDIUM", None, None)
        assert rows["done"][0] == "MEDIUM" and rows["done"][1].startswith("2020-02-29 10:00:00") and rows["done"][2] == "2028-02-29"
    alembic(db_path, "downgrade", "0011_auto_assignment")
    with sqlite3.connect(db_path) as db:
        assert "risk_level" not in {row[1] for row in db.execute("PRAGMA table_info(customers)")}
        assert db.execute("SELECT COUNT(*) FROM kyc_requests").fetchone() == (4,)
