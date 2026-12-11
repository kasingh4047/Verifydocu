from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models import Customer, KycRequest, User
from app.models.security import new_id
from app.models.vocabulary import new_customer_reference
from app.schemas import CustomerInput, CustomerUpdate, normalize_email
from app.services.common import audit, check_version, commit

CUSTOMER_SORTS = {"created_at": Customer.created_at, "full_name": Customer.normalized_name, "reference": Customer.reference}


def find_customer(db: Session, user: User, customer_id: str) -> Customer:
    customer = db.scalar(select(Customer).where(Customer.id == customer_id, Customer.bank_id == user.bank_id))
    if customer is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    return customer


def _latest_status():
    return (
        select(KycRequest.status)
        .where(KycRequest.customer_id == Customer.id, KycRequest.bank_id == Customer.bank_id)
        .order_by(KycRequest.created_at.desc(), KycRequest.id.desc())
        .limit(1)
        .correlate(Customer)
        .scalar_subquery()
    )


def _request_count():
    return (
        select(func.count(KycRequest.id))
        .where(KycRequest.customer_id == Customer.id, KycRequest.bank_id == Customer.bank_id)
        .correlate(Customer)
        .scalar_subquery()
    )


def customer_output(customer: Customer, kyc_status: str | None = None, request_count: int = 0) -> dict:
    return {
        "id": customer.id, "reference": customer.reference, "full_name": customer.full_name, "email": customer.email,
        "mobile": customer.mobile, "date_of_birth": customer.date_of_birth, "address": customer.address,
        "status": customer.status, "created_at": customer.created_at, "updated_at": customer.updated_at,
        "version": customer.version, "kyc_status": kyc_status, "request_count": request_count,
        "risk_level": customer.risk_level, "last_kyc_at": customer.last_kyc_at, "next_kyc_due": customer.next_kyc_due,
    }


def customer_detail(db: Session, user: User, customer_id: str) -> dict:
    row = db.execute(
        select(Customer, _latest_status(), _request_count())
        .where(Customer.id == customer_id, Customer.bank_id == user.bank_id)
    ).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    return customer_output(*row)


def list_customers(db: Session, user: User, search: str, page: int, page_size: int, status: str | None = None,
                   kyc_status: str | None = None, sort: str = "created_at", order: str = "desc"):
    latest = _latest_status()
    query = select(Customer, latest.label("kyc_status"), _request_count().label("request_count")).where(Customer.bank_id == user.bank_id)
    if search:
        query = query.where(or_(
            Customer.normalized_name.contains(search.casefold(), autoescape=True),
            func.lower(Customer.email).contains(search.casefold(), autoescape=True),
            Customer.id.contains(search, autoescape=True),
            Customer.reference.contains(search.upper(), autoescape=True),
            Customer.mobile.contains(search, autoescape=True),
        ))
    if status:
        query = query.where(Customer.status == status)
    if kyc_status == "NONE":
        query = query.where(latest.is_(None))
    elif kyc_status:
        query = query.where(latest == kyc_status)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    column = CUSTOMER_SORTS.get(sort, Customer.created_at)
    ordering = [column.asc() if order == "asc" else column.desc(), Customer.id.desc()]
    rows = db.execute(query.order_by(*ordering).offset((page - 1) * page_size).limit(page_size)).all()
    return {"items": [customer_output(*row) for row in rows], "total": total, "page": page, "page_size": page_size}


def potential_duplicates(db: Session, user: User, full_name: str, email: str | None, exclude_id: str | None):
    name = " ".join(full_name.split()).casefold()
    try:
        email = normalize_email(email)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    filters = []
    if name:
        filters.append(Customer.normalized_name == name)
    if email:
        filters.append(Customer.email == email)
    if not filters:
        return []
    query = select(Customer).where(Customer.bank_id == user.bank_id, or_(*filters))
    if exclude_id:
        query = query.where(Customer.id != exclude_id)
    return [customer_output(item) for item in db.scalars(query.order_by(Customer.full_name, Customer.id).limit(20)).all()]


def _unique_reference(db: Session) -> str:
    for _ in range(10):
        reference = new_customer_reference()
        if db.scalar(select(Customer.id).where(Customer.reference == reference)) is None:
            return reference
    raise HTTPException(status_code=503, detail="Could not allocate a customer reference; try again")


def build_customer(db: Session, user: User, payload: CustomerInput) -> Customer:
    """Stage a new customer and its audit event without committing."""
    customer = Customer(
        id=new_id(), reference=_unique_reference(db), bank_id=user.bank_id,
        normalized_name=payload.full_name.casefold(), **payload.model_dump(),
    )
    db.add(customer)
    audit(db, user, "CUSTOMER_CREATED", "CUSTOMER", customer.id, details={"reference": customer.reference})
    return customer


def create_customer(db: Session, user: User, payload: CustomerInput) -> dict:
    customer = build_customer(db, user, payload)
    commit(db)
    db.refresh(customer)
    return customer_output(customer)


def update_customer(db: Session, user: User, customer_id: str, payload: CustomerUpdate) -> dict:
    customer = find_customer(db, user, customer_id)
    check_version(customer.version, payload.version)
    changed = sorted(key for key, value in payload.model_dump(exclude={"version"}).items() if getattr(customer, key) != value)
    for key, value in payload.model_dump(exclude={"version"}).items():
        setattr(customer, key, value)
    customer.normalized_name = customer.full_name.casefold()
    # Record which fields changed, not their values, to keep personal data out of the audit log.
    audit(db, user, "CUSTOMER_UPDATED", "CUSTOMER", customer.id, details={"fields": changed})
    commit(db)
    return customer_detail(db, user, customer.id)
