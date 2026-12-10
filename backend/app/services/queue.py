"""Reviewer work queue: views over submitted requests, with counts for each tab.

Only requests the customer has actually submitted reach the queue. Drafts, requests
waiting for the customer's documents and requests sent back for correction are not
review work: they stay on the Requests page until the customer submits (and a customer
cannot submit while any requested document fails the upload quality check).
"""

from sqlalchemy import exists, func, or_, select
from sqlalchemy.orm import Session

from app.models import AuditEvent, Customer, KycRequest, User
from app.services import sla
from app.services.requests import PRIORITY_RANK, request_output, scoped_requests
from app.services.sla import REVIEW_STATUSES


def _resubmitted():
    """Submitted requests that were previously returned to the customer for correction."""
    return exists().where(AuditEvent.entity_type == "KYC_REQUEST", AuditEvent.entity_id == KycRequest.id,
                          AuditEvent.bank_id == KycRequest.bank_id, AuditEvent.to_status == "CORRECTION_REQUIRED")


def _views(db: Session, user: User) -> dict:
    review = KycRequest.status.in_(REVIEW_STATUSES)
    return {
        "pending_review": KycRequest.status == "PENDING_REVIEW",
        **sla.queue_conditions(db, user.bank_id),
        "failed_checks": review & (KycRequest.checks_failed > 0),
        "flagged": review & (KycRequest.checks_flagged > 0),
        "correction": review & _resubmitted(),
        "high_priority": review & KycRequest.priority.in_(("HIGH", "URGENT")),
        "unassigned": review & KycRequest.assigned_reviewer_id.is_(None),
        "mine": review & (KycRequest.assigned_reviewer_id == user.id),
        "all": review,
    }


SORTS = {
    "priority": lambda: (PRIORITY_RANK.desc(), KycRequest.status_changed_at.asc()),
    "waiting": lambda: (KycRequest.status_changed_at.asc(),),
    "due_date": lambda: (KycRequest.due_date.is_(None), KycRequest.due_date.asc(), PRIORITY_RANK.desc()),
    "deadline": lambda: (KycRequest.review_due_at.is_(None), KycRequest.review_due_at.asc(), PRIORITY_RANK.desc()),
    "checks": lambda: (KycRequest.checks_failed.desc(), KycRequest.checks_flagged.desc(), KycRequest.status_changed_at.asc()),
}


def review_queue(db: Session, user: User, view: str, search: str, priority: str | None, reviewer: str | None,
                 sort: str, page: int, page_size: int) -> dict:
    views = _views(db, user)
    base = scoped_requests(user)
    counts = {name: db.scalar(select(func.count()).select_from(base.where(condition).subquery())) for name, condition in views.items()}
    query = base.where(views[view]).join(Customer, (Customer.id == KycRequest.customer_id) & (Customer.bank_id == KycRequest.bank_id))
    if search:
        query = query.where(or_(Customer.normalized_name.contains(search.casefold(), autoescape=True),
                                KycRequest.reference.contains(search.upper(), autoescape=True),
                                Customer.reference.contains(search.upper(), autoescape=True)))
    if priority:
        query = query.where(KycRequest.priority == priority)
    if reviewer == "unassigned":
        query = query.where(KycRequest.assigned_reviewer_id.is_(None))
    elif reviewer:
        query = query.where(KycRequest.assigned_reviewer_id == reviewer)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.scalars(query.order_by(*SORTS[sort](), KycRequest.id).offset((page - 1) * page_size).limit(page_size)).all()
    return {"items": [request_output(db, row, user) for row in rows], "total": total, "page": page, "page_size": page_size, "counts": counts}
