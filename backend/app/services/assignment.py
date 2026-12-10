"""Automatic reviewer assignment.

When a customer submits, the request goes to the bank's available reviewer with the fewest
open requests. Staff can still change the reviewer, and a bank can turn this off in Settings.
Only the reviewer is chosen here; the decision stays with that person.
"""

from sqlalchemy import exists, func, or_, select
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.models import AuditEvent, BankSettings, KycRequest, User
from app.security import Role
from app.services import notifications
from app.services.common import audit

CLOSED_STATUSES = ("APPROVED", "REJECTED", "CANCELLED")
WAITING_STATUSES = ("DOCUMENTS_SUBMITTED", "VERIFICATION_IN_PROGRESS")


def open_assignments(db: Session, bank_id: str) -> dict[str, int]:
    """Open requests per reviewer, as shown in Settings, Users."""
    return dict(db.execute(
        select(KycRequest.assigned_reviewer_id, func.count())
        .where(KycRequest.bank_id == bank_id, KycRequest.assigned_reviewer_id.is_not(None), KycRequest.status.not_in(CLOSED_STATUSES))
        .group_by(KycRequest.assigned_reviewer_id)).all())


def pick_reviewer(db: Session, bank_id: str) -> str | None:
    # A reviewer who still has a temporary password has not signed in yet, so they get no work.
    reviewers = db.scalars(select(User).where(
        User.bank_id == bank_id, User.role == Role.BANK_REVIEWER, User.is_active.is_(True), User.is_available.is_(True),
        User.must_change_password.is_(False)).order_by(User.username)).all()
    if not reviewers:
        return None
    counts = open_assignments(db, bank_id)
    return min(reviewers, key=lambda reviewer: counts.get(reviewer.id, 0)).id


def enabled(db: Session, bank_id: str) -> bool:
    settings = db.get(BankSettings, bank_id)
    return settings is None or settings.auto_assign_reviewers


def auto_assign(db: Session, record: KycRequest) -> bool:
    """Give a submitted request a reviewer if it has none who can work on it (caller commits)."""
    if not enabled(db, record.bank_id):
        return False
    previous = record.assigned_reviewer_id
    if previous and db.scalar(select(User.id).where(User.id == previous, User.role == Role.BANK_REVIEWER, User.is_active.is_(True))):
        return False  # a resubmitted request stays with the reviewer who knows it
    reviewer_id = pick_reviewer(db, record.bank_id)
    if reviewer_id is None:
        return False
    record.assigned_reviewer_id = reviewer_id
    audit(db, None, "REVIEWER_ASSIGNED", "KYC_REQUEST", record.id, from_reviewer_id=previous, to_reviewer_id=reviewer_id,
          actor_type="SYSTEM", bank_id=record.bank_id, details={"automatic": True})
    notifications.notify(db, record, "ASSIGNED", [reviewer_id])
    return True


def assign_waiting_requests(db: Session) -> int:
    """Assign submitted requests that found no available reviewer, oldest first (run by the worker).

    A request that staff unassigned after its submission is left for staff.
    """
    unassigned_by_staff = exists().where(
        AuditEvent.entity_type == "KYC_REQUEST", AuditEvent.entity_id == KycRequest.id, AuditEvent.action == "REVIEWER_ASSIGNED",
        AuditEvent.to_reviewer_id.is_(None), or_(KycRequest.review_started_at.is_(None), AuditEvent.created_at >= KycRequest.review_started_at))
    waiting = (KycRequest.status.in_(WAITING_STATUSES), KycRequest.assigned_reviewer_id.is_(None), ~unassigned_by_staff)
    assigned = 0
    for bank_id in db.scalars(select(KycRequest.bank_id).where(*waiting).distinct()).all():
        if not enabled(db, bank_id):
            continue
        ids = db.scalars(select(KycRequest.id).where(KycRequest.bank_id == bank_id, *waiting)
                         .order_by(KycRequest.review_started_at, KycRequest.id).limit(100)).all()
        for request_id in ids:
            # Re-read each one: staff may have assigned or closed it since the list was made.
            record = db.scalar(select(KycRequest).where(KycRequest.id == request_id, *waiting).execution_options(populate_existing=True))
            if record is None:
                continue
            if not auto_assign(db, record):
                break  # nobody is available in this bank
            try:
                db.commit()
                assigned += 1
            except StaleDataError:
                db.rollback()  # changed at the same moment; the next run looks again
    return assigned
