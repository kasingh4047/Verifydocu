from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.dependencies import bank_member, get_db, require_origin
from app.models import User
from app.services import notifications

router = APIRouter(prefix="/notifications", tags=["notifications"])


@router.get("")
def list_notifications(status: Literal["UNREAD", "READ", "ARCHIVED"] | None = None, limit: int = Query(default=30, ge=1, le=100),
                       user: User = Depends(bank_member), db: Session = Depends(get_db)):
    """The signed-in user's notifications (excluding archived unless requested) and unread count."""
    return notifications.list_for(db, user, status, limit)


@router.post("/{notification_id}/read", dependencies=[Depends(require_origin)])
def mark_read(notification_id: str, user: User = Depends(bank_member), db: Session = Depends(get_db)):
    return notifications.set_status(db, user, notification_id, "READ")


@router.post("/{notification_id}/unread", dependencies=[Depends(require_origin)])
def mark_unread(notification_id: str, user: User = Depends(bank_member), db: Session = Depends(get_db)):
    return notifications.set_status(db, user, notification_id, "UNREAD")


@router.post("/{notification_id}/archive", dependencies=[Depends(require_origin)])
def archive(notification_id: str, user: User = Depends(bank_member), db: Session = Depends(get_db)):
    return notifications.set_status(db, user, notification_id, "ARCHIVED")


@router.post("/read-all", dependencies=[Depends(require_origin)])
def read_all(user: User = Depends(bank_member), db: Session = Depends(get_db)):
    return {"updated": notifications.read_all(db, user)}
