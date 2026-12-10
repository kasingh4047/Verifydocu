"""Review SLA: how long reviewers have to decide a submitted request.

The clock starts when the customer submits, so time spent running checks or waiting for a
reviewer to be assigned counts, and it restarts when the customer resubmits after a
correction. Limits are elapsed (calendar) hours per priority, set by each bank.

The deadline is stored on the request: later settings changes do not move deadlines that
were already given. Changing a request's priority recalculates it from the original start.
"""

from datetime import datetime, timedelta

from sqlalchemy import and_, or_
from sqlalchemy.orm import Session

from app.models import BankSettings, KycRequest
from app.models.kyc import utcnow
from app.models.vocabulary import DEFAULT_SLA_HOURS

REVIEW_STATUSES = ("DOCUMENTS_SUBMITTED", "VERIFICATION_IN_PROGRESS", "PENDING_REVIEW")
# A request is "due soon" in the last quarter of its time limit.
DUE_SOON_SHARE = 0.25


def limits(db: Session, bank_id: str) -> dict[str, int]:
    settings = db.get(BankSettings, bank_id)
    if settings is None:
        return dict(DEFAULT_SLA_HOURS)
    return {priority: getattr(settings, f"sla_{priority.lower()}_hours") for priority in DEFAULT_SLA_HOURS}


def set_deadline(db: Session, record: KycRequest) -> None:
    """(Re)calculate the deadline from the clock start and current priority (caller commits)."""
    if record.review_started_at is not None:
        record.review_due_at = record.review_started_at + timedelta(hours=limits(db, record.bank_id)[record.priority])


def start_clock(db: Session, record: KycRequest, now: datetime) -> None:
    record.review_started_at = now
    set_deadline(db, record)


def _due_soon_cutoff(hours: int, now: datetime) -> datetime:
    return now + timedelta(hours=hours * DUE_SOON_SHARE)


def status_of(db: Session, record: KycRequest) -> str | None:
    """ON_TIME, DUE_SOON or OVERDUE; None unless the request is waiting for a review decision."""
    if record.status not in REVIEW_STATUSES or record.review_due_at is None:
        return None
    now = utcnow()
    if record.review_due_at <= now:
        return "OVERDUE"
    return "DUE_SOON" if record.review_due_at <= _due_soon_cutoff(limits(db, record.bank_id)[record.priority], now) else "ON_TIME"


def queue_conditions(db: Session, bank_id: str) -> dict:
    """SQL equivalents of status_of for the queue views."""
    now = utcnow()
    in_review = KycRequest.status.in_(REVIEW_STATUSES)
    return {
        "overdue": in_review & (KycRequest.review_due_at <= now),
        "due_soon": in_review & (KycRequest.review_due_at > now) & or_(*(
            and_(KycRequest.priority == priority, KycRequest.review_due_at <= _due_soon_cutoff(hours, now))
            for priority, hours in limits(db, bank_id).items())),
    }
