"""In-app notifications, written in the same transaction as the change that causes them.

Messages identify requests by reference only, never by customer personal data.
The person who made the change is not notified about their own action.
"""

from fastapi import HTTPException
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.models import KycRequest, Notification, User
from app.models.kyc import utcnow

MESSAGES = {
    "ASSIGNED": ("New assignment", "{reference} has been assigned to you."),
    "DOCUMENTS_SUBMITTED": ("Documents submitted", "The customer submitted documents for {reference}."),
    "REVIEW_PENDING": ("Review pending", "Automated checks finished for {reference}; it is ready for your review."),
    "CORRECTION_REQUIRED": ("Correction requested", "A correction was requested for {reference}."),
    "APPROVED": ("KYC approved", "{reference} was approved."),
    "REJECTED": ("KYC rejected", "{reference} was rejected."),
}
TRANSITION_KINDS = {
    "DOCUMENTS_SUBMITTED": ("DOCUMENTS_SUBMITTED", "owners"),
    "PENDING_REVIEW": ("REVIEW_PENDING", "reviewer"),
    "CORRECTION_REQUIRED": ("CORRECTION_REQUIRED", "owners"),
    "APPROVED": ("APPROVED", "owners"),
    "REJECTED": ("REJECTED", "owners"),
}


def notify(db: Session, record: KycRequest, kind: str, recipients, actor: User | None = None) -> None:
    title, body = MESSAGES[kind]
    targets = {user_id for user_id in recipients if user_id and (actor is None or user_id != actor.id)}
    if not targets:
        return
    active = db.scalars(select(User.id).where(User.id.in_(targets), User.bank_id == record.bank_id, User.is_active.is_(True))).all()
    for user_id in active:
        db.add(Notification(bank_id=record.bank_id, user_id=user_id, kind=kind, title=title,
                            body=body.format(reference=record.reference), request_id=record.id))


def on_transition(db: Session, record: KycRequest, target: str, actor: User | None) -> None:
    if target not in TRANSITION_KINDS:
        return
    kind, audience = TRANSITION_KINDS[target]
    recipients = [record.assigned_reviewer_id] if audience == "reviewer" else [record.assigned_executive_id or record.created_by]
    if target in ("APPROVED", "REJECTED"):
        recipients.append(record.created_by)
    notify(db, record, kind, recipients, actor)


# --- API ---------------------------------------------------------------------------

def output(item: Notification) -> dict:
    return {"id": item.id, "kind": item.kind, "title": item.title, "body": item.body, "request_id": item.request_id,
            "status": item.status, "created_at": item.created_at, "read_at": item.read_at}


def list_for(db: Session, user: User, status: str | None, limit: int) -> dict:
    query = select(Notification).where(Notification.user_id == user.id)
    query = query.where(Notification.status == status) if status else query.where(Notification.status != "ARCHIVED")
    items = db.scalars(query.order_by(Notification.created_at.desc()).limit(limit)).all()
    unread = db.scalar(select(func.count()).where(Notification.user_id == user.id, Notification.status == "UNREAD"))
    return {"items": [output(item) for item in items], "unread": unread}


def set_status(db: Session, user: User, notification_id: str, status: str) -> dict:
    item = db.scalar(select(Notification).where(Notification.id == notification_id, Notification.user_id == user.id))
    if item is None:
        raise HTTPException(status_code=404, detail="Notification not found")
    item.status = status
    if status != "UNREAD" and item.read_at is None:
        item.read_at = utcnow()
    if status == "UNREAD":
        item.read_at = None
    db.commit()
    return output(item)


def read_all(db: Session, user: User) -> int:
    result = db.execute(update(Notification).where(Notification.user_id == user.id, Notification.status == "UNREAD")
                        .values(status="READ", read_at=utcnow()))
    db.commit()
    return result.rowcount
