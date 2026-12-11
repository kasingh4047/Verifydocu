"""Manual review: approval policy, decisions, comments and queue counters.

Approval requires (1) automated verification to have finished for every current
document version, (2) every required document to be accepted by the reviewer, and
(3) no FAILED result among the bank's mandatory checks. A mandatory-check failure can
be overridden only when the bank allows it, with a documented justification. Missing
or unaccepted documents can never be overridden. Every decision is recorded in
review_decisions and audited.
"""

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Document, KycRequest, ReviewComment, ReviewDecision, User, VerificationJob, VerificationResult
from app.models.kyc import utcnow
from app.security import Role, STAFF_ROLES
from app.services import settings as bank_settings
from app.services import rekyc, workflow
from app.services.common import audit, check_version, commit
from app.services.requests import apply_transition, get_request

DECISIONS = ("APPROVED", "REJECTED", "CORRECTION_REQUIRED")
MIN_REASON = 10
MIN_OVERRIDE_REASON = 20


def latest_results(db: Session, record: KycRequest) -> list[VerificationResult]:
    """Results of the latest finished job for each current document version, plus the latest request-level run."""
    results = []
    for document in db.scalars(select(Document).where(Document.request_id == record.id, Document.current_version_id.is_not(None))):
        job_id = db.scalar(select(VerificationJob.id).where(
            VerificationJob.version_id == document.current_version_id, VerificationJob.status.in_(("COMPLETED", "FAILED")),
        ).order_by(VerificationJob.created_at.desc()).limit(1))
        if job_id:
            results.extend(db.scalars(select(VerificationResult).where(VerificationResult.run_id == job_id)))
    run = db.scalar(select(VerificationResult.run_id).where(VerificationResult.request_id == record.id, VerificationResult.document_id.is_(None))
                    .order_by(VerificationResult.processed_at.desc()).limit(1))
    if run:
        results.extend(db.scalars(select(VerificationResult).where(VerificationResult.run_id == run)))
    return results


def refresh_counters(db: Session, record: KycRequest) -> None:
    results = latest_results(db, record)
    record.checks_failed = sum(item.status == "FAILED" for item in results)
    record.checks_flagged = sum(item.status in ("MANUAL_REVIEW", "WARNING") for item in results)


def evaluate(db: Session, record: KycRequest) -> dict:
    settings = bank_settings.get_or_create(db, record.bank_id)
    documents = {item.category: item for item in db.scalars(select(Document).where(Document.request_id == record.id))}
    active = db.scalar(select(VerificationJob.id).where(VerificationJob.request_id == record.id, VerificationJob.status.in_(("QUEUED", "RUNNING"))).limit(1))
    unprocessed = [category for category, item in documents.items() if item.current_version_id and not db.scalar(
        select(VerificationJob.id).where(VerificationJob.version_id == item.current_version_id, VerificationJob.status.in_(("COMPLETED", "FAILED"))).limit(1))]
    not_accepted = [category for category in record.required_documents if category not in documents or documents[category].status != "ACCEPTED"]
    categories = {item.id: item.category for item in documents.values()}
    mandatory = [
        {"check_id": item.check_id, "check_name": item.check_name, "category": categories.get(item.document_id), "failure_reason": item.failure_reason}
        for item in latest_results(db, record) if item.status == "FAILED" and item.check_id in settings.mandatory_checks
    ]
    blockers = []
    if active or unprocessed:
        blockers.append("Automated verification has not finished for every document.")
    if not_accepted:
        blockers.append("Every required document must be accepted before approval.")
    return {
        "verification_complete": not (active or unprocessed),
        "documents_not_accepted": not_accepted,
        "mandatory_failures": mandatory,
        "blockers": blockers,
        "allow_override": settings.allow_override,
        "can_approve": not blockers and not mandatory,
        "can_approve_with_override": not blockers and bool(mandatory) and settings.allow_override,
    }


def _clean(value: str | None) -> str | None:
    return " ".join(value.split()) if value and value.strip() else None


def decide(db: Session, user: User, request_id: str, decision: str, version: int, reason: str | None = None,
           override_reason: str | None = None) -> KycRequest:
    record = get_request(db, user, request_id)
    check_version(record.version, version)
    if decision not in DECISIONS:
        raise HTTPException(status_code=422, detail="Unknown decision")
    if Role(user.role) != Role.BANK_REVIEWER or record.assigned_reviewer_id != user.id:
        raise HTTPException(status_code=403, detail="Only the assigned reviewer can record a review decision")
    reason, override_reason = _clean(reason), _clean(override_reason)
    workflow.ensure_transition(record.status, decision, workflow.Actor.REVIEWER, reason=reason,
                               has_reviewer=True, is_assigned_reviewer=True)
    if decision in ("REJECTED", "CORRECTION_REQUIRED") and len(reason or "") < MIN_REASON:
        raise HTTPException(status_code=422, detail=f"Explain the {'rejection' if decision == 'REJECTED' else 'required changes'} in at least {MIN_REASON} characters")
    overridden = None
    if decision == "APPROVED":
        policy = evaluate(db, record)
        if policy["blockers"]:
            raise HTTPException(status_code=409, detail=" ".join(policy["blockers"]))
        if policy["mandatory_failures"]:
            if not policy["allow_override"]:
                raise HTTPException(status_code=409, detail="Mandatory checks failed and this bank does not allow overrides")
            if len(override_reason or "") < MIN_OVERRIDE_REASON:
                raise HTTPException(status_code=409, detail=f"Mandatory checks failed. Approving requires a documented override of at least {MIN_OVERRIDE_REASON} characters")
            overridden = [item["check_id"] for item in policy["mandatory_failures"]]
        elif override_reason:
            raise HTTPException(status_code=422, detail="No override is needed for this decision")
    elif override_reason:
        raise HTTPException(status_code=422, detail="Overrides apply only to approvals")
    apply_transition(db, record, decision, actor=workflow.Actor.REVIEWER, user=user, reason=reason)
    if decision == "APPROVED":
        rekyc.record_approval(db, record)
    db.add(ReviewDecision(bank_id=record.bank_id, request_id=record.id, reviewer_id=user.id, decision=decision, reason=reason,
                          override=bool(overridden), override_reason=override_reason if overridden else None, overridden_checks=overridden))
    audit(db, user, "REVIEW_DECISION", "KYC_REQUEST", record.id,
          details={"decision": decision, "override": bool(overridden), "overridden_checks": overridden})
    commit(db)
    db.refresh(record)
    return record


def decisions(db: Session, user: User, request_id: str) -> list[dict]:
    record = get_request(db, user, request_id)
    names = dict(db.execute(select(User.id, User.username).where(User.bank_id == record.bank_id)).all())
    rows = db.scalars(select(ReviewDecision).where(ReviewDecision.request_id == record.id).order_by(ReviewDecision.created_at.desc())).all()
    return [{"id": row.id, "decision": row.decision, "reason": row.reason, "override": row.override, "override_reason": row.override_reason,
             "overridden_checks": row.overridden_checks or [], "reviewer_name": names.get(row.reviewer_id), "created_at": row.created_at} for row in rows]


def comments(db: Session, user: User, request_id: str) -> list[dict]:
    record = get_request(db, user, request_id)
    names = dict(db.execute(select(User.id, User.username).where(User.bank_id == record.bank_id)).all())
    rows = db.scalars(select(ReviewComment).where(ReviewComment.request_id == record.id).order_by(ReviewComment.created_at.desc())).all()
    return [{"id": row.id, "body": row.body, "author_name": names.get(row.author_id), "created_at": row.created_at} for row in rows]


def add_comment(db: Session, user: User, request_id: str, body: str) -> list[dict]:
    record = get_request(db, user, request_id)
    if Role(user.role) not in STAFF_ROLES and record.assigned_reviewer_id != user.id:
        raise HTTPException(status_code=403, detail="Forbidden")
    db.add(ReviewComment(bank_id=record.bank_id, request_id=record.id, author_id=user.id, body=body, created_at=utcnow()))
    audit(db, user, "REVIEW_COMMENT_ADDED", "KYC_REQUEST", record.id)
    commit(db)
    return comments(db, user, request_id)
