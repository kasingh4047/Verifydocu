from datetime import date

from fastapi import HTTPException
from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session, aliased

from app.models import AuditEvent, Customer, KycRequest, OnboardingToken, User
from app.models.kyc import new_request_id, utcnow
from app.models.vocabulary import new_request_reference
from app.schemas import RequestInput, RequestStatus, RequestUpdate
from app.security import Role
from app.services import workflow
from app.services import notifications, sla
from app.services.common import audit, check_version, commit, flush
from app.services.customers import build_customer, find_customer

PRIORITY_RANK = case({"URGENT": 4, "HIGH": 3, "NORMAL": 2, "LOW": 1}, value=KycRequest.priority)
REQUEST_SORTS = {
    "created_at": KycRequest.created_at, "priority": PRIORITY_RANK, "status": KycRequest.status,
    "due_date": KycRequest.due_date, "reference": KycRequest.reference,
}


def scoped_requests(user: User):
    query = select(KycRequest).where(KycRequest.bank_id == user.bank_id)
    if user.role == Role.BANK_REVIEWER:
        query = query.where(KycRequest.assigned_reviewer_id == user.id)
    return query


def get_request(db: Session, user: User, request_id: str) -> KycRequest:
    record = db.scalar(scoped_requests(user).where(KycRequest.id == request_id))
    if record is None:
        raise HTTPException(status_code=404, detail="Request not found")
    return record


def _username(db: Session, user_id: str | None, bank_id: str) -> str | None:
    if not user_id:
        return None
    return db.scalar(select(User.username).where(User.id == user_id, User.bank_id == bank_id))


def request_output(db: Session, record: KycRequest, user: User | None = None):
    customer = db.execute(select(Customer.full_name, Customer.reference).where(
        Customer.id == record.customer_id, Customer.bank_id == record.bank_id,
    )).one()
    actor = workflow.actor_for(user) if user else None
    is_assigned = bool(user) and record.assigned_reviewer_id == user.id
    sla_status = sla.status_of(db, record)
    return {
        "id": record.id, "reference": record.reference, "bank_id": record.bank_id,
        "customer_id": record.customer_id, "customer_name": customer.full_name, "customer_reference": customer.reference,
        "created_by": record.created_by, "created_by_name": _username(db, record.created_by, record.bank_id),
        "assigned_reviewer_id": record.assigned_reviewer_id, "reviewer_name": _username(db, record.assigned_reviewer_id, record.bank_id),
        "assigned_executive_id": record.assigned_executive_id, "executive_name": _username(db, record.assigned_executive_id, record.bank_id),
        "priority": record.priority, "due_date": record.due_date, "required_documents": record.required_documents,
        "status": record.status, "status_reason": record.status_reason, "remarks": record.remarks,
        "created_at": record.created_at, "updated_at": record.updated_at, "version": record.version,
        "status_changed_at": record.status_changed_at, "checks_failed": record.checks_failed, "checks_flagged": record.checks_flagged,
        "sla_status": sla_status, "sla_due_at": record.review_due_at if sla_status else None,
        "allowed_transitions": workflow.allowed_targets(record.status, actor, is_assigned_reviewer=is_assigned),
    }


def list_requests(db: Session, user: User, search: str, status: RequestStatus | None, date_from: date | None, date_to: date | None,
                  page: int, page_size: int, *, priority: str | None = None, customer_id: str | None = None,
                  reviewer: str | None = None, executive: str | None = None, sort: str = "created_at", order: str = "desc"):
    if date_from and date_to and date_from > date_to:
        raise HTTPException(status_code=422, detail="Start date must not be after end date")
    query = scoped_requests(user).join(Customer, (Customer.id == KycRequest.customer_id) & (Customer.bank_id == KycRequest.bank_id))
    if search:
        query = query.where(or_(
            Customer.normalized_name.contains(search.casefold(), autoescape=True),
            KycRequest.id.contains(search.upper(), autoescape=True),
            KycRequest.reference.contains(search.upper(), autoescape=True),
            Customer.reference.contains(search.upper(), autoescape=True),
        ))
    if status:
        query = query.where(KycRequest.status == status)
    if priority:
        query = query.where(KycRequest.priority == priority)
    if customer_id:
        query = query.where(KycRequest.customer_id == customer_id)
    for column, value in ((KycRequest.assigned_reviewer_id, reviewer), (KycRequest.assigned_executive_id, executive)):
        if value == "unassigned":
            query = query.where(column.is_(None))
        elif value == "me":
            query = query.where(column == user.id)
        elif value:
            query = query.where(column == value)
    if date_from:
        query = query.where(func.date(KycRequest.created_at) >= date_from.isoformat())
    if date_to:
        query = query.where(func.date(KycRequest.created_at) <= date_to.isoformat())
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    column = REQUEST_SORTS.get(sort, KycRequest.created_at)
    direction = column.asc() if order == "asc" else column.desc()
    records = db.scalars(query.order_by(direction, KycRequest.created_at.desc(), KycRequest.id.desc())
                         .offset((page - 1) * page_size).limit(page_size)).all()
    return {"items": [request_output(db, record, user) for record in records], "total": total, "page": page, "page_size": page_size}


def _active_member(db: Session, user: User, member_id: str, role: Role, label: str) -> User:
    member = db.scalar(select(User).where(
        User.id == member_id, User.bank_id == user.bank_id, User.role == role, User.is_active.is_(True),
    ))
    if member is None:
        raise HTTPException(status_code=422, detail=f"{label} must be an active {label.lower()} from your bank")
    return member


def _unique_reference(db: Session) -> str:
    for _ in range(10):
        reference = new_request_reference()
        if db.scalar(select(KycRequest.id).where(KycRequest.reference == reference)) is None:
            return reference
    raise HTTPException(status_code=503, detail="Could not allocate a request reference; try again")


def create_request(db: Session, user: User, payload: RequestInput) -> KycRequest:
    if payload.new_customer:
        customer = build_customer(db, user, payload.new_customer)
        flush(db)
    else:
        customer = find_customer(db, user, payload.customer_id)
    if customer.status != "ACTIVE":
        raise HTTPException(status_code=409, detail="Cannot create a request for an inactive customer")
    if payload.assigned_executive_id:
        _active_member(db, user, payload.assigned_executive_id, Role.KYC_EXECUTIVE, "Executive")
    if payload.assigned_reviewer_id:
        _active_member(db, user, payload.assigned_reviewer_id, Role.BANK_REVIEWER, "Reviewer")
    status = RequestStatus.DRAFT if payload.save_as_draft else RequestStatus.INITIATED
    record = KycRequest(
        id=new_request_id(), reference=_unique_reference(db), bank_id=user.bank_id, customer_id=customer.id,
        created_by=user.id, status=status.value, priority=payload.priority, due_date=payload.due_date,
        required_documents=payload.required_documents, remarks=payload.remarks,
        assigned_executive_id=payload.assigned_executive_id, assigned_reviewer_id=payload.assigned_reviewer_id,
    )
    db.add(record)
    audit(db, user, "REQUEST_CREATED", "KYC_REQUEST", record.id, to_status=record.status,
          to_reviewer_id=record.assigned_reviewer_id,
          details={"reference": record.reference, "priority": record.priority, "executive_id": record.assigned_executive_id})
    notifications.notify(db, record, "ASSIGNED", [record.assigned_reviewer_id, record.assigned_executive_id], user)
    commit(db)
    db.refresh(record)
    return record


def update_request(db: Session, user: User, request_id: str, payload: RequestUpdate) -> KycRequest:
    record = get_request(db, user, request_id)
    check_version(record.version, payload.version)
    if record.status not in workflow.EDITABLE_STATUSES:
        raise HTTPException(status_code=409, detail="Only draft or initiated requests can be edited")
    values = payload.model_dump(exclude={"version"}, exclude_none=False)
    if values["priority"] is None:
        values.pop("priority")
    changed = sorted(key for key, value in values.items() if getattr(record, key) != value)
    for key, value in values.items():
        setattr(record, key, value)
    audit(db, user, "REQUEST_UPDATED", "KYC_REQUEST", record.id, details={"fields": changed})
    commit(db)
    db.refresh(record)
    return record


def _ensure_open(record: KycRequest, action: str) -> None:
    if record.status in workflow.TERMINAL_STATUSES:
        raise HTTPException(status_code=409, detail=f"{action} is not permitted for a closed request")


def assign_reviewer(db: Session, user: User, request_id: str, reviewer_id: str | None, version: int) -> KycRequest:
    record = get_request(db, user, request_id)
    check_version(record.version, version)
    _ensure_open(record, "Reviewer assignment")
    if record.status == "PENDING_REVIEW" and not reviewer_id:
        raise HTTPException(status_code=409, detail="A request under review must keep an assigned reviewer")
    if reviewer_id:
        _active_member(db, user, reviewer_id, Role.BANK_REVIEWER, "Reviewer")
    previous_reviewer_id = record.assigned_reviewer_id
    record.assigned_reviewer_id = reviewer_id
    audit(db, user, "REVIEWER_ASSIGNED", "KYC_REQUEST", record.id, from_reviewer_id=previous_reviewer_id, to_reviewer_id=reviewer_id)
    if reviewer_id and reviewer_id != previous_reviewer_id:
        notifications.notify(db, record, "ASSIGNED", [reviewer_id], user)
        if record.status == "PENDING_REVIEW":
            notifications.notify(db, record, "REVIEW_PENDING", [reviewer_id], user)
    if reviewer_id:
        # Checks may have finished while nobody was assigned: hand the request to the reviewer now.
        from app.verification.jobs import route_to_review
        route_to_review(db, record)
    commit(db)
    db.refresh(record)
    return record


def assign_executive(db: Session, user: User, request_id: str, executive_id: str | None, version: int) -> KycRequest:
    record = get_request(db, user, request_id)
    check_version(record.version, version)
    _ensure_open(record, "Executive assignment")
    if executive_id:
        _active_member(db, user, executive_id, Role.KYC_EXECUTIVE, "Executive")
    previous = record.assigned_executive_id
    record.assigned_executive_id = executive_id
    audit(db, user, "EXECUTIVE_ASSIGNED", "KYC_REQUEST", record.id, details={"from_executive_id": previous, "to_executive_id": executive_id})
    if executive_id and executive_id != previous:
        notifications.notify(db, record, "ASSIGNED", [executive_id], user)
    commit(db)
    db.refresh(record)
    return record


def change_priority(db: Session, user: User, request_id: str, priority: str, version: int) -> KycRequest:
    record = get_request(db, user, request_id)
    check_version(record.version, version)
    _ensure_open(record, "Priority change")
    previous = record.priority
    record.priority = priority
    if record.status in sla.REVIEW_STATUSES:
        sla.set_deadline(db, record)
    audit(db, user, "PRIORITY_CHANGED", "KYC_REQUEST", record.id, details={"from": previous, "to": priority})
    commit(db)
    db.refresh(record)
    return record


def revoke_active_links(db: Session, record: KycRequest) -> int:
    tokens = db.scalars(select(OnboardingToken).where(
        OnboardingToken.request_id == record.id, OnboardingToken.revoked_at.is_(None),
    )).all()
    now = utcnow()
    for token in tokens:
        token.revoked_at = now
    return len(tokens)


def apply_transition(db: Session, record: KycRequest, target: str, *, actor: workflow.Actor, user: User | None,
                     reason: str | None = None) -> None:
    """Validate and stage a status change plus its audit event (caller commits)."""
    workflow.ensure_transition(
        record.status, target, actor, reason=reason, has_reviewer=bool(record.assigned_reviewer_id),
        is_assigned_reviewer=bool(user) and record.assigned_reviewer_id == user.id,
    )
    old_status = record.status
    record.status = target
    record.status_changed_at = utcnow()
    if target == "DOCUMENTS_SUBMITTED":
        sla.start_clock(db, record, record.status_changed_at)
    record.status_reason = reason if target in workflow.REASON_REQUIRED | {"CANCELLED"} else None
    action = "REQUEST_CANCELLED" if target == "CANCELLED" else "STATUS_CHANGED"
    details = {"reason": reason} if reason else None
    if target in workflow.TERMINAL_STATUSES - {"APPROVED", "REJECTED"} and revoke_active_links(db, record):
        details = {**(details or {}), "onboarding_links_revoked": True}
    audit(db, user, action, "KYC_REQUEST", record.id, from_status=old_status, to_status=target, details=details,
          actor_type="USER" if user else actor.value, bank_id=record.bank_id)
    notifications.on_transition(db, record, target, user)


def change_status(db: Session, user: User, request_id: str, version: int, target: str, reason: str | None = None) -> KycRequest:
    if user.role == Role.BANK_REVIEWER and str(target) in {"APPROVED", "REJECTED", "CORRECTION_REQUIRED"}:
        # Reviewer decisions always go through the review policy (no override via this endpoint).
        from app.services.review import decide
        return decide(db, user, request_id, str(target), version, reason)
    record = get_request(db, user, request_id)
    check_version(record.version, version)
    apply_transition(db, record, str(target), actor=workflow.actor_for(user), user=user, reason=reason)
    commit(db)
    db.refresh(record)
    return record


def history(db: Session, user: User, request_id: str):
    record = get_request(db, user, request_id)
    actor = aliased(User)
    rows = db.execute(
        select(AuditEvent, actor.username)
        .outerjoin(actor, (actor.id == AuditEvent.actor_id) & (actor.bank_id == AuditEvent.bank_id))
        .where(AuditEvent.bank_id == user.bank_id, or_(
            AuditEvent.entity_type.in_(("KYC_REQUEST", "ONBOARDING_LINK")) & (AuditEvent.entity_id == record.id),
            # Document activity for this request; routine views stay in the audit log only.
            (AuditEvent.entity_type == "DOCUMENT") & (AuditEvent.details["request_id"].as_string() == record.id)
            & (AuditEvent.action != "DOCUMENT_VIEWED"),
        ))
        .order_by(AuditEvent.created_at, AuditEvent.id)
    ).all()
    events = []
    for event, username in rows:
        item = {column: getattr(event, column) for column in (
            "id", "actor_id", "actor_type", "bank_id", "action", "entity_type", "entity_id", "created_at",
            "from_status", "to_status", "from_reviewer_id", "to_reviewer_id", "details")}
        item["actor_name"] = username or ("Customer" if event.actor_type == "CUSTOMER" else "System" if event.actor_type == "SYSTEM" else None)
        events.append(item)
    return events


def summary(db: Session, user: User):
    rows = db.execute(select(KycRequest.status, func.count()).where(
        KycRequest.id.in_(scoped_requests(user).with_only_columns(KycRequest.id))
    ).group_by(KycRequest.status)).all()
    counts = dict(rows)
    return {
        "total": sum(counts.values()),
        "pending": sum(counts.get(status, 0) for status in ("DRAFT", "INITIATED", "AWAITING_DOCUMENTS", "CORRECTION_REQUIRED")),
        "in_progress": sum(counts.get(status, 0) for status in ("DOCUMENTS_SUBMITTED", "VERIFICATION_IN_PROGRESS")),
        "completed": counts.get("APPROVED", 0),
        "rejected": counts.get("REJECTED", 0),
        "requiring_review": counts.get("PENDING_REVIEW", 0),
        "awaiting_customer": sum(counts.get(status, 0) for status in ("AWAITING_DOCUMENTS", "CORRECTION_REQUIRED")),
        "correction_required": counts.get("CORRECTION_REQUIRED", 0),
    }
