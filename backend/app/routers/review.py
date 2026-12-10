from typing import Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.dependencies import bank_member, get_db, require_origin
from app.models import User
from app.schemas import RequestOut, RequestPriority
from app.services import queue, requests, review


router = APIRouter(tags=["review"])


class DecisionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["APPROVED", "REJECTED", "CORRECTION_REQUIRED"]
    reason: str | None = Field(default=None, max_length=1000)
    override_reason: str | None = Field(default=None, max_length=1000)
    version: int = Field(ge=1)


class CommentInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    body: str = Field(min_length=1, max_length=1000, pattern=r"\S")


@router.get("/review-queue")
def review_queue(
    view: Literal["pending_review", "overdue", "due_soon", "failed_checks", "flagged", "correction", "high_priority", "unassigned", "mine", "all"] = "pending_review",
    search: str = Query(default="", max_length=150),
    priority: RequestPriority | None = None,
    reviewer: str | None = Query(default=None, max_length=36),
    sort: Literal["priority", "deadline", "waiting", "due_date", "checks"] = "priority",
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    user: User = Depends(bank_member),
    db: Session = Depends(get_db),
):
    return queue.review_queue(db, user, view, search.strip(), priority, reviewer, sort, page, page_size)


@router.get("/kyc-requests/{request_id}/review")
def review_state(request_id: str, user: User = Depends(bank_member), db: Session = Depends(get_db)):
    """Approval readiness, previous decisions and internal comments."""
    record = requests.get_request(db, user, request_id)
    return {"policy": review.evaluate(db, record), "decisions": review.decisions(db, user, request_id),
            "comments": review.comments(db, user, request_id)}


@router.post("/kyc-requests/{request_id}/decision", response_model=RequestOut, dependencies=[Depends(require_origin)])
def decide(request_id: str, payload: DecisionInput, user: User = Depends(bank_member), db: Session = Depends(get_db)):
    record = review.decide(db, user, request_id, payload.decision, payload.version, payload.reason, payload.override_reason)
    return requests.request_output(db, record, user)


@router.post("/kyc-requests/{request_id}/comments", dependencies=[Depends(require_origin)])
def comment(request_id: str, payload: CommentInput, user: User = Depends(bank_member), db: Session = Depends(get_db)):
    return review.add_comment(db, user, request_id, payload.body.strip())
