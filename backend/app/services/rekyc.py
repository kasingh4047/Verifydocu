"""Periodic re-KYC: when an approved customer must be verified again.

Every approval sets the customer's next due date from their risk level and the bank's
intervals (defaults: High 2, Medium 8, Low 10 years). Changing the risk level or an interval
recalculates the date from the last approval. Staff start re-KYC; nothing is sent to the
customer and no account is restricted automatically. Intervals must come from the bank's
compliance team: these defaults do not certify compliance.
"""

from datetime import date, timedelta

from fastapi import HTTPException
from sqlalchemy import bindparam, func, select, update
from sqlalchemy.orm import Session

from app.models import BankSettings, Customer, KycRequest, User
from app.models.kyc import utcnow
from app.schemas import RequestInput
from app.services import requests
from app.services import settings as bank_settings
from app.services.common import audit, check_version, commit, flush
from app.services.customers import customer_detail, customer_output, find_customer
from app.services.workflow import TERMINAL_STATUSES


def add_years(day: date, years: int) -> date:
    try:
        return day.replace(year=day.year + years)
    except ValueError:  # 29 February in a year without one
        return day.replace(year=day.year + years, day=28)


def due_date(customer: Customer, settings: BankSettings) -> date | None:
    if customer.last_kyc_at is None:
        return None
    return add_years(customer.last_kyc_at.date(), getattr(settings, f"rekyc_{customer.risk_level.lower()}_years"))


def status_of(due: date | None, settings: BankSettings) -> str | None:
    """CURRENT, DUE_SOON or OVERDUE; None before the first approval. The due day itself is not late."""
    if due is None:
        return None
    today = utcnow().date()
    if due < today:
        return "OVERDUE"
    return "DUE_SOON" if due <= today + timedelta(days=settings.rekyc_due_soon_days) else "CURRENT"


def record_approval(db: Session, record: KycRequest) -> None:
    """Start the next re-KYC period when a request is approved (caller commits)."""
    customer = db.get(Customer, record.customer_id)
    customer.last_kyc_at = record.status_changed_at
    customer.next_kyc_due = due_date(customer, bank_settings.get_or_create(db, record.bank_id))


def reschedule_bank(db: Session, settings: BankSettings) -> None:
    """Apply changed intervals to every approved customer of the bank (caller commits)."""
    table = Customer.__table__
    rows = db.scalars(select(Customer).where(Customer.bank_id == settings.bank_id, Customer.last_kyc_at.is_not(None))).all()
    changes = [{"customer": row.id, "due": due} for row in rows if (due := due_date(row, settings)) != row.next_kyc_due]
    if changes:
        # The record itself was not edited, so its version and "last updated" stay as they are.
        db.connection().execute(update(table).where(table.c.id == bindparam("customer"))
                                .values(next_kyc_due=bindparam("due"), updated_at=table.c.updated_at), changes)
        db.expire_all()


def set_risk(db: Session, user: User, customer_id: str, risk_level: str, version: int) -> dict:
    customer = find_customer(db, user, customer_id)
    check_version(customer.version, version)
    if customer.risk_level != risk_level:
        audit(db, user, "CUSTOMER_RISK_CHANGED", "CUSTOMER", customer.id, details={"from": customer.risk_level, "to": risk_level})
        customer.risk_level = risk_level
        customer.next_kyc_due = due_date(customer, bank_settings.get_or_create(db, user.bank_id))
        commit(db)
    return detail(db, user, customer_id)


def detail(db: Session, user: User, customer_id: str) -> dict:
    output = customer_detail(db, user, customer_id)
    output["rekyc_status"] = status_of(output["next_kyc_due"], bank_settings.get_or_create(db, user.bank_id))
    db.commit()
    return output


def _open_request(db: Session, customer: Customer) -> KycRequest | None:
    return db.scalar(select(KycRequest).where(
        KycRequest.customer_id == customer.id, KycRequest.bank_id == customer.bank_id, KycRequest.status.not_in(TERMINAL_STATUSES),
    ).order_by(KycRequest.created_at.desc(), KycRequest.id.desc()).limit(1))


def start(db: Session, user: User, customer_id: str) -> KycRequest:
    """Create a request asking for the same documents as the customer's last approved one."""
    customer = find_customer(db, user, customer_id)
    previous = db.scalar(select(KycRequest).where(
        KycRequest.customer_id == customer.id, KycRequest.bank_id == customer.bank_id, KycRequest.status == "APPROVED",
    ).order_by(KycRequest.status_changed_at.desc()).limit(1))
    if previous is None:
        raise HTTPException(status_code=409, detail="This customer has no approved KYC yet; create a KYC request instead")
    if open_request := _open_request(db, customer):
        raise HTTPException(status_code=409, detail=f"This customer already has an open KYC request ({open_request.reference})")
    # Changing the customer's version makes a second click at the same moment fail instead of creating two requests.
    customer.updated_at = utcnow()
    flush(db)
    audit(db, user, "REKYC_STARTED", "CUSTOMER", customer.id,
          details={"previous_request": previous.reference, "due": customer.next_kyc_due.isoformat() if customer.next_kyc_due else None})
    return requests.create_request(db, user, RequestInput(
        customer_id=customer.id, required_documents=previous.required_documents, remarks=f"Periodic re-KYC. Last approved request: {previous.reference}."))


def list_due(db: Session, user: User, view: str, search: str, risk_level: str | None, page: int, page_size: int) -> dict:
    """Active customers whose re-KYC is overdue or due soon, the oldest due date first."""
    settings = bank_settings.get_or_create(db, user.bank_id)
    today = utcnow().date()
    in_progress = select(KycRequest.id).where(KycRequest.customer_id == Customer.id, KycRequest.bank_id == Customer.bank_id,
                                              KycRequest.status.not_in(TERMINAL_STATUSES)).exists()
    due = (Customer.bank_id == user.bank_id, Customer.status == "ACTIVE",
           Customer.next_kyc_due <= today + timedelta(days=settings.rekyc_due_soon_days))
    views = {"all": (), "overdue": (Customer.next_kyc_due < today,), "due_soon": (Customer.next_kyc_due >= today,), "in_progress": (in_progress,)}
    counts = {name: db.scalar(select(func.count()).select_from(Customer).where(*due, *where)) for name, where in views.items()}
    query = select(Customer).where(*due, *views[view])
    if search:
        query = query.where(Customer.normalized_name.contains(search.casefold(), autoescape=True) | Customer.reference.contains(search.upper(), autoescape=True))
    if risk_level:
        query = query.where(Customer.risk_level == risk_level)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    items = []
    for customer in db.scalars(query.order_by(Customer.next_kyc_due, Customer.id).offset((page - 1) * page_size).limit(page_size)).all():
        current = _open_request(db, customer)
        items.append({**customer_output(customer), "rekyc_status": status_of(customer.next_kyc_due, settings),
                      "open_request": {"id": current.id, "reference": current.reference, "status": current.status} if current else None})
    db.commit()
    return {"items": items, "total": total, "page": page, "page_size": page_size, "counts": counts, "due_soon_days": settings.rekyc_due_soon_days}
