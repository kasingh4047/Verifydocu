from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.dependencies import bank_member, get_db, require_origin
from app.models import User
from app.services import verification
from app.verification import jobs


router = APIRouter(tags=["verification"])


@router.get("/kyc-requests/{request_id}/verification")
def request_verification(request_id: str, user: User = Depends(bank_member), db: Session = Depends(get_db)):
    """Automated check results. They inform a reviewer; they never decide the request."""
    return verification.request_verification(db, user, request_id)


@router.post("/kyc-requests/{request_id}/verification/rerun", dependencies=[Depends(require_origin)])
def rerun(request_id: str, user: User = Depends(bank_member), db: Session = Depends(get_db)):
    jobs.rerun(db, user, request_id)
    return verification.request_verification(db, user, request_id)


@router.get("/documents/{document_id}/text")
def document_text(document_id: str, request: Request, user: User = Depends(bank_member), db: Session = Depends(get_db)):
    """Extracted text of the current version, with Aadhaar numbers masked. Audited."""
    return verification.extracted_text(db, request.app.state.document_store, user, document_id)
