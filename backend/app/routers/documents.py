from fastapi import APIRouter, Depends, Query, Request
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.dependencies import bank_member, bank_staff, get_db, require_origin
from app.models import User
from app.schemas import DocumentCategory, DocumentCommentInput, DocumentDecisionInput, DocumentDetailOut, DocumentOut
from app.services import documents
from app.services.requests import get_request
from app.uploads import attachment_response, png_response, read_upload


router = APIRouter(tags=["documents"])


def _store(request: Request):
    return request.app.state.document_store


@router.get("/kyc-requests/{request_id}/documents", response_model=list[DocumentOut])
def list_documents(request_id: str, user: User = Depends(bank_member), db: Session = Depends(get_db)):
    return documents.list_documents(db, user, request_id)


@router.post("/kyc-requests/{request_id}/documents/{category}", response_model=DocumentOut, status_code=201,
             dependencies=[Depends(require_origin)])
async def upload(request_id: str, category: DocumentCategory, request: Request, user: User = Depends(bank_staff), db: Session = Depends(get_db)):
    """Staff upload on the customer's behalf. Body: the raw file; header X-File-Name (URL-encoded)."""
    data, filename, declared = await read_upload(request)

    def work():
        record = get_request(db, user, request_id)
        document = documents.store_upload(db, _store(request), record, category.value, data, filename, declared, user=user,
                                          tesseract_cmd=request.app.state.settings.tesseract_cmd)
        return documents.document_output(db, document, record, user, documents._names(db, record.bank_id))

    return await run_in_threadpool(work)


@router.post("/kyc-requests/{request_id}/documents/{category}/back", response_model=DocumentOut, status_code=201,
             dependencies=[Depends(require_origin)])
async def upload_back_side(request_id: str, category: DocumentCategory, request: Request, user: User = Depends(bank_staff),
                           db: Session = Depends(get_db)):
    """Staff add the back side (passport: last page) on the customer's behalf."""
    data, filename, declared = await read_upload(request)

    def work():
        record = get_request(db, user, request_id)
        document = documents.add_back_side(db, _store(request), record, category.value, data, filename, declared, user=user,
                                           tesseract_cmd=request.app.state.settings.tesseract_cmd)
        return documents.document_output(db, document, record, user, documents._names(db, record.bank_id))

    return await run_in_threadpool(work)


@router.get("/documents/{document_id}", response_model=DocumentDetailOut)
def document_detail(document_id: str, user: User = Depends(bank_member), db: Session = Depends(get_db)):
    return documents.document_detail(db, user, document_id)


@router.get("/documents/{document_id}/versions/{version_id}/preview")
def preview(document_id: str, version_id: str, request: Request, page: int = Query(default=1, ge=1, le=20),
            user: User = Depends(bank_member), db: Session = Depends(get_db)):
    return png_response(documents.preview(db, _store(request), user, document_id, version_id, page))


@router.get("/documents/{document_id}/versions/{version_id}/download")
def download(document_id: str, version_id: str, request: Request, user: User = Depends(bank_member), db: Session = Depends(get_db)):
    data, version, document = documents.download(db, _store(request), user, document_id, version_id)
    extension = {"application/pdf": "pdf", "image/jpeg": "jpg", "image/png": "png"}[version.content_type]
    return attachment_response(data, version.content_type, f"{document.category.lower()}-v{version.version_number}.{extension}")


@router.post("/documents/{document_id}/status", response_model=DocumentOut, dependencies=[Depends(require_origin)])
def decide(document_id: str, payload: DocumentDecisionInput, user: User = Depends(bank_member), db: Session = Depends(get_db)):
    document = documents.decide(db, user, document_id, payload.status, payload.comment, payload.version)
    record = get_request(db, user, document.request_id)
    return documents.document_output(db, document, record, user, documents._names(db, record.bank_id))


@router.post("/documents/{document_id}/comments", response_model=DocumentDetailOut, dependencies=[Depends(require_origin)])
def comment(document_id: str, payload: DocumentCommentInput, user: User = Depends(bank_member), db: Session = Depends(get_db)):
    return documents.add_comment(db, user, document_id, payload.body)


@router.delete("/documents/{document_id}/versions/{version_id}", status_code=204, dependencies=[Depends(require_origin)])
def delete_version(document_id: str, version_id: str, request: Request, user: User = Depends(bank_member), db: Session = Depends(get_db)):
    documents.delete_for_staff(db, _store(request), user, document_id, version_id)
