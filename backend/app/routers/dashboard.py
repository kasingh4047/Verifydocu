from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.dependencies import bank_member, get_db
from app.models import User
from app.schemas import PerformanceOut, RequestPage, RequestStatus, TrendOut
from app.services import analytics, requests
from app.services.analytics import TrendPeriod


router = APIRouter(prefix="/dashboard", tags=["dashboard"])
bank_user = bank_member


@router.get("/summary")
def summary(user: User = Depends(bank_user), db: Session = Depends(get_db)):
    return requests.summary(db, user)


@router.get("/recent-requests", response_model=RequestPage)
def recent_requests(
    search: str = Query(default="", max_length=150),
    status: RequestStatus | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=10, ge=1, le=50),
    user: User = Depends(bank_user),
    db: Session = Depends(get_db),
):
    return requests.list_requests(db, user, search.strip(), status, date_from, date_to, page, page_size)


@router.get("/trends", response_model=TrendOut)
def trends(
    period: TrendPeriod = TrendPeriod.DAILY,
    user: User = Depends(bank_user),
    db: Session = Depends(get_db),
):
    return analytics.trends(db, user, period)


@router.get("/performance", response_model=PerformanceOut)
def performance(user: User = Depends(bank_user), db: Session = Depends(get_db)):
    return analytics.performance(db, user)


@router.get("/check-failures")
def check_failures(user: User = Depends(bank_user), db: Session = Depends(get_db)):
    """Checks that failed most often in the last 30 days, counted per affected request (role-scoped)."""
    from datetime import datetime, timedelta, timezone

    from sqlalchemy import func, select

    from app.models import KycRequest, VerificationResult
    from app.services.requests import scoped_requests

    since = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=30)
    ids = scoped_requests(user).with_only_columns(KycRequest.id)
    rows = db.execute(select(VerificationResult.check_name, func.count(func.distinct(VerificationResult.request_id)))
                      .where(VerificationResult.request_id.in_(ids), VerificationResult.status == "FAILED", VerificationResult.processed_at >= since)
                      .group_by(VerificationResult.check_name).order_by(func.count(func.distinct(VerificationResult.request_id)).desc()).limit(6)).all()
    checked = db.scalar(select(func.count(func.distinct(VerificationResult.request_id)))
                        .where(VerificationResult.request_id.in_(ids), VerificationResult.processed_at >= since))
    return {"checked_requests": checked, "checks": [{"check_name": name, "requests": count} for name, count in rows]}
