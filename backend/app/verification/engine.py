"""Runs the document checks for one job and persists extraction and results.

All database lookups are scoped to the job's bank. Results never change the KYC
request's decision: the engine only sets processing statuses and routes requests
to review (see jobs.py).
"""

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models import (
    ApplicantSubmission, Customer, Document, DocumentExtraction, DocumentVersion, KycRequest, VerificationJob, VerificationResult,
)
from app.services.common import audit
from app.storage import DocumentStore
from app.verification import checks
from app.verification.fields import extract, redact_text
from app.verification.ocr import OcrUnavailable, extract_text, page_images
from app.services.settings import rules_for

# Reviewer decisions are never overwritten by automated processing.
DECIDED = frozenset({"ACCEPTED", "REJECTED", "RESUBMISSION_REQUIRED"})


def _file_matches(db: Session, version: DocumentVersion, record: KycRequest) -> list[dict]:
    rows = db.execute(
        select(KycRequest.reference, KycRequest.customer_id)
        .join(Document, Document.request_id == KycRequest.id)
        .join(DocumentVersion, DocumentVersion.document_id == Document.id)
        .where(DocumentVersion.bank_id == record.bank_id, KycRequest.bank_id == record.bank_id,
               DocumentVersion.sha256 == version.sha256, KycRequest.id != record.id, DocumentVersion.deleted_at.is_(None))
    ).all()
    return [{"request_reference": reference, "same_customer": customer_id == record.customer_id} for reference, customer_id in rows]


def _identity_matches(db: Session, fingerprint: str | None, version: DocumentVersion, record: KycRequest) -> list[dict]:
    if not fingerprint:
        return []
    rows = db.execute(
        select(Customer.reference, Customer.id)
        .join(KycRequest, (KycRequest.customer_id == Customer.id) & (KycRequest.bank_id == Customer.bank_id))
        .join(Document, Document.request_id == KycRequest.id)
        .join(DocumentExtraction, DocumentExtraction.document_id == Document.id)
        .where(DocumentExtraction.bank_id == record.bank_id, Customer.bank_id == record.bank_id,
               DocumentExtraction.id_fingerprint == fingerprint, DocumentExtraction.version_id != version.id)
    ).all()
    return [{"customer_reference": reference, "same_customer": customer_id == record.customer_id} for reference, customer_id in rows]


def run_job(db: Session, store: DocumentStore, job: VerificationJob, tesseract_cmd: str | None) -> list[checks.CheckResult]:
    version = db.get(DocumentVersion, job.version_id)
    document = db.get(Document, job.document_id)
    record = db.get(KycRequest, job.request_id)
    if version is None or version.deleted_at or not version.storage_key:
        raise RuntimeError("The document version is no longer available")
    data = store.read(version.bank_id, version.storage_key, version.id)

    text, ocr_error = None, None
    try:
        text = extract_text(data, version.content_type, tesseract_cmd)
    except OcrUnavailable as exc:
        ocr_error = str(exc)
    try:
        pages = text.pages if text and text.pages else page_images(data, version.content_type, dpi=150)
    except Exception:  # noqa: BLE001 - quality checks report that rendering failed
        pages = []
    extraction = extract(document.category, text.field_text, text.mean_confidence, alternative_text=text.text) if text else None
    fingerprint = (store.fingerprint(record.bank_id, f"{document.category}:{extraction.id_number_raw}")
                   if extraction and extraction.id_number_raw else None)

    customer = db.scalar(select(Customer).where(Customer.id == record.customer_id, Customer.bank_id == record.bank_id))
    applicant = db.get(ApplicantSubmission, record.id)
    context = checks.DocumentContext(
        category=document.category, content_type=version.content_type, data=data, width=version.width, height=version.height,
        pages=pages, text=text, ocr_error=ocr_error, extraction=extraction, rules=rules_for(db, record.bank_id),
        declared={"full_name": applicant.full_name, "date_of_birth": applicant.date_of_birth.isoformat(), "address": applicant.address}
        if applicant else {},
        bank_record={"full_name": customer.full_name, "date_of_birth": customer.date_of_birth.isoformat() if customer.date_of_birth else None,
                     "address": customer.address},
        file_matches=_file_matches(db, version, record),
        identity_matches=_identity_matches(db, fingerprint, version, record),
    )
    results = checks.run_checks(checks.DOCUMENT_CHECKS, context)

    db.execute(delete(DocumentExtraction).where(DocumentExtraction.version_id == version.id))
    db.add(DocumentExtraction(
        version_id=version.id, bank_id=record.bank_id, document_id=document.id, job_id=job.id,
        engine=text.engine if text else "unavailable", mean_confidence=text.mean_confidence if text else None,
        word_count=text.word_count if text else 0,
        # Aadhaar numbers are masked before the text is encrypted and stored.
        text_ciphertext=store.seal(redact_text(text.text).encode(), f"{version.id}:text") if text else None,
        fields=extraction.public_fields() if extraction else {}, id_fingerprint=fingerprint,
    ))
    save_results(db, results, run_id=job.id, record=record, document=document, version=version)
    if document.status not in DECIDED and document.current_version_id == version.id:
        document.status = checks.document_status(results)
    counts = {}
    for item in results:
        counts[item.status] = counts.get(item.status, 0) + 1
    audit(db, None, "VERIFICATION_COMPLETED", "DOCUMENT", document.id, actor_type="SYSTEM", bank_id=record.bank_id,
          details={"request_id": record.id, "version": version.version_number, "results": counts})
    return results


def save_results(db: Session, results, *, run_id: str, record: KycRequest, document=None, version=None) -> None:
    for item in results:
        db.add(VerificationResult(
            run_id=run_id, bank_id=record.bank_id, request_id=record.id,
            document_id=document.id if document else None, version_id=version.id if version else None,
            check_id=item.check_id, check_name=item.name, group=item.group, status=item.status,
            confidence=item.confidence, extracted_value=(item.extracted_value or None) and str(item.extracted_value)[:300],
            expected_value=(item.expected_value or None) and str(item.expected_value)[:300], mismatch=item.mismatch,
            failure_reason=item.failure_reason and item.failure_reason[:500], details=item.details,
        ))


def request_context(db: Session, record: KycRequest) -> checks.RequestContext:
    customer = db.scalar(select(Customer).where(Customer.id == record.customer_id, Customer.bank_id == record.bank_id))
    applicant = db.get(ApplicantSubmission, record.id)
    birth_dates = {value for value in (customer.date_of_birth, applicant.date_of_birth if applicant else None) if value}
    similar = []
    if birth_dates:
        similar = db.execute(select(Customer.reference).where(
            Customer.bank_id == record.bank_id, Customer.id != customer.id,
            Customer.normalized_name == customer.normalized_name, Customer.date_of_birth.in_(birth_dates),
        )).all()
    open_requests = db.execute(select(KycRequest.reference).where(
        KycRequest.bank_id == record.bank_id, KycRequest.customer_id == record.customer_id, KycRequest.id != record.id,
        KycRequest.status.not_in(("APPROVED", "REJECTED", "CANCELLED")),
    )).all()
    return checks.RequestContext(customer.reference, [{"reference": row[0]} for row in similar], [{"reference": row[0]} for row in open_requests])
