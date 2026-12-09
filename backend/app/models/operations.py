from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.kyc import utcnow
from app.models.security import new_id

NOTIFICATION_KINDS = ("ASSIGNED", "DOCUMENTS_SUBMITTED", "REVIEW_PENDING", "CORRECTION_REQUIRED", "APPROVED", "REJECTED")


class Notification(Base):
    """In-app notification for one bank user. Contains references, not customer personal data."""

    __tablename__ = "notifications"
    __table_args__ = (
        CheckConstraint("status IN ('UNREAD', 'READ', 'ARCHIVED')", name="ck_notifications_status"),
        CheckConstraint(f"kind IN ({', '.join(repr(kind) for kind in NOTIFICATION_KINDS)})", name="ck_notifications_kind"),
        Index("ix_notifications_user_status", "user_id", "status", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    bank_id: Mapped[str] = mapped_column(ForeignKey("banks.id"), nullable=False)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    kind: Mapped[str] = mapped_column(String(25), nullable=False)
    title: Mapped[str] = mapped_column(String(150), nullable=False)
    body: Mapped[str] = mapped_column(String(300), nullable=False)
    request_id: Mapped[str | None] = mapped_column(ForeignKey("kyc_requests.id", ondelete="CASCADE"), nullable=True)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="UNREAD")
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    read_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class RateLimitEvent(Base):
    """One counted attempt for a rate-limit key, shared by every API process."""

    __tablename__ = "rate_limit_events"
    __table_args__ = (Index("ix_rate_limit_events_key_time", "key", "created_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    key: Mapped[str] = mapped_column(String(200), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
