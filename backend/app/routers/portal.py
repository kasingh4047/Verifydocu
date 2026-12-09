"""Customer onboarding portal API.

Authenticated only by an onboarding-link cookie, which is scoped to one KYC request.
Exposes none of the bank administration APIs.
"""

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.dependencies import get_db, portal_cookie_name, portal_token, rate_limit, require_origin
from app.file_inspection import InvalidFile, render_preview
from app.models import Document, DocumentVersion, OnboardingToken
from app.schemas import ApplicantDetailsInput, DocumentCategory, PortalApplicationOut, PortalSessionInput, PortalSubmitInput
from app.services import documents, onboarding
from app.services.common import audit, commit
from app.uploads import png_response, read_upload


router = APIRouter(prefix="/portal", tags=["customer portal"])


def _secure(request: Request) -> bool:
    return request.app.state.settings.environment == "production"


@router.post("/session", status_code=204, dependencies=[Depends(require_origin), Depends(rate_limit("portal_session"))])
def start_session(payload: PortalSessionInput, request: Request, response: Response, db: Session = Depends(get_db)):
    token = onboarding.start_session(db, payload.token)
    response.set_cookie(
        key=portal_cookie_name(request), value=payload.token, max_age=onboarding.token_seconds_remaining(token),
        httponly=True, secure=_secure(request), samesite="strict", path="/",
    )


@router.post("/session/end", status_code=204, dependencies=[Depends(require_origin)])
def end_session(request: Request, response: Response):
    response.delete_cookie(key=portal_cookie_name(request), path="/", secure=_secure(request), httponly=True, samesite="strict")


@router.get("/application", response_model=PortalApplicationOut)
def get_application(request: Request, token: OnboardingToken = Depends(portal_token), db: Session = Depends(get_db)):
    return onboarding.application(db, token, request.app.state.settings.max_upload_mb)


@router.put("/application/details", response_model=PortalApplicationOut, dependencies=[Depends(require_origin)])
def save_details(payload: ApplicantDetailsInput, token: OnboardingToken = Depends(portal_token), db: Session = Depends(get_db)):
    return onboarding.save_details(db, token, payload)


@router.post("/application/submit", response_model=PortalApplicationOut, dependencies=[Depends(require_origin)])
def submit(payload: PortalSubmitInput, request: Request, token: OnboardingToken = Depends(portal_token), db: Session = Depends(get_db)):
    return onboarding.submit(db, token, payload, store=request.app.state.document_store,
                             tesseract_cmd=request.app.state.settings.tesseract_cmd)


def _own_document(db: Session, token: OnboardingToken, document_id: str) -> Document:
    document = db.scalar(select(Document).where(Document.id == document_id, Document.request_id == token.request_id,
                                                Document.bank_id == token.bank_id))
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found")
    return document


@router.post("/documents/{category}", response_model=PortalApplicationOut, status_code=201, dependencies=[Depends(require_origin)])
async def upload_document(category: DocumentCategory, request: Request, token: OnboardingToken = Depends(portal_token),
                          db: Session = Depends(get_db)):
    data, filename, declared = await read_upload(request)

    def work():
        record = onboarding.portal_request(db, token)
        documents.store_upload(db, request.app.state.document_store, record, category.value, data, filename, declared, user=None,
                               tesseract_cmd=request.app.state.settings.tesseract_cmd)
        return onboarding.application(db, token)

    return await run_in_threadpool(work)


@router.post("/documents/{category}/back", response_model=PortalApplicationOut, status_code=201, dependencies=[Depends(require_origin)])
async def upload_back_side(category: DocumentCategory, request: Request, token: OnboardingToken = Depends(portal_token),
                           db: Session = Depends(get_db)):
    """Add the back side (passport: last page) to the customer's one-sided upload."""
    data, filename, declared = await read_upload(request)

    def work():
        record = onboarding.portal_request(db, token)
        documents.add_back_side(db, request.app.state.document_store, record, category.value, data, filename, declared, user=None,
                                tesseract_cmd=request.app.state.settings.tesseract_cmd)
        return onboarding.application(db, token)

    return await run_in_threadpool(work)


@router.get("/documents/{document_id}/preview")
def preview_document(document_id: str, request: Request, token: OnboardingToken = Depends(portal_token), db: Session = Depends(get_db)):
    """First page of the customer's own current upload, re-rendered as PNG."""
    document = _own_document(db, token, document_id)
    if not document.current_version_id:
        raise HTTPException(status_code=404, detail="Document not found")
    version = db.get(DocumentVersion, document.current_version_id)
    try:
        image = render_preview(documents._content(request.app.state.document_store, version), version.content_type, 1)
    except InvalidFile as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    audit(db, None, "DOCUMENT_VIEWED", "DOCUMENT", document.id, details={"request_id": document.request_id, "version": version.version_number},
          actor_type="CUSTOMER", bank_id=document.bank_id)
    commit(db)
    return png_response(image)


@router.delete("/documents/{document_id}/versions/{version_id}", response_model=PortalApplicationOut, dependencies=[Depends(require_origin)])
def delete_document_version(document_id: str, version_id: str, request: Request, token: OnboardingToken = Depends(portal_token),
                            db: Session = Depends(get_db)):
    document = _own_document(db, token, document_id)
    documents.delete_version(db, request.app.state.document_store, onboarding.portal_request(db, token), document, version_id, user=None)
    return onboarding.application(db, token)
