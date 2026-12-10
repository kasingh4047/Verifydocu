from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.dependencies import bank_member, bank_staff, get_db, require_origin
from app.models import User
from app.schemas import (
    ApplicantDetailsOut, AssignmentInput, AuditOut, CancelInput, ExecutiveAssignmentInput, OnboardingLinkIssued, OnboardingLinkStatus,
    MemberOut, PriorityInput, RequestInput, RequestOut, RequestPage, RequestPriority, RequestStatus, RequestUpdate, ReviewerOut,
    SortOrder, TransitionInput, VersionInput,
)
from app.security import Role
from app.services import onboarding, requests


router = APIRouter(prefix="/kyc-requests", tags=["KYC requests"])


def _members(db: Session, user: User, role: Role):
    return db.scalars(select(User).where(
        User.bank_id == user.bank_id, User.role == role, User.is_active.is_(True),
    ).order_by(User.username)).all()


@router.get("", response_model=RequestPage)
def list_requests(
    search: str = Query(default="", max_length=150),
    status: RequestStatus | None = None,
    priority: RequestPriority | None = None,
    customer_id: str | None = Query(default=None, max_length=36),
    reviewer: str | None = Query(default=None, max_length=36, description="User ID, 'me' or 'unassigned'"),
    executive: str | None = Query(default=None, max_length=36, description="User ID, 'me' or 'unassigned'"),
    date_from: date | None = None,
    date_to: date | None = None,
    sort: Literal["created_at", "priority", "status", "due_date", "reference"] = "created_at",
    order: SortOrder = SortOrder.DESC,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=10, ge=1, le=50),
    user: User = Depends(bank_member),
    db: Session = Depends(get_db),
):
    return requests.list_requests(
        db, user, search.strip(), status, date_from, date_to, page, page_size, priority=priority,
        customer_id=customer_id, reviewer=reviewer, executive=executive, sort=sort, order=order,
    )


@router.get("/reviewers", response_model=list[ReviewerOut])
def reviewers(user: User = Depends(bank_staff), db: Session = Depends(get_db)):
    return _members(db, user, Role.BANK_REVIEWER)


@router.get("/executives", response_model=list[MemberOut])
def executives(user: User = Depends(bank_staff), db: Session = Depends(get_db)):
    return _members(db, user, Role.KYC_EXECUTIVE)


@router.post("", response_model=RequestOut, status_code=201, dependencies=[Depends(require_origin)])
def create_request(payload: RequestInput, user: User = Depends(bank_staff), db: Session = Depends(get_db)):
    return requests.request_output(db, requests.create_request(db, user, payload), user)


@router.get("/{request_id}", response_model=RequestOut)
def get_request(request_id: str, user: User = Depends(bank_member), db: Session = Depends(get_db)):
    return requests.request_output(db, requests.get_request(db, user, request_id), user)


@router.get("/{request_id}/history", response_model=list[AuditOut])
def get_history(request_id: str, user: User = Depends(bank_member), db: Session = Depends(get_db)):
    return requests.history(db, user, request_id)


@router.get("/{request_id}/applicant", response_model=ApplicantDetailsOut | None)
def get_applicant(request_id: str, user: User = Depends(bank_member), db: Session = Depends(get_db)):
    return onboarding.applicant_details(db, user, request_id)


@router.put("/{request_id}", response_model=RequestOut, dependencies=[Depends(require_origin)])
def update_request(request_id: str, payload: RequestUpdate, user: User = Depends(bank_staff), db: Session = Depends(get_db)):
    return requests.request_output(db, requests.update_request(db, user, request_id, payload), user)


@router.post("/{request_id}/assign", response_model=RequestOut, dependencies=[Depends(require_origin)])
def assign(request_id: str, payload: AssignmentInput, user: User = Depends(bank_staff), db: Session = Depends(get_db)):
    return requests.request_output(db, requests.assign_reviewer(db, user, request_id, payload.reviewer_id, payload.version), user)


@router.post("/{request_id}/assign-executive", response_model=RequestOut, dependencies=[Depends(require_origin)])
def assign_executive(request_id: str, payload: ExecutiveAssignmentInput, user: User = Depends(bank_staff), db: Session = Depends(get_db)):
    return requests.request_output(db, requests.assign_executive(db, user, request_id, payload.executive_id, payload.version), user)


@router.post("/{request_id}/priority", response_model=RequestOut, dependencies=[Depends(require_origin)])
def set_priority(request_id: str, payload: PriorityInput, user: User = Depends(bank_staff), db: Session = Depends(get_db)):
    return requests.request_output(db, requests.change_priority(db, user, request_id, payload.priority, payload.version), user)


@router.post("/{request_id}/status", response_model=RequestOut, dependencies=[Depends(require_origin)])
def transition(request_id: str, payload: TransitionInput, user: User = Depends(bank_member), db: Session = Depends(get_db)):
    # Role and assignment rules are enforced by the workflow engine; auditors have no transitions.
    return requests.request_output(db, requests.change_status(db, user, request_id, payload.version, payload.status, payload.reason), user)


@router.post("/{request_id}/cancel", response_model=RequestOut, dependencies=[Depends(require_origin)])
def cancel(request_id: str, payload: CancelInput, user: User = Depends(bank_staff), db: Session = Depends(get_db)):
    return requests.request_output(db, requests.change_status(db, user, request_id, payload.version, "CANCELLED", payload.reason), user)


@router.get("/{request_id}/onboarding-link", response_model=OnboardingLinkStatus)
def onboarding_link_status(request_id: str, user: User = Depends(bank_staff), db: Session = Depends(get_db)):
    return onboarding.link_status(db, user, request_id)


@router.post("/{request_id}/onboarding-link", response_model=OnboardingLinkIssued, status_code=201, dependencies=[Depends(require_origin)])
def issue_onboarding_link(request_id: str, payload: VersionInput, request: Request, user: User = Depends(bank_staff), db: Session = Depends(get_db)):
    raw, token, record = onboarding.issue_link(db, user, request_id, payload.version, request.app.state.settings.onboarding_token_hours)
    return {"token": raw, "expires_at": token.expires_at, "request": requests.request_output(db, record, user)}


@router.post("/{request_id}/onboarding-link/revoke", response_model=OnboardingLinkStatus, dependencies=[Depends(require_origin)])
def revoke_onboarding_link(request_id: str, user: User = Depends(bank_staff), db: Session = Depends(get_db)):
    return onboarding.revoke_link(db, user, request_id)
