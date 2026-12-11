"""Periodic re-KYC (bank staff only): the due list, customer risk level and starting a new request."""

from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.dependencies import bank_staff, get_db, require_origin
from app.models import User
from app.schemas import CustomerOut, RekycPage, RequestOut, RiskInput, RiskLevel
from app.services import rekyc, requests

router = APIRouter(tags=["re-KYC"])


@router.get("/re-kyc", response_model=RekycPage)
def list_due(
    view: Literal["all", "overdue", "due_soon", "in_progress"] = "all",
    search: str = Query(default="", max_length=150),
    risk_level: RiskLevel | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=50),
    user: User = Depends(bank_staff),
    db: Session = Depends(get_db),
):
    return rekyc.list_due(db, user, view, search.strip(), risk_level, page, page_size)


@router.put("/customers/{customer_id}/risk", response_model=CustomerOut, dependencies=[Depends(require_origin)])
def set_risk(customer_id: str, payload: RiskInput, user: User = Depends(bank_staff), db: Session = Depends(get_db)):
    return rekyc.set_risk(db, user, customer_id, payload.risk_level, payload.version)


@router.post("/customers/{customer_id}/re-kyc", response_model=RequestOut, status_code=201, dependencies=[Depends(require_origin)])
def start(customer_id: str, user: User = Depends(bank_staff), db: Session = Depends(get_db)):
    return requests.request_output(db, rekyc.start(db, user, customer_id), user)
