"""Retention and customer erasure.

Customer erasure (e.g. a data principal's request under the DPDP Act) is recorded by
staff and approved by a bank administrator who did not record it. It cannot proceed
while the customer has open KYC requests, and it waits until the bank's configured
KYC record retention period has passed for decided requests. Erasure removes
personal data and document files but keeps pseudonymous references and the audit
trail (which contains no personal data by design).

The retention run (preview or execute) applies the bank's settings:
* document files of closed requests older than ``document_retention_days`` are erased;
* applications idle in a customer-waiting status beyond ``incomplete_request_expiry_days`` are cancelled;
* audit events older than ``audit_retention_days`` are purged;
* approved erasures that have become eligible are completed.

These are configurable controls. Retention periods must come from the bank's approved
legal and regulatory schedule; nothing here certifies compliance.
"""

from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.models import (
    ApplicantSubmission, AuditEvent, Customer, DeletionRequest, Document, DocumentComment, DocumentExtraction, DocumentVersion,
    KycRequest, OnboardingToken, ReviewComment, ReviewDecision, SystemMarker, User, VerificationResult,
)
from app.models.kyc import utcnow
from app.security import Role
from app.services import settings as bank_settings
from app.services import workflow
from app.services.common import audit, check_version, commit
from app.services.customers import find_customer
from app.services.requests import apply_transition, revoke_active_links

TERMINAL = ("APPROVED", "REJECTED", "CANCELLED")
DECIDED = ("APPROVED", "REJECTED")
IDLE_STATUSES = ("DRAFT", "INITIATED", "AWAITING_DOCUMENTS", "CORRECTION_REQUIRED")
ERASED = "[erased]"


# --- deletion requests ------------------------------------------------------------------

def deletion_output(db: Session, item: DeletionRequest) -> dict:
    names = dict(db.execute(select(User.id, User.username).where(User.bank_id == item.bank_id)).all())
    customer = db.get(Customer, item.customer_id)
    return {"id": item.id, "customer_id": item.customer_id, "customer_reference": customer.reference, "status": item.status,
            "reason": item.reason, "requested_by": names.get(item.requested_by), "decided_by": names.get(item.decided_by),
            "decision_note": item.decision_note, "eligible_after": item.eligible_after, "outcome": item.outcome,
            "created_at": item.created_at, "decided_at": item.decided_at, "completed_at": item.completed_at, "version": item.version}


def list_deletions(db: Session, user: User) -> list[dict]:
    rows = db.scalars(select(DeletionRequest).where(DeletionRequest.bank_id == user.bank_id).order_by(DeletionRequest.created_at.desc())).all()
    return [deletion_output(db, row) for row in rows]


def request_deletion(db: Session, user: User, customer_id: str, reason: str) -> dict:
    customer = find_customer(db, user, customer_id)
    if db.scalar(select(DeletionRequest.id).where(DeletionRequest.customer_id == customer.id, DeletionRequest.status.in_(("PENDING", "APPROVED")))):
        raise HTTPException(status_code=409, detail="An erasure request for this customer is already in progress")
    item = DeletionRequest(bank_id=user.bank_id, customer_id=customer.id, reason=reason, requested_by=user.id)
    db.add(item)
    db.flush()
    audit(db, user, "ERASURE_REQUESTED", "CUSTOMER", customer.id, details={"deletion_request_id": item.id})
    commit(db)
    return deletion_output(db, item)


def _eligible_after(db: Session, customer: Customer, retention_days: int):
    if db.scalar(select(KycRequest.id).where(KycRequest.customer_id == customer.id, KycRequest.bank_id == customer.bank_id,
                                             KycRequest.status.not_in(TERMINAL)).limit(1)):
        raise HTTPException(status_code=409, detail="Close or cancel the customer's open KYC requests before approving erasure")
    last_decision = db.scalar(select(KycRequest.status_changed_at).where(
        KycRequest.customer_id == customer.id, KycRequest.bank_id == customer.bank_id, KycRequest.status.in_(DECIDED),
    ).order_by(KycRequest.status_changed_at.desc()).limit(1))
    return last_decision + timedelta(days=retention_days) if last_decision else None


def decide_deletion(db: Session, store, user: User, deletion_id: str, approve: bool, note: str | None, version: int) -> dict:
    if user.role != Role.BANK_ADMIN:
        raise HTTPException(status_code=403, detail="Only bank administrators can decide erasure requests")
    item = db.scalar(select(DeletionRequest).where(DeletionRequest.id == deletion_id, DeletionRequest.bank_id == user.bank_id))
    if item is None:
        raise HTTPException(status_code=404, detail="Erasure request not found")
    check_version(item.version, version)
    if item.status != "PENDING":
        raise HTTPException(status_code=409, detail="This erasure request has already been decided")
    if item.requested_by == user.id:
        raise HTTPException(status_code=409, detail="A different administrator must approve or reject this request")
    customer = db.get(Customer, item.customer_id)
    if approve:
        settings = bank_settings.get_or_create(db, user.bank_id)
        item.eligible_after = _eligible_after(db, customer, settings.kyc_data_retention_days)
    item.status = "APPROVED" if approve else "REJECTED"
    item.decided_by, item.decided_at, item.decision_note = user.id, utcnow(), note
    audit(db, user, "ERASURE_APPROVED" if approve else "ERASURE_REJECTED", "CUSTOMER", customer.id,
          details={"deletion_request_id": item.id, "eligible_after": item.eligible_after.isoformat() if item.eligible_after else None})
    if approve and (item.eligible_after is None or item.eligible_after <= utcnow()):
        erase_customer(db, store, item, actor=user)
    commit(db)
    return deletion_output(db, item)


def _erase_versions(db: Session, store, versions) -> int:
    erased = 0
    for version in versions:
        if version.storage_key:
            store.delete(version.bank_id, version.storage_key)
            erased += 1
        version.storage_key = None
        version.deleted_at = version.deleted_at or utcnow()
        version.original_filename = ERASED
        db.execute(delete(DocumentExtraction).where(DocumentExtraction.version_id == version.id))
    return erased


def erase_customer(db: Session, store, item: DeletionRequest, *, actor: User | None) -> None:
    customer = db.get(Customer, item.customer_id)
    request_ids = list(db.scalars(select(KycRequest.id).where(KycRequest.customer_id == customer.id, KycRequest.bank_id == customer.bank_id)))
    document_ids = list(db.scalars(select(Document.id).where(Document.request_id.in_(request_ids))))
    files = _erase_versions(db, store, db.scalars(select(DocumentVersion).where(DocumentVersion.document_id.in_(document_ids))).all())
    submissions = db.execute(delete(ApplicantSubmission).where(ApplicantSubmission.request_id.in_(request_ids))).rowcount
    db.execute(delete(OnboardingToken).where(OnboardingToken.request_id.in_(request_ids)))
    db.execute(update(VerificationResult).where(VerificationResult.request_id.in_(request_ids))
               .values(extracted_value=None, expected_value=None, details=None))
    # Free-text notes may contain personal data; keep that a note existed, remove its text.
    db.execute(update(DocumentComment).where(DocumentComment.document_id.in_(document_ids)).values(body=ERASED))
    db.execute(update(ReviewComment).where(ReviewComment.request_id.in_(request_ids)).values(body=ERASED))
    db.execute(update(ReviewDecision).where(ReviewDecision.request_id.in_(request_ids)).values(reason=None, override_reason=ERASED)
               .where(ReviewDecision.override.is_(True)))
    db.execute(update(ReviewDecision).where(ReviewDecision.request_id.in_(request_ids), ReviewDecision.override.is_(False)).values(reason=None))
    db.execute(update(KycRequest).where(KycRequest.id.in_(request_ids)).values(remarks=None, status_reason=None))
    customer.full_name, customer.normalized_name = "Erased customer", "erased customer"
    customer.email = customer.date_of_birth = customer.address = None
    customer.mobile = f"X{customer.id.replace('-', '')[:12]}"  # unique placeholder; not a phone number
    customer.status = "INACTIVE"
    item.status, item.completed_at = "COMPLETED", utcnow()
    item.outcome = {"requests": len(request_ids), "document_files_erased": files, "submissions_deleted": submissions}
    audit(db, actor, "CUSTOMER_ERASED", "CUSTOMER", customer.id, actor_type="USER" if actor else "SYSTEM", bank_id=customer.bank_id,
          details={"deletion_request_id": item.id, **item.outcome})


# --- retention run ---------------------------------------------------------------------

def retention_run(db: Session, store, bank_id: str, *, execute: bool, actor: User | None) -> dict:
    settings = bank_settings.get_or_create(db, bank_id)
    now = utcnow()
    document_cutoff = now - timedelta(days=settings.document_retention_days)
    expiry_cutoff = now - timedelta(days=settings.incomplete_request_expiry_days)
    audit_cutoff = now - timedelta(days=settings.audit_retention_days)

    closed_ids = select(KycRequest.id).where(KycRequest.bank_id == bank_id, KycRequest.status.in_(TERMINAL), KycRequest.status_changed_at < document_cutoff)
    versions = db.scalars(select(DocumentVersion).join(Document, Document.id == DocumentVersion.document_id)
                          .where(Document.request_id.in_(closed_ids), DocumentVersion.storage_key.is_not(None))).all()
    idle = db.scalars(select(KycRequest).where(KycRequest.bank_id == bank_id, KycRequest.status.in_(IDLE_STATUSES),
                                               KycRequest.status_changed_at < expiry_cutoff)).all()
    old_events = db.scalar(select(AuditEvent.id).where(AuditEvent.bank_id == bank_id, AuditEvent.created_at < audit_cutoff).limit(1))
    audit_count = len(db.scalars(select(AuditEvent.id).where(AuditEvent.bank_id == bank_id, AuditEvent.created_at < audit_cutoff)).all()) if old_events else 0
    erasures = db.scalars(select(DeletionRequest).where(DeletionRequest.bank_id == bank_id, DeletionRequest.status == "APPROVED",
                                                        DeletionRequest.eligible_after <= now)).all()
    report = {"execute": execute, "document_files": len(versions), "requests_expired": len(idle),
              "audit_events_purged": audit_count, "erasures_completed": len(erasures),
              "cutoffs": {"documents_closed_before": document_cutoff, "idle_since_before": expiry_cutoff, "audit_before": audit_cutoff}}
    if not execute:
        return report

    _erase_versions(db, store, versions)
    for record in idle:
        apply_transition(db, record, "CANCELLED", actor=workflow.Actor.SYSTEM, user=None,
                         reason=f"Expired: no customer activity within {settings.incomplete_request_expiry_days} days")
        revoke_active_links(db, record)
    for item in erasures:
        erase_customer(db, store, item, actor=None)
    if audit_count:
        # The database trigger only permits deleting events older than this marker.
        key = f"audit_purge_before:{bank_id}"
        marker = db.get(SystemMarker, key) or SystemMarker(key=key, value="")
        marker.value = audit_cutoff.isoformat(sep=" ", timespec="microseconds")
        db.add(marker)
        db.flush()
        db.execute(delete(AuditEvent).where(AuditEvent.bank_id == bank_id, AuditEvent.created_at < audit_cutoff))
    audit(db, actor, "RETENTION_RUN", "BANK", bank_id, actor_type="USER" if actor else "SYSTEM", bank_id=bank_id,
          details={key: value for key, value in report.items() if key != "cutoffs"})
    commit(db)
    return report
