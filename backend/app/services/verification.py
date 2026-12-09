"""Read models for verification results, field comparison and extracted text."""

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ApplicantSubmission, Customer, Document, DocumentExtraction, DocumentVersion, User, VerificationJob, VerificationResult
from app.security import Permission, ROLE_PERMISSIONS, Role
from app.services.common import audit, commit
from app.services.documents import get_document
from app.services.requests import get_request
from app.storage import StorageError

GROUP_ORDER = ("QUALITY", "EXTRACTION", "VALIDATION", "MATCHING", "DUPLICATES", "INTEGRITY", "BIOMETRIC", "SYSTEM")
COMPARED_FIELDS = (("name", "Name"), ("date_of_birth", "Date of birth"), ("id_number", "ID number"),
                   ("expiry_date", "Expiry date"), ("address", "Address"), ("father_name", "Father / relation name"),
                   ("mother_name", "Mother's name"), ("spouse_name", "Spouse's name"), ("gender", "Gender"), ("vid", "VID"),
                   ("place_of_birth", "Place of birth"), ("place_of_issue", "Place of issue"), ("issue_date", "Issue date"),
                   ("transport_validity", "Transport validity"), ("vehicle_classes", "Vehicle classes"), ("file_number", "File number"),
                   ("date_of_incorporation", "Date of incorporation"))


def _can_view_values(user: User, record) -> bool:
    allowed = Permission.DOCUMENT_VIEW in ROLE_PERMISSIONS[Role(user.role)]
    return allowed and (user.role != Role.BANK_REVIEWER or record.assigned_reviewer_id == user.id)


def _result_output(item: VerificationResult, values: bool) -> dict:
    return {
        "id": item.id, "check_id": item.check_id, "check_name": item.check_name, "group": item.group, "status": item.status,
        "confidence": item.confidence, "mismatch": item.mismatch, "failure_reason": item.failure_reason,
        "extracted_value": item.extracted_value if values else None, "expected_value": item.expected_value if values else None,
        "document_id": item.document_id, "processed_at": item.processed_at,
        "details": item.details if values else None,
    }


def _sorted(results):
    return sorted(results, key=lambda item: (GROUP_ORDER.index(item.group) if item.group in GROUP_ORDER else 99, item.check_id))


def _job_output(job: VerificationJob | None) -> dict | None:
    if job is None:
        return None
    return {"id": job.id, "status": job.status, "attempts": job.attempts, "error": "Processing error; see server logs" if job.error else None,
            "triggered_by_type": job.triggered_by_type, "created_at": job.created_at, "started_at": job.started_at, "finished_at": job.finished_at}


def _comparison(extraction: DocumentExtraction | None, results: list[VerificationResult], declared, bank) -> list[dict]:
    fields = extraction.fields if extraction else {}
    by_check = {item.check_id: item for item in results}
    rows = []
    for key, label in COMPARED_FIELDS:
        document_value = fields.get(key, {}).get("value") or (fields.get("year_of_birth", {}).get("value") if key == "date_of_birth" else None)
        if key == "name":
            checks_used = ("matching.name_declared", "matching.name_bank")
        elif key == "date_of_birth":
            checks_used = ("matching.dob_declared", "matching.dob_bank")
        elif key == "id_number":
            checks_used = ("validation.id_format",)
        elif key == "expiry_date":
            checks_used = ("validation.expiry",)
        elif key == "address":
            checks_used = ("matching.address_declared", "matching.address_bank")
        else:
            checks_used = ()
        statuses = [by_check[check].status for check in checks_used if check in by_check]
        status = next((value for value in ("FAILED", "MANUAL_REVIEW", "WARNING", "PASSED") if value in statuses), None)
        if document_value is None and key not in ("name", "date_of_birth"):
            continue
        rows.append({
            "field": key, "label": label, "document_value": document_value,
            "document_confidence": fields.get(key, {}).get("confidence"), "method": fields.get(key, {}).get("method"),
            "declared_value": declared.get(key), "bank_value": bank.get(key), "status": status,
            "mismatch": any(by_check[check].mismatch for check in checks_used if check in by_check),
        })
    return rows


def request_verification(db: Session, user: User, request_id: str) -> dict:
    record = get_request(db, user, request_id)
    values = _can_view_values(user, record)
    applicant = db.get(ApplicantSubmission, record.id)
    customer = db.scalar(select(Customer).where(Customer.id == record.customer_id, Customer.bank_id == record.bank_id))
    declared = {"name": applicant.full_name, "date_of_birth": applicant.date_of_birth.isoformat(), "address": applicant.address} if applicant else {}
    bank = {"name": customer.full_name, "date_of_birth": customer.date_of_birth.isoformat() if customer.date_of_birth else None, "address": customer.address}
    jobs = db.scalars(select(VerificationJob).where(VerificationJob.request_id == record.id).order_by(VerificationJob.created_at.desc())).all()

    documents = []
    for document in db.scalars(select(Document).where(Document.request_id == record.id)):
        if document.category not in record.required_documents:
            continue
        version = db.get(DocumentVersion, document.current_version_id) if document.current_version_id else None
        job = next((item for item in jobs if version and item.version_id == version.id), None)
        finished = next((item for item in jobs if version and item.version_id == version.id and item.status in ("COMPLETED", "FAILED")), None)
        results = _sorted(db.scalars(select(VerificationResult).where(VerificationResult.run_id == finished.id)).all()) if finished else []
        extraction = db.get(DocumentExtraction, version.id) if version else None
        documents.append({
            "document_id": document.id, "category": document.category, "document_status": document.status,
            "version_id": version.id if version else None, "version_number": version.version_number if version else None,
            "job": _job_output(job),
            "extraction": None if extraction is None else {
                "engine": extraction.engine, "mean_confidence": extraction.mean_confidence, "word_count": extraction.word_count,
                "has_text": extraction.text_ciphertext is not None,
                "fields": extraction.fields if values else {key: {"value": None, "confidence": item.get("confidence"), "method": item.get("method")}
                                                            for key, item in extraction.fields.items()},
            },
            "results": [_result_output(item, values) for item in results],
            "comparison": _comparison(extraction, results, declared, bank) if values else [],
        })
    documents.sort(key=lambda item: record.required_documents.index(item["category"]))

    latest_request_run = db.scalar(select(VerificationResult.run_id).where(
        VerificationResult.request_id == record.id, VerificationResult.document_id.is_(None)).order_by(VerificationResult.processed_at.desc()).limit(1))
    request_checks = _sorted(db.scalars(select(VerificationResult).where(VerificationResult.run_id == latest_request_run)).all()) if latest_request_run else []

    active = [job for job in jobs if job.status in ("QUEUED", "RUNNING")]
    state = "NOT_STARTED" if not jobs else "RUNNING" if any(job.status == "RUNNING" for job in active) else "QUEUED" if active else "COMPLETED"
    counts = {}
    for item in [result for document in documents for result in document["results"]] + [_result_output(item, values) for item in request_checks]:
        counts[item["status"]] = counts.get(item["status"], 0) + 1
    return {
        "request_id": record.id, "state": state, "counts": counts, "values_visible": values,
        "can_rerun": record.status in {"DOCUMENTS_SUBMITTED", "VERIFICATION_IN_PROGRESS", "PENDING_REVIEW"}
        and (Role(user.role) in {Role.BANK_ADMIN, Role.KYC_EXECUTIVE} or record.assigned_reviewer_id == user.id),
        "documents": documents,
        "request_checks": [_result_output(item, values) for item in request_checks],
        "history": [{**_job_output(job), "document_id": job.document_id} for job in jobs[:50]],
        "face_verification": {"enabled": False, "reason": "Disabled until explicit consent, security controls and legal requirements are in place."},
    }


def extracted_text(db: Session, store, user: User, document_id: str) -> dict:
    document, record = get_document(db, user, document_id)
    if not _can_view_values(user, record):
        raise HTTPException(status_code=403, detail="Forbidden")
    extraction = db.get(DocumentExtraction, document.current_version_id) if document.current_version_id else None
    if extraction is None or extraction.text_ciphertext is None:
        raise HTTPException(status_code=404, detail="No extracted text is available")
    try:
        text = store.unseal(extraction.text_ciphertext, f"{extraction.version_id}:text").decode()
    except StorageError as exc:
        raise HTTPException(status_code=503, detail="Extracted text is unavailable") from exc
    audit(db, user, "DOCUMENT_TEXT_VIEWED", "DOCUMENT", document.id, details={"request_id": record.id})
    commit(db)
    return {"text": text, "engine": extraction.engine, "mean_confidence": extraction.mean_confidence}
