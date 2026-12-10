"""Customer onboarding links and the token-scoped customer portal.

Tokens are 256-bit random values from ``secrets``. Only their SHA-256 digest is
stored; the raw token is returned once to the bank user who issued it. A request
has at most one active link: issuing a new link revokes the previous one.
"""

import secrets
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ApplicantSubmission, Bank, Customer, Document, DocumentVersion, KycRequest, OnboardingToken, User
from app.models.kyc import utcnow
from app.security import token_digest
from app.services import documents as document_service
from app.services import assignment, workflow
from app.services.common import audit, check_version, commit
from app.services.requests import apply_transition, get_request, revoke_active_links
from app.storage import DocumentStore
from app.verification.checks import LABELS

CONSENT_VERSION = "kyc-consent-2026-11"


def issue_link(db: Session, user: User, request_id: str, version: int, lifetime_hours: int) -> tuple[str, OnboardingToken, KycRequest]:
    record = get_request(db, user, request_id)
    check_version(record.version, version)
    if record.status not in workflow.ONBOARDING_LINK_STATUSES:
        raise HTTPException(status_code=409, detail="An onboarding link cannot be issued in this status")
    customer_status = db.scalar(select(Customer.status).where(Customer.id == record.customer_id, Customer.bank_id == record.bank_id))
    if customer_status != "ACTIVE":
        raise HTTPException(status_code=409, detail="Cannot issue a link for an inactive customer")
    replaced = revoke_active_links(db, record)
    raw = secrets.token_urlsafe(32)
    token = OnboardingToken(
        token_hash=token_digest(raw), bank_id=record.bank_id, request_id=record.id, created_by=user.id,
        expires_at=utcnow() + timedelta(hours=lifetime_hours),
    )
    db.add(token)
    audit(db, user, "ONBOARDING_LINK_ISSUED", "ONBOARDING_LINK", record.id,
          details={"expires_at": token.expires_at.isoformat(timespec="seconds"), "replaced_previous": bool(replaced)})
    if record.status == "INITIATED":
        apply_transition(db, record, "AWAITING_DOCUMENTS", actor=workflow.Actor.STAFF, user=user)
    else:
        # Issuing a link changes the request even when the status does not, so bump its version.
        record.updated_at = utcnow()
    commit(db)
    db.refresh(record)
    return raw, token, record


def latest_link(db: Session, record: KycRequest) -> OnboardingToken | None:
    return db.scalar(select(OnboardingToken).where(OnboardingToken.request_id == record.id)
                     .order_by(OnboardingToken.created_at.desc(), OnboardingToken.id.desc()).limit(1))


def link_status(db: Session, user: User, request_id: str) -> dict:
    token = latest_link(db, get_request(db, user, request_id))
    if token is None:
        return {"state": "NONE"}
    state = "REVOKED" if token.revoked_at else "EXPIRED" if token.expires_at <= utcnow() else "ACTIVE"
    return {"state": state, "created_at": token.created_at, "expires_at": token.expires_at,
            "revoked_at": token.revoked_at, "last_used_at": token.last_used_at}


def applicant_details(db: Session, user: User, request_id: str) -> ApplicantSubmission | None:
    """Customer-declared details for bank users who can see the request (same scope rules)."""
    return db.get(ApplicantSubmission, get_request(db, user, request_id).id)


def revoke_link(db: Session, user: User, request_id: str) -> dict:
    record = get_request(db, user, request_id)
    if not revoke_active_links(db, record):
        raise HTTPException(status_code=409, detail="There is no active onboarding link to revoke")
    audit(db, user, "ONBOARDING_LINK_REVOKED", "ONBOARDING_LINK", record.id)
    commit(db)
    return link_status(db, user, request_id)


# --- portal ----------------------------------------------------------------------

def resolve_token(db: Session, raw: str | None) -> OnboardingToken | None:
    if not raw or len(raw) > 256:
        return None
    return db.scalar(select(OnboardingToken).where(
        OnboardingToken.token_hash == token_digest(raw),
        OnboardingToken.revoked_at.is_(None),
        OnboardingToken.expires_at > utcnow(),
    ))


def start_session(db: Session, raw: str) -> OnboardingToken:
    token = resolve_token(db, raw)
    if token is None:
        raise HTTPException(status_code=401, detail="This onboarding link is invalid or has expired")
    token.last_used_at = utcnow()
    audit(db, None, "PORTAL_ACCESSED", "ONBOARDING_LINK", token.request_id, actor_type="CUSTOMER", bank_id=token.bank_id)
    commit(db)
    return token


def _request_for(db: Session, token: OnboardingToken) -> KycRequest:
    record = db.scalar(select(KycRequest).where(KycRequest.id == token.request_id, KycRequest.bank_id == token.bank_id))
    if record is None:
        raise HTTPException(status_code=401, detail="This onboarding link is invalid or has expired")
    return record


def mask_mobile(mobile: str) -> str:
    return f"{mobile[:3]}******{mobile[-4:]}"


def application(db: Session, token: OnboardingToken, max_upload_mb: int = 10) -> dict:
    """Customer-facing view. Deliberately excludes staff names, remarks, IDs and rejection reasons."""
    record = _request_for(db, token)
    customer = db.scalar(select(Customer).where(Customer.id == record.customer_id, Customer.bank_id == record.bank_id))
    details = db.get(ApplicantSubmission, record.id)
    return {
        "reference": record.reference,
        "bank_name": db.scalar(select(Bank.name).where(Bank.id == record.bank_id)),
        "status": record.status,
        "required_documents": record.required_documents,
        "due_date": record.due_date,
        "masked_mobile": mask_mobile(customer.mobile),
        "greeting_name": customer.full_name.split(" ")[0],
        "correction_reason": record.status_reason if record.status == "CORRECTION_REQUIRED" else None,
        "can_edit": record.status in workflow.CUSTOMER_EDITABLE_STATUSES,
        "details": details,
        "link_expires_at": token.expires_at,
        "consent_version": CONSENT_VERSION,
        "documents": portal_documents(db, record),
        "max_upload_mb": max_upload_mb,
        "missing_documents": document_service.missing_for_submission(db, record),
        "quality_failed_documents": document_service.quality_failures(db, record),
    }


def portal_documents(db: Session, record: KycRequest) -> list[dict]:
    """Customer view of their documents: no reviewer identities, internal comments or hashes."""
    editable = record.status in workflow.CUSTOMER_EDITABLE_STATUSES
    items = []
    for document in db.scalars(select(Document).where(Document.request_id == record.id)):
        current = db.get(DocumentVersion, document.current_version_id) if document.current_version_id else None
        items.append({
            "id": document.id, "category": document.category, "status": document.status,
            "resubmission_note": document_service._latest_customer_note(db, document),
            "can_replace": editable and document.status != "ACCEPTED",
            "current_version": None if current is None else {
                "id": current.id, "original_filename": current.original_filename, "content_type": current.content_type,
                "size_bytes": current.size_bytes, "page_count": current.page_count, "created_at": current.created_at,
                "submitted": current.submitted_at is not None,
                "can_delete": editable and current.uploaded_by_type == "CUSTOMER" and document_service._can_delete(record, current, document),
                "quality": document_service.quality_output(current),
            },
        })
    return items


def portal_request(db: Session, token: OnboardingToken) -> KycRequest:
    return _request_for(db, token)


def save_details(db: Session, token: OnboardingToken, payload) -> dict:
    record = _request_for(db, token)
    if record.status not in workflow.CUSTOMER_EDITABLE_STATUSES:
        raise HTTPException(status_code=409, detail="Details can no longer be changed for this application")
    details = db.get(ApplicantSubmission, record.id)
    values = payload.model_dump(exclude={"version"})
    if details is None:
        details = ApplicantSubmission(request_id=record.id, bank_id=record.bank_id, **values)
        db.add(details)
    else:
        if payload.version is None:
            raise HTTPException(status_code=409, detail="This application changed; reload and try again")
        check_version(details.version, payload.version)
        for key, value in values.items():
            setattr(details, key, value)
        # Changing details after consent requires consenting again at submission.
        details.consented_at = None
        details.consent_version = None
    audit(db, None, "APPLICANT_DETAILS_SAVED", "KYC_REQUEST", record.id, actor_type="CUSTOMER", bank_id=record.bank_id)
    commit(db)
    return application(db, token)


def submit(db: Session, token: OnboardingToken, payload, *, store: DocumentStore | None = None, tesseract_cmd: str | None = None) -> dict:
    record = _request_for(db, token)
    details = db.get(ApplicantSubmission, record.id)
    if details is None:
        raise HTTPException(status_code=409, detail="Enter your details before submitting")
    check_version(details.version, payload.version)
    # Quality gate: current uploads made before the gate existed are checked now; the result is kept.
    if store is not None and record.status in workflow.CUSTOMER_EDITABLE_STATUSES:
        document_service.assess_unchecked(db, store, record, tesseract_cmd)
        commit(db)
    failed = document_service.quality_failures(db, record)
    if failed and record.status in workflow.CUSTOMER_EDITABLE_STATUSES:
        names = ", ".join(LABELS.get(category, category) for category in failed)
        audit(db, None, "SUBMISSION_BLOCKED", "KYC_REQUEST", record.id, actor_type="CUSTOMER", bank_id=record.bank_id,
              details={"reason": "quality_check_failed", "documents": failed})
        commit(db)
        raise HTTPException(status_code=409, detail=f"Replace the documents that failed the document type or quality check before "
                                                    f"submitting: {names}. The reason is shown under each document.")
    missing = document_service.missing_for_submission(db, record)
    if missing:
        raise HTTPException(status_code=409, detail="Upload every requested document before submitting")
    apply_transition(db, record, "DOCUMENTS_SUBMITTED", actor=workflow.Actor.CUSTOMER, user=None)
    document_service.mark_submitted(db, record)
    assignment.auto_assign(db, record)
    # Automated checks run in the background; the customer gets an immediate response.
    # Every submission re-checks all documents: corrected details change the matching results.
    from app.verification.jobs import enqueue_for_request
    enqueue_for_request(db, record, triggered_by_type="CUSTOMER", force=True)
    now = utcnow()
    details.consent_version = CONSENT_VERSION
    details.consented_at = now
    details.submitted_at = now
    audit(db, None, "CONSENT_RECORDED", "KYC_REQUEST", record.id, actor_type="CUSTOMER", bank_id=record.bank_id,
          details={"consent_version": CONSENT_VERSION})
    commit(db)
    return application(db, token)


def token_seconds_remaining(token: OnboardingToken) -> int:
    return max(int((token.expires_at - utcnow()).total_seconds()), 0)
