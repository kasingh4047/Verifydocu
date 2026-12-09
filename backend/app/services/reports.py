"""Reports and analytics computed from the database, scoped to the caller's bank.

Filters apply to requests by creation date, status and priority. Processing times
come from the immutable audit trail (status-change events) and review decisions.
The platform report for the super admin contains aggregate counts only.
"""

from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from statistics import median

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import AuditEvent, Bank, Document, KycRequest, ReviewDecision, User, VerificationResult

TERMINAL = ("APPROVED", "REJECTED", "CANCELLED")
MAX_RANGE_DAYS = 731


def _today() -> date:
    return datetime.now(timezone.utc).date()


def resolve_range(date_from: date | None, date_to: date | None) -> tuple[date, date]:
    date_to = date_to or _today()
    date_from = date_from or date_to - timedelta(days=29)
    if date_from > date_to:
        raise HTTPException(status_code=422, detail="Start date must not be after end date")
    if (date_to - date_from).days > MAX_RANGE_DAYS:
        raise HTTPException(status_code=422, detail="The date range can span at most two years")
    return date_from, date_to


def scoped(bank_id: str, date_from: date, date_to: date, status: str | None, priority: str | None):
    query = select(KycRequest).where(
        KycRequest.bank_id == bank_id,
        func.date(KycRequest.created_at) >= date_from.isoformat(),
        func.date(KycRequest.created_at) <= date_to.isoformat(),
    )
    if status:
        query = query.where(KycRequest.status == status)
    if priority:
        query = query.where(KycRequest.priority == priority)
    return query


def _stats(hours: list[float]) -> dict:
    if not hours:
        return {"count": 0, "average_hours": None, "median_hours": None, "p90_hours": None}
    ordered = sorted(hours)
    return {"count": len(ordered), "average_hours": round(sum(ordered) / len(ordered), 1), "median_hours": round(median(ordered), 1),
            "p90_hours": round(ordered[min(len(ordered) - 1, int(len(ordered) * 0.9))], 1)}


def _hours(start: datetime, end: datetime) -> float:
    return max((end - start).total_seconds(), 0) / 3600


def _bucket(day: date, monthly: bool) -> str:
    return day.strftime("%Y-%m") if monthly else day.isoformat()


def bank_report(db: Session, bank_id: str, date_from: date | None, date_to: date | None, status: str | None, priority: str | None) -> dict:
    date_from, date_to = resolve_range(date_from, date_to)
    base = scoped(bank_id, date_from, date_to, status, priority)
    ids = base.with_only_columns(KycRequest.id)
    requests = db.scalars(base).all()

    by_status = defaultdict(int)
    for record in requests:
        by_status[record.status] += 1
    approved, rejected = by_status["APPROVED"], by_status["REJECTED"]
    decisions = db.scalars(select(ReviewDecision).where(ReviewDecision.request_id.in_(ids))).all()
    summary = {
        "total": len(requests), "open": sum(1 for record in requests if record.status not in TERMINAL),
        "approved": approved, "rejected": rejected, "cancelled": by_status["CANCELLED"],
        "pending_review": by_status["PENDING_REVIEW"], "correction_required": by_status["CORRECTION_REQUIRED"],
        "failed_verification": sum(1 for record in requests if record.checks_failed > 0),
        "flagged_verification": sum(1 for record in requests if record.checks_flagged > 0),
        "approval_rate": round(approved / (approved + rejected) * 100, 1) if approved + rejected else None,
        "decisions": len(decisions), "overrides": sum(1 for item in decisions if item.override),
        "corrections_requested": sum(1 for item in decisions if item.decision == "CORRECTION_REQUIRED"),
    }

    # Status timelines from the audit trail.
    events = defaultdict(list)
    for request_id, to_status, created_at in db.execute(select(AuditEvent.entity_id, AuditEvent.to_status, AuditEvent.created_at).where(
            AuditEvent.bank_id == bank_id, AuditEvent.entity_type == "KYC_REQUEST", AuditEvent.entity_id.in_(ids),
            AuditEvent.to_status.is_not(None)).order_by(AuditEvent.created_at)):
        events[request_id].append((to_status, created_at))
    end_to_end, automation, review = [], [], []
    for record in requests:
        timeline = events.get(record.id, [])
        decided = next((at for status_, at in reversed(timeline) if status_ in ("APPROVED", "REJECTED")), None)
        submitted = next((at for status_, at in timeline if status_ == "DOCUMENTS_SUBMITTED"), None)
        ready = next((at for status_, at in timeline if status_ == "PENDING_REVIEW"), None)
        if decided:
            end_to_end.append(_hours(record.created_at, decided))
            last_ready = next((at for status_, at in reversed(timeline) if status_ == "PENDING_REVIEW" and at <= decided), None)
            if last_ready:
                review.append(_hours(last_ready, decided))
        if submitted and ready and ready >= submitted:
            automation.append(_hours(submitted, ready))
    processing = {"creation_to_decision": _stats(end_to_end), "submission_to_review_ready": _stats(automation), "review_time": _stats(review)}

    monthly = (date_to - date_from).days > 92
    trend = defaultdict(lambda: {"created": 0, "approved": 0, "rejected": 0})
    cursor = date_from
    while cursor <= date_to:
        trend[_bucket(cursor, monthly)]
        cursor += timedelta(days=1)
    for record in requests:
        trend[_bucket(record.created_at.date(), monthly)]["created"] += 1
        if record.status in ("APPROVED", "REJECTED") and date_from <= record.status_changed_at.date() <= date_to:
            trend[_bucket(record.status_changed_at.date(), monthly)][record.status.lower()] += 1

    documents = defaultdict(lambda: defaultdict(int))
    for category, doc_status, count in db.execute(select(Document.category, Document.status, func.count()).where(
            Document.request_id.in_(ids)).group_by(Document.category, Document.status)):
        documents[category][doc_status] += count
        documents[category]["total"] += count
    checks = db.execute(select(VerificationResult.check_name, VerificationResult.status, func.count(func.distinct(VerificationResult.request_id)))
                        .where(VerificationResult.request_id.in_(ids), VerificationResult.status.in_(("FAILED", "MANUAL_REVIEW", "WARNING")))
                        .group_by(VerificationResult.check_name, VerificationResult.status)).all()
    check_rows = defaultdict(lambda: {"FAILED": 0, "MANUAL_REVIEW": 0, "WARNING": 0})
    for name, check_status, count in checks:
        check_rows[name][check_status] = count
    top_checks = sorted(({"check_name": name, "failed": row["FAILED"], "manual_review": row["MANUAL_REVIEW"], "warning": row["WARNING"]}
                         for name, row in check_rows.items()), key=lambda row: (-row["failed"], -row["manual_review"], -row["warning"]))[:12]

    names = dict(db.execute(select(User.id, User.username).where(User.bank_id == bank_id)).all())
    open_assigned = dict(db.execute(select(KycRequest.assigned_reviewer_id, func.count()).where(
        KycRequest.bank_id == bank_id, KycRequest.status.not_in(TERMINAL), KycRequest.assigned_reviewer_id.is_not(None))
        .group_by(KycRequest.assigned_reviewer_id)).all())
    per_reviewer = defaultdict(lambda: {"decisions": 0, "approved": 0, "rejected": 0, "corrections": 0, "overrides": 0, "review_hours": []})
    for item in decisions:
        row = per_reviewer[item.reviewer_id]
        row["decisions"] += 1
        row[{"APPROVED": "approved", "REJECTED": "rejected", "CORRECTION_REQUIRED": "corrections"}[item.decision]] += 1
        row["overrides"] += int(item.override)
        ready = next((at for status_, at in reversed(events.get(item.request_id, [])) if status_ == "PENDING_REVIEW" and at <= item.created_at), None)
        if ready:
            row["review_hours"].append(_hours(ready, item.created_at))
    reviewers = sorted(({"reviewer": names.get(user_id, "Unknown"), "decisions": row["decisions"], "approved": row["approved"],
                         "rejected": row["rejected"], "corrections": row["corrections"], "overrides": row["overrides"],
                         "average_review_hours": _stats(row["review_hours"])["average_hours"], "open_assigned": open_assigned.get(user_id, 0)}
                        for user_id, row in per_reviewer.items()), key=lambda row: -row["decisions"])
    for user_id, count in open_assigned.items():
        if user_id not in per_reviewer:
            reviewers.append({"reviewer": names.get(user_id, "Unknown"), "decisions": 0, "approved": 0, "rejected": 0, "corrections": 0,
                              "overrides": 0, "average_review_hours": None, "open_assigned": count})

    return {
        "range": {"from": date_from, "to": date_to, "granularity": "month" if monthly else "day"},
        "filters": {"status": status, "priority": priority},
        "summary": summary, "by_status": {key: value for key, value in by_status.items() if value}, "processing": processing,
        "trend": [{"period": period, **values} for period, values in sorted(trend.items())],
        "documents": [{"category": category, **dict(values)} for category, values in sorted(documents.items())],
        "checks": top_checks, "reviewers": reviewers,
    }


def platform_report(db: Session, date_from: date | None, date_to: date | None) -> dict:
    """Bank-wise aggregate counts for the super admin. No customer or request details."""
    date_from, date_to = resolve_range(date_from, date_to)
    rows = []
    for bank in db.scalars(select(Bank).order_by(Bank.name)):
        counts = dict(db.execute(scoped(bank.id, date_from, date_to, None, None)
                                 .with_only_columns(KycRequest.status, func.count()).group_by(KycRequest.status)).all())
        decided = db.execute(scoped(bank.id, date_from, date_to, None, None).with_only_columns(KycRequest.created_at, KycRequest.status_changed_at)
                             .where(KycRequest.status.in_(("APPROVED", "REJECTED")))).all()
        rows.append({"bank_id": bank.id, "bank_name": bank.name, "total": sum(counts.values()),
                     "open": sum(value for key, value in counts.items() if key not in TERMINAL),
                     "approved": counts.get("APPROVED", 0), "rejected": counts.get("REJECTED", 0),
                     "average_processing_hours": _stats([_hours(start, end) for start, end in decided])["average_hours"]})
    return {"range": {"from": date_from, "to": date_to}, "banks": rows}
