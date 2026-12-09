"""Document management business rules.

Access rules
* Upload: the customer (portal) or staff, only while the request is waiting for documents.
* Preview: staff and the assigned reviewer (DOCUMENT_VIEW). Auditors see metadata only.
* Download of the original file: bank admins and the assigned reviewer (DOCUMENT_DOWNLOAD).
* Decisions (accept / reject / request resubmission): the assigned reviewer, after submission.
* Deletion: only versions never submitted, while uploads are open. Submitted versions are
  evidence and are retained; purging them is a retention-policy operation (Milestone 5).
Every upload, view, download, decision and deletion is audited.
"""

import hashlib

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.file_inspection import InvalidFile, combine_pages, inspect, render_preview, safe_filename
from app.models import Document, DocumentComment, DocumentVersion, KycRequest, User
from app.models.kyc import utcnow
from app.models.security import new_id
from app.security import Permission, ROLE_PERMISSIONS, Role
from app.services.common import audit, check_version, commit
from app.services.requests import get_request
from app.storage import DocumentStore, StorageError
from app.verification import quality as quality_gate

UPLOAD_STATUSES = frozenset({"INITIATED", "AWAITING_DOCUMENTS", "CORRECTION_REQUIRED"})
# Real cards that carry details on a second side: Aadhaar and Voter ID (address on the back),
# driving licence smart cards (address, vehicle classes), passport (last page: address, parents).
BACK_SIDE_CATEGORIES = frozenset({"AADHAAR_CARD", "VOTER_ID", "DRIVING_LICENCE", "PASSPORT"})
ADDRESS_ON_BACK = {
    "AADHAAR_CARD": "Your address is printed on the back of your Aadhaar card. Choose \u201cAdd back side\u201d so your bank can read it.",
    "VOTER_ID": "Your address is printed on the back of your Voter ID card. Choose \u201cAdd back side\u201d so your bank can read it.",
    "PASSPORT": "Your address is on the last page of your passport. Choose \u201cAdd last page\u201d so your bank can read it.",
}
CUSTOMER_UPLOAD_STATUSES = frozenset({"AWAITING_DOCUMENTS", "CORRECTION_REQUIRED"})
DECISION_REQUEST_STATUSES = frozenset({"DOCUMENTS_SUBMITTED", "VERIFICATION_IN_PROGRESS", "PENDING_REVIEW"})
REVIEWER_DECISIONS = frozenset({"ACCEPTED", "REJECTED", "RESUBMISSION_REQUIRED"})
COMMENT_REQUIRED = frozenset({"REJECTED", "RESUBMISSION_REQUIRED"})
# The current version must be replaced before the customer can submit again.
NEEDS_REPLACEMENT = frozenset({"REJECTED", "RESUBMISSION_REQUIRED"})


def _can(user: User, permission: Permission) -> bool:
    return permission in ROLE_PERMISSIONS[Role(user.role)]


def _require(user: User, permission: Permission) -> None:
    if not _can(user, permission):
        raise HTTPException(status_code=403, detail="Forbidden")


# --- queries and output --------------------------------------------------------

def get_document(db: Session, user: User, document_id: str) -> tuple[Document, KycRequest]:
    document = db.scalar(select(Document).where(Document.id == document_id, Document.bank_id == user.bank_id))
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found")
    try:
        record = get_request(db, user, document.request_id)  # applies reviewer-assignment scope
    except HTTPException as exc:
        raise HTTPException(status_code=404, detail="Document not found") from exc
    return document, record


def _version(db: Session, document: Document, version_id: str) -> DocumentVersion:
    version = db.scalar(select(DocumentVersion).where(DocumentVersion.id == version_id, DocumentVersion.document_id == document.id))
    if version is None:
        raise HTTPException(status_code=404, detail="Version not found")
    return version


def version_output(version: DocumentVersion, names: dict | None = None) -> dict:
    return {
        "id": version.id, "version_number": version.version_number, "original_filename": version.original_filename,
        "content_type": version.content_type, "size_bytes": version.size_bytes, "page_count": version.page_count,
        "width": version.width, "height": version.height, "uploaded_by_type": version.uploaded_by_type,
        "uploaded_by_name": (names or {}).get(version.uploaded_by) if version.uploaded_by else "Customer",
        "created_at": version.created_at, "submitted_at": version.submitted_at, "deleted": version.deleted_at is not None,
        "quality": quality_output(version),
    }


def quality_output(version: DocumentVersion) -> dict:
    return {"status": version.quality_status, "issues": version.quality_issues or [], "checked_at": version.quality_checked_at}


def _assess(db: Session, record: KycRequest, data: bytes, content_type: str, width: int | None, height: int | None,
            tesseract_cmd: str | None, category: str) -> quality_gate.QualityReport:
    from app.services.settings import rules_for
    return quality_gate.assess(data, content_type, width, height, rules_for(db, record.bank_id), tesseract_cmd, expected_category=category)


def _record_quality(version: DocumentVersion, report: quality_gate.QualityReport) -> None:
    version.quality_status = report.status
    version.quality_issues = report.stored_issues()
    version.quality_checked_at = utcnow()


def _names(db: Session, bank_id: str) -> dict:
    return dict(db.execute(select(User.id, User.username).where(User.bank_id == bank_id)).all())


def _latest_customer_note(db: Session, document: Document) -> str | None:
    if document.status != "RESUBMISSION_REQUIRED":
        return None
    return db.scalar(select(DocumentComment.body).where(
        DocumentComment.document_id == document.id, DocumentComment.kind == "DECISION", DocumentComment.status == "RESUBMISSION_REQUIRED",
    ).order_by(DocumentComment.created_at.desc()).limit(1))


def document_output(db: Session, document: Document, record: KycRequest, user: User | None = None, names: dict | None = None) -> dict:
    current = db.get(DocumentVersion, document.current_version_id) if document.current_version_id else None
    count = db.scalar(select(func.count()).where(DocumentVersion.document_id == document.id, DocumentVersion.deleted_at.is_(None)))
    output = {
        "id": document.id, "request_id": document.request_id, "category": document.category, "status": document.status,
        "current_version": version_output(current, names) if current else None, "version_count": count,
        "resubmission_note": _latest_customer_note(db, document), "updated_at": document.updated_at, "version": document.version,
        "can_view": False, "can_download": False, "allowed_decisions": [], "can_delete_current": False,
    }
    if user is not None:
        assigned = record.assigned_reviewer_id == user.id
        output["can_view"] = _can(user, Permission.DOCUMENT_VIEW) and (user.role != Role.BANK_REVIEWER or assigned)
        output["can_download"] = _may_download(db, user) and (user.role != Role.BANK_REVIEWER or assigned)
        if _can(user, Permission.DOCUMENT_DECIDE) and assigned and record.status in DECISION_REQUEST_STATUSES and current:
            output["allowed_decisions"] = sorted(REVIEWER_DECISIONS - {document.status})
        output["can_delete_current"] = bool(current and _can_delete(record, current, document) and _is_staff(user))
    return output


def _is_staff(user: User) -> bool:
    return Role(user.role) in {Role.BANK_ADMIN, Role.KYC_EXECUTIVE}


def list_documents(db: Session, user: User, request_id: str) -> list[dict]:
    record = get_request(db, user, request_id)
    names = _names(db, record.bank_id)
    documents = {item.category: item for item in db.scalars(select(Document).where(Document.request_id == record.id))}
    return [document_output(db, documents[category], record, user, names) for category in record.required_documents if category in documents]


def document_detail(db: Session, user: User, document_id: str) -> dict:
    document, record = get_document(db, user, document_id)
    names = _names(db, record.bank_id)
    versions = db.scalars(select(DocumentVersion).where(DocumentVersion.document_id == document.id).order_by(DocumentVersion.version_number.desc())).all()
    comments = db.scalars(select(DocumentComment).where(DocumentComment.document_id == document.id).order_by(DocumentComment.created_at.desc())).all()
    return {
        **document_output(db, document, record, user, names),
        "request_reference": record.reference,
        "versions": [version_output(version, names) for version in versions],
        "comments": [{"id": comment.id, "kind": comment.kind, "status": comment.status, "body": comment.body,
                      "version_number": comment.version_number, "author_name": names.get(comment.author_id),
                      "created_at": comment.created_at} for comment in comments],
    }


# --- upload ----------------------------------------------------------------------

def store_upload(db: Session, store: DocumentStore, record: KycRequest, category: str, data: bytes, filename: str | None,
                 declared_type: str | None, *, user: User | None, tesseract_cmd: str | None = None) -> Document:
    """Validate, quality-check and store one upload.

    The quality gate runs here, before the request can be submitted: a document that is
    blurry, blank, too small or unreadable is stored with ``quality_status = FAILED`` and
    the reasons, shown to the uploader, and blocks submission until it is replaced.
    """
    if category not in record.required_documents:
        raise HTTPException(status_code=422, detail="This document type was not requested")
    allowed = UPLOAD_STATUSES if user else CUSTOMER_UPLOAD_STATUSES
    if record.status not in allowed:
        raise HTTPException(status_code=409, detail="Documents cannot be uploaded at this stage")
    try:
        details = inspect(data, filename, declared_type)
    except InvalidFile as exc:
        raise HTTPException(status_code=415 if "Unsupported" in str(exc) else 422, detail=str(exc)) from exc
    digest = hashlib.sha256(data).hexdigest()
    duplicate = db.scalar(
        select(Document.category).join(DocumentVersion, DocumentVersion.document_id == Document.id)
        .where(Document.request_id == record.id, DocumentVersion.sha256 == digest, DocumentVersion.deleted_at.is_(None),
               # A failed, never-submitted upload may be retried with the same file (e.g. after the checks improve).
               ~((DocumentVersion.quality_status == quality_gate.FAILED) & DocumentVersion.submitted_at.is_(None))).limit(1)
    )
    if duplicate:
        raise HTTPException(status_code=409, detail="This exact file has already been uploaded for this application")

    document = db.scalar(select(Document).where(Document.request_id == record.id, Document.category == category))
    if document is None:
        document = Document(id=new_id(), bank_id=record.bank_id, request_id=record.id, category=category, status="UPLOADED")
        db.add(document)
        db.flush()
    elif document.status == "ACCEPTED":
        raise HTTPException(status_code=409, detail="This document has been accepted and cannot be replaced")
    number = (db.scalar(select(func.max(DocumentVersion.version_number)).where(DocumentVersion.document_id == document.id)) or 0) + 1
    report = _assess(db, record, data, details.content_type, details.width, details.height, tesseract_cmd, category)
    _address_hint(record, category, details.page_count, report)
    version_id = new_id()
    try:
        storage_key = store.save(record.bank_id, version_id, data)
    except StorageError as exc:
        db.rollback()
        raise HTTPException(status_code=503, detail="The document could not be stored. Please try again.") from exc
    version = DocumentVersion(
        id=version_id, document_id=document.id, bank_id=record.bank_id, version_number=number, storage_key=storage_key,
        original_filename=safe_filename(filename), content_type=details.content_type, size_bytes=len(data), sha256=digest,
        page_count=details.page_count, width=details.width, height=details.height,
        uploaded_by_type="USER" if user else "CUSTOMER", uploaded_by=user.id if user else None,
    )
    _record_quality(version, report)
    db.add(version)
    # A replaced upload that failed the quality gate and was never submitted is of no use to
    # anyone: delete it rather than keep an unusable copy of personal data.
    superseded_key = None
    previous = db.get(DocumentVersion, document.current_version_id) if document.current_version_id else None
    if previous and previous.quality_status == quality_gate.FAILED and previous.submitted_at is None and previous.deleted_at is None:
        superseded_key, previous.storage_key, previous.deleted_at = previous.storage_key, None, utcnow()
        audit(db, user, "DOCUMENT_DELETED", "DOCUMENT", document.id,
              details={"request_id": record.id, "version": previous.version_number, "reason": "replaced_after_quality_failure"},
              actor_type="USER" if user else "CUSTOMER", bank_id=record.bank_id)
    previous_status = document.status
    document.current_version_id = version_id
    document.status = "UPLOADED"
    document.updated_at = utcnow()
    audit(db, user, "DOCUMENT_UPLOADED", "DOCUMENT", document.id, from_status=previous_status if number > 1 else None, to_status="UPLOADED",
          details={"request_id": record.id, "category": category, "version": number, "content_type": details.content_type, "size_bytes": len(data),
                   "quality": report.status, "quality_issues": [item["code"] for item in report.issues]},
          actor_type="USER" if user else "CUSTOMER", bank_id=record.bank_id)
    try:
        commit(db)
    except Exception:
        store.delete(record.bank_id, storage_key)  # never leave an orphaned file
        raise
    if superseded_key:
        store.delete(record.bank_id, superseded_key)  # after commit, so a failed commit never loses the file
    db.refresh(document)
    return document


# --- access ----------------------------------------------------------------------

def _content(store: DocumentStore, version: DocumentVersion) -> bytes:
    if version.deleted_at or not version.storage_key:
        raise HTTPException(status_code=410, detail="This document version has been deleted")
    try:
        return store.read(version.bank_id, version.storage_key, version.id)
    except StorageError as exc:
        raise HTTPException(status_code=503, detail="The document is temporarily unavailable") from exc


def preview(db: Session, store: DocumentStore, user: User, document_id: str, version_id: str, page: int) -> bytes:
    _require(user, Permission.DOCUMENT_VIEW)
    document, record = get_document(db, user, document_id)
    version = _version(db, document, version_id)
    try:
        image = render_preview(_content(store, version), version.content_type, page)
    except InvalidFile as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if page == 1:  # one view event per opened version, not per page turn
        audit(db, user, "DOCUMENT_VIEWED", "DOCUMENT", document.id, details={"request_id": record.id, "version": version.version_number})
        commit(db)
    return image


def _may_download(db: Session, user: User) -> bool:
    from app.services.settings import download_roles
    return user.role in download_roles(db, user.bank_id)


def download(db: Session, store: DocumentStore, user: User, document_id: str, version_id: str) -> tuple[bytes, DocumentVersion, Document]:
    if not _may_download(db, user):
        raise HTTPException(status_code=403, detail="Your role is not permitted to download documents")
    document, record = get_document(db, user, document_id)
    version = _version(db, document, version_id)
    data = _content(store, version)
    audit(db, user, "DOCUMENT_DOWNLOADED", "DOCUMENT", document.id, details={"request_id": record.id, "version": version.version_number})
    commit(db)
    return data, version, document


# --- review ------------------------------------------------------------------------

def decide(db: Session, user: User, document_id: str, status: str, comment: str | None, version: int) -> Document:
    _require(user, Permission.DOCUMENT_DECIDE)
    document, record = get_document(db, user, document_id)
    check_version(document.version, version)
    if record.assigned_reviewer_id != user.id:
        raise HTTPException(status_code=403, detail="Only the assigned reviewer can decide on documents")
    if record.status not in DECISION_REQUEST_STATUSES or not document.current_version_id:
        raise HTTPException(status_code=409, detail="Documents cannot be reviewed at this stage")
    if status not in REVIEWER_DECISIONS or status == document.status:
        raise HTTPException(status_code=409, detail="This document status change is not permitted")
    if status in COMMENT_REQUIRED and not comment:
        raise HTTPException(status_code=422, detail="A comment is required for this decision")
    current = db.get(DocumentVersion, document.current_version_id)
    previous = document.status
    document.status = status
    if comment:
        db.add(DocumentComment(document_id=document.id, bank_id=document.bank_id, version_number=current.version_number,
                               author_id=user.id, kind="DECISION", status=status, body=comment))
    audit(db, user, "DOCUMENT_STATUS_CHANGED", "DOCUMENT", document.id, from_status=previous, to_status=status,
          details={"request_id": record.id, "version": current.version_number})
    commit(db)
    db.refresh(document)
    return document


def add_comment(db: Session, user: User, document_id: str, body: str) -> dict:
    document, record = get_document(db, user, document_id)
    if not (_is_staff(user) or record.assigned_reviewer_id == user.id):
        raise HTTPException(status_code=403, detail="Forbidden")
    current = db.get(DocumentVersion, document.current_version_id) if document.current_version_id else None
    db.add(DocumentComment(document_id=document.id, bank_id=document.bank_id, version_number=current.version_number if current else None,
                           author_id=user.id, kind="COMMENT", body=body))
    audit(db, user, "DOCUMENT_COMMENTED", "DOCUMENT", document.id, details={"request_id": record.id})
    commit(db)
    return document_detail(db, user, document_id)


# --- deletion ------------------------------------------------------------------------

def _can_delete(record: KycRequest, version: DocumentVersion, document: Document) -> bool:
    return (record.status in UPLOAD_STATUSES and version.submitted_at is None and version.deleted_at is None
            and document.status != "ACCEPTED")


def delete_version(db: Session, store: DocumentStore, record: KycRequest, document: Document, version_id: str, *, user: User | None) -> None:
    version = _version(db, document, version_id)
    if not _can_delete(record, version, document) or (user is None and version.uploaded_by_type != "CUSTOMER"):
        raise HTTPException(status_code=409, detail="This document can no longer be deleted")
    storage_key = version.storage_key
    version.deleted_at = utcnow()
    version.storage_key = None
    if document.current_version_id == version.id:
        previous = db.scalar(select(DocumentVersion).where(
            DocumentVersion.document_id == document.id, DocumentVersion.deleted_at.is_(None), DocumentVersion.id != version.id,
        ).order_by(DocumentVersion.version_number.desc()).limit(1))
        document.current_version_id = previous.id if previous else None
    document.updated_at = utcnow()
    audit(db, user, "DOCUMENT_DELETED", "DOCUMENT", document.id, details={"request_id": record.id, "version": version.version_number},
          actor_type="USER" if user else "CUSTOMER", bank_id=record.bank_id)
    commit(db)
    store.delete(record.bank_id, storage_key)  # after commit, so a failed commit never loses the file


def delete_for_staff(db: Session, store: DocumentStore, user: User, document_id: str, version_id: str) -> None:
    if not _is_staff(user):
        raise HTTPException(status_code=403, detail="Forbidden")
    document, record = get_document(db, user, document_id)
    delete_version(db, store, record, document, version_id, user=user)


# --- submission gate (used by the portal) ---------------------------------------------

def _current_versions(db: Session, record: KycRequest) -> dict:
    documents = db.scalars(select(Document).where(Document.request_id == record.id)).all()
    return {item.category: (item, db.get(DocumentVersion, item.current_version_id) if item.current_version_id else None) for item in documents}


def quality_failures(db: Session, record: KycRequest) -> list[str]:
    """Requested documents whose current upload failed the quality gate."""
    current = _current_versions(db, record)
    return [category for category in record.required_documents
            if category in current and current[category][1] is not None and current[category][1].quality_status == quality_gate.FAILED]


def _address_hint(record: KycRequest, category: str, page_count: int, report) -> None:
    """Advice (never blocking) when a one-sided card was uploaded and no address could be read:
    on these documents the address is on the back or last page."""
    if category not in ADDRESS_ON_BACK or page_count != 1 or report.failed or not report.field_text:
        return
    if category == "PASSPORT" and "ADDRESS_PROOF" in record.required_documents:
        return  # a separate address proof was requested; the passport is only proof of identity here
    from app.verification.fields import extract
    if "address" in extract(category, report.field_text, 1.0).fields:
        return
    report.issues.append({"code": "ADDRESS_ON_BACK", "severity": quality_gate.WARNING, "message": ADDRESS_ON_BACK[category]})
    if report.status == quality_gate.PASSED:
        report.status = quality_gate.WARNING


def add_back_side(db: Session, store: DocumentStore, record: KycRequest, category: str, data: bytes, filename: str | None,
                  declared_type: str | None, *, user: User | None, tesseract_cmd: str | None = None) -> Document:
    """Add the back (or a passport's last page) to a one-sided upload.

    The back is quality-checked on its own (a blurry back is refused with the reason), then
    front and back are stored together as one new two-page version, which goes through the
    usual upload checks (type, readability) so details from both sides are read together.
    """
    if category not in BACK_SIDE_CATEGORIES:
        raise HTTPException(status_code=422, detail="This document has no back side to add")
    allowed = UPLOAD_STATUSES if user else CUSTOMER_UPLOAD_STATUSES
    if record.status not in allowed:
        raise HTTPException(status_code=409, detail="Documents cannot be uploaded at this stage")
    document = db.scalar(select(Document).where(Document.request_id == record.id, Document.category == category))
    current = db.get(DocumentVersion, document.current_version_id) if document and document.current_version_id else None
    if current is None or not current.storage_key:
        raise HTTPException(status_code=409, detail="Upload the front of the document first")
    if current.page_count != 1:
        raise HTTPException(status_code=409, detail="This upload already has more than one page")
    try:
        back = inspect(data, filename, declared_type)
    except InvalidFile as exc:
        raise HTTPException(status_code=415 if "Unsupported" in str(exc) else 422, detail=str(exc)) from exc
    if back.page_count != 1:
        raise HTTPException(status_code=422, detail="Upload the back side as one image or a one-page PDF")
    back_report = _assess(db, record, data, back.content_type, back.width, back.height, tesseract_cmd, None)
    if back_report.failed:
        problem = next(item for item in back_report.issues if item["severity"] == quality_gate.FAILED)
        raise HTTPException(status_code=422, detail=f"Back side: {problem['message']}")
    combined = combine_pages([(_content(store, current), current.content_type), (data, back.content_type)])
    stem = current.original_filename.rsplit(".", 1)[0][:80]
    side = "last page" if category == "PASSPORT" else "back"
    return store_upload(db, store, record, category, combined, f"{stem} (front and {side}).pdf", "application/pdf",
                        user=user, tesseract_cmd=tesseract_cmd)


def missing_for_submission(db: Session, record: KycRequest) -> list[str]:
    """Requested documents not ready for submission: absent, rejected by the reviewer, or failed the quality gate."""
    current = _current_versions(db, record)
    return [category for category in record.required_documents
            if category not in current or current[category][1] is None or current[category][0].status in NEEDS_REPLACEMENT
            or current[category][1].quality_status == quality_gate.FAILED]


def assess_unchecked(db: Session, store: DocumentStore, record: KycRequest, tesseract_cmd: str | None) -> None:
    """Run the quality gate on current uploads that predate it (quality_status NULL). Caller commits."""
    for category, (document, version) in _current_versions(db, record).items():
        if category not in record.required_documents or version is None or version.quality_status or not version.storage_key:
            continue
        if document.status == "ACCEPTED":
            continue  # a reviewer has already accepted it; never second-guess a human decision
        report = _assess(db, record, _content(store, version), version.content_type, version.width, version.height, tesseract_cmd,
                         category)
        _record_quality(version, report)
        audit(db, None, "DOCUMENT_QUALITY_ASSESSED", "DOCUMENT", document.id, actor_type="SYSTEM", bank_id=record.bank_id,
              details={"request_id": record.id, "version": version.version_number, "quality": report.status,
                       "quality_issues": [item["code"] for item in report.issues]})


def mark_submitted(db: Session, record: KycRequest) -> None:
    now = utcnow()
    for document in db.scalars(select(Document).where(Document.request_id == record.id)):
        if document.current_version_id:
            version = db.get(DocumentVersion, document.current_version_id)
            if version.submitted_at is None:
                version.submitted_at = now
