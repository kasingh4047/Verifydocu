"""Read-only, role-scoped dashboard analytics.

All figures are derived from persisted KYC requests and their audit events.
Queries reuse ``scoped_requests`` so tenant and reviewer-assignment isolation
match the request APIs exactly. Bucketing is done in Python over per-day
aggregates so the SQL stays portable (SQLite today, PostgreSQL later).
"""

from datetime import date, datetime, timedelta, timezone
from enum import StrEnum

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import AuditEvent, KycRequest, User
from app.services.requests import scoped_requests


DECISION_STATUSES = ("APPROVED", "REJECTED")


class TrendPeriod(StrEnum):
    DAILY = "daily"
    WEEKLY = "weekly"
    MONTHLY = "monthly"


# Number of buckets returned for each period, ending with the current bucket.
BUCKET_COUNTS = {TrendPeriod.DAILY: 14, TrendPeriod.WEEKLY: 12, TrendPeriod.MONTHLY: 12}


def _today() -> date:
    return datetime.now(timezone.utc).date()


def _bucket_start(day: date, period: TrendPeriod) -> date:
    if period == TrendPeriod.WEEKLY:
        return day - timedelta(days=day.weekday())
    if period == TrendPeriod.MONTHLY:
        return day.replace(day=1)
    return day


def _previous_bucket(start: date, period: TrendPeriod) -> date:
    if period == TrendPeriod.WEEKLY:
        return start - timedelta(days=7)
    if period == TrendPeriod.MONTHLY:
        return (start - timedelta(days=1)).replace(day=1)
    return start - timedelta(days=1)


def _bucket_starts(period: TrendPeriod, today: date) -> list[date]:
    starts = [_bucket_start(today, period)]
    while len(starts) < BUCKET_COUNTS[period]:
        starts.append(_previous_bucket(starts[-1], period))
    return list(reversed(starts))


def _as_date(value) -> date:
    return value if isinstance(value, date) else date.fromisoformat(str(value))


def trends(db: Session, user: User, period: TrendPeriod, today: date | None = None):
    starts = _bucket_starts(period, today or _today())
    window_start = starts[0].isoformat()
    scoped_ids = scoped_requests(user).with_only_columns(KycRequest.id)
    buckets = {start: {"created": 0, "approved": 0, "rejected": 0} for start in starts}

    created_day = func.date(KycRequest.created_at)
    created_rows = db.execute(
        select(created_day, func.count())
        .where(KycRequest.id.in_(scoped_ids), created_day >= window_start)
        .group_by(created_day)
    ).all()
    for day, count in created_rows:
        start = _bucket_start(_as_date(day), period)
        if start in buckets:
            buckets[start]["created"] += count

    decided_day = func.date(AuditEvent.created_at)
    decision_rows = db.execute(
        select(decided_day, AuditEvent.to_status, func.count())
        .where(
            AuditEvent.bank_id == user.bank_id,
            AuditEvent.entity_type == "KYC_REQUEST",
            AuditEvent.entity_id.in_(scoped_ids),
            AuditEvent.to_status.in_(DECISION_STATUSES),
            decided_day >= window_start,
        )
        .group_by(decided_day, AuditEvent.to_status)
    ).all()
    for day, to_status, count in decision_rows:
        start = _bucket_start(_as_date(day), period)
        if start in buckets:
            buckets[start]["approved" if to_status == "APPROVED" else "rejected"] += count

    return {
        "period": period.value,
        "buckets": [{"start": start, **values} for start, values in buckets.items()],
    }


def performance(db: Session, user: User):
    """Decision outcomes and turnaround for the caller's scope.

    Turnaround is measured from request creation to the first audit event that
    moved the request into a decision status. Values are ``None`` when no
    request in scope has been decided, rather than reporting a misleading zero.
    """
    scoped_ids = scoped_requests(user).with_only_columns(KycRequest.id)
    first_decision = (
        select(AuditEvent.entity_id.label("request_id"), func.min(AuditEvent.created_at).label("decided_at"))
        .where(
            AuditEvent.bank_id == user.bank_id,
            AuditEvent.entity_type == "KYC_REQUEST",
            AuditEvent.entity_id.in_(scoped_ids),
            AuditEvent.to_status.in_(DECISION_STATUSES),
        )
        .group_by(AuditEvent.entity_id)
        .subquery()
    )
    rows = db.execute(
        select(KycRequest.created_at, first_decision.c.decided_at)
        .join(first_decision, first_decision.c.request_id == KycRequest.id)
    ).all()
    durations = []
    for created_at, decided_at in rows:
        decided = decided_at if isinstance(decided_at, datetime) else datetime.fromisoformat(str(decided_at))
        durations.append(max((decided - created_at).total_seconds(), 0))

    status_counts = dict(db.execute(
        select(KycRequest.status, func.count())
        .where(KycRequest.id.in_(scoped_ids), KycRequest.status.in_(DECISION_STATUSES))
        .group_by(KycRequest.status)
    ).all())
    approved = status_counts.get("APPROVED", 0)
    rejected = status_counts.get("REJECTED", 0)
    decided_total = approved + rejected
    return {
        "approved": approved,
        "rejected": rejected,
        "decided": decided_total,
        "approval_rate": round(approved / decided_total * 100, 1) if decided_total else None,
        "average_turnaround_hours": round(sum(durations) / len(durations) / 3600, 1) if durations else None,
        "turnaround_sample_size": len(durations),
    }
