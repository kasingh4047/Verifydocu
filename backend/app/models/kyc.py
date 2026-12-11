from datetime import date, datetime, timezone
from uuid import uuid4

from sqlalchemy import CheckConstraint, Date, DateTime, ForeignKey, ForeignKeyConstraint, Index, Integer, JSON, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.security import new_id
from app.models.vocabulary import (
    AUDIT_ACTOR_TYPES, REQUEST_PRIORITIES, REQUEST_STATUSES, new_customer_reference, new_request_reference, sql_in,
)


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def new_request_id() -> str:
    return f"KYC-{uuid4().hex.upper()}"


class Customer(Base):
    __tablename__ = "customers"
    __table_args__ = (
        UniqueConstraint("bank_id", "mobile", name="uq_customers_bank_mobile"),
        UniqueConstraint("id", "bank_id", name="uq_customers_id_bank"),
        CheckConstraint("status IN ('ACTIVE', 'INACTIVE')", name="ck_customers_status"),
        Index("ix_customers_bank_created", "bank_id", "created_at"),
        Index("ix_customers_bank_kyc_due", "bank_id", "next_kyc_due"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    reference: Mapped[str] = mapped_column(String(16), nullable=False, unique=True, default=new_customer_reference)
    bank_id: Mapped[str] = mapped_column(ForeignKey("banks.id"), nullable=False, index=True)
    full_name: Mapped[str] = mapped_column(String(150), nullable=False)
    normalized_name: Mapped[str] = mapped_column(String(150), nullable=False)
    email: Mapped[str | None] = mapped_column(String(254), nullable=True)
    mobile: Mapped[str] = mapped_column(String(13), nullable=False)
    date_of_birth: Mapped[date | None] = mapped_column(Date, nullable=True)
    address: Mapped[str | None] = mapped_column(String(500), nullable=True)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="ACTIVE")
    # Periodic re-KYC (services/rekyc.py): risk level, latest approval and the resulting due date.
    risk_level: Mapped[str] = mapped_column(String(10), nullable=False, default="MEDIUM")
    last_kyc_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    next_kyc_due: Mapped[date | None] = mapped_column(Date, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow, onupdate=utcnow)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    __mapper_args__ = {"version_id_col": version}


class KycRequest(Base):
    __tablename__ = "kyc_requests"
    __table_args__ = (
        ForeignKeyConstraint(["customer_id", "bank_id"], ["customers.id", "customers.bank_id"]),
        CheckConstraint(f"status IN ({sql_in(REQUEST_STATUSES)})", name="ck_kyc_requests_status"),
        CheckConstraint(f"priority IN ({sql_in(REQUEST_PRIORITIES)})", name="ck_kyc_requests_priority"),
        Index("ix_kyc_requests_bank_status", "bank_id", "status"),
        Index("ix_kyc_requests_bank_created", "bank_id", "created_at"),
        Index("ix_kyc_requests_customer", "bank_id", "customer_id"),
        Index("ix_kyc_requests_reviewer", "assigned_reviewer_id"),
        Index("ix_kyc_requests_executive", "assigned_executive_id"),
        Index("ix_kyc_requests_bank_status_changed", "bank_id", "status", "status_changed_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_request_id)
    reference: Mapped[str] = mapped_column(String(20), nullable=False, unique=True, default=new_request_reference)
    bank_id: Mapped[str] = mapped_column(ForeignKey("banks.id"), nullable=False, index=True)
    customer_id: Mapped[str] = mapped_column(String(36), nullable=False)
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    assigned_reviewer_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    assigned_executive_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    priority: Mapped[str] = mapped_column(String(10), nullable=False, default="NORMAL")
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    required_documents: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="INITIATED")
    # Latest reason recorded with a correction, rejection or cancellation.
    status_reason: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    remarks: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    # When the request entered its current status (queue age, retention clocks).
    status_changed_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    # Review SLA (services/sla.py): clock start (latest customer submission) and the resulting deadline.
    review_started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    review_due_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Latest automated results, denormalised for queue filtering: FAILED and MANUAL_REVIEW/WARNING counts.
    checks_failed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    checks_flagged: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow, onupdate=utcnow)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    __mapper_args__ = {"version_id_col": version}


class AuditEvent(Base):
    __tablename__ = "audit_events"
    __table_args__ = (
        CheckConstraint(f"actor_type IN ({sql_in(AUDIT_ACTOR_TYPES)})", name="ck_audit_events_actor_type"),
        CheckConstraint("actor_type <> 'USER' OR actor_id IS NOT NULL", name="ck_audit_events_user_actor"),
        CheckConstraint("outcome IN ('SUCCESS', 'FAILURE', 'DENIED')", name="ck_audit_events_outcome"),
        Index("ix_audit_events_bank_created", "bank_id", "created_at"),
        Index("ix_audit_events_bank_action", "bank_id", "action"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    # Null for customer (portal) and system actions; actor_type says which.
    actor_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    actor_type: Mapped[str] = mapped_column(String(10), nullable=False, default="USER")
    # Null for platform-level events (super admin actions, failed logins for unknown users).
    bank_id: Mapped[str | None] = mapped_column(ForeignKey("banks.id"), nullable=True, index=True)
    action: Mapped[str] = mapped_column(String(40), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(20), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    from_status: Mapped[str | None] = mapped_column(String(30), nullable=True)
    to_status: Mapped[str | None] = mapped_column(String(30), nullable=True)
    from_reviewer_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    to_reviewer_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    # Non-sensitive structured context (e.g. priority change, link expiry, reason).
    details: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    outcome: Mapped[str] = mapped_column(String(10), nullable=False, default="SUCCESS")
    ip_address: Mapped[str | None] = mapped_column(String(45), nullable=True)
    # HMAC over the event's fields; any later modification is detectable. Null for pre-0007 events.
    integrity_mac: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
