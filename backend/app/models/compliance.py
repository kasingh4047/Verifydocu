from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, Float, ForeignKey, Index, Integer, JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.kyc import utcnow
from app.models.security import new_id
from app.models.vocabulary import DEFAULT_SLA_HOURS


class BankSettings(Base):
    """Per-bank compliance and verification configuration. Changes are audited with old and new values."""

    __tablename__ = "bank_settings"
    __table_args__ = (
        CheckConstraint("document_retention_days >= 30", name="ck_bank_settings_document_retention"),
        CheckConstraint("kyc_data_retention_days >= 30", name="ck_bank_settings_kyc_retention"),
        CheckConstraint("audit_retention_days >= 365", name="ck_bank_settings_audit_retention"),
        CheckConstraint("incomplete_request_expiry_days BETWEEN 7 AND 365", name="ck_bank_settings_expiry"),
        CheckConstraint("name_match_warn <= name_match_pass", name="ck_bank_settings_name_thresholds"),
    )

    bank_id: Mapped[str] = mapped_column(ForeignKey("banks.id"), primary_key=True)
    # Retention (days). Defaults are placeholders: set them from the bank's approved retention schedule.
    document_retention_days: Mapped[int] = mapped_column(Integer, nullable=False, default=1825)
    kyc_data_retention_days: Mapped[int] = mapped_column(Integer, nullable=False, default=1825)
    audit_retention_days: Mapped[int] = mapped_column(Integer, nullable=False, default=2555)
    incomplete_request_expiry_days: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    # Access
    document_download_roles: Mapped[list] = mapped_column(JSON, nullable=False, default=lambda: ["BANK_ADMIN", "BANK_REVIEWER"])
    export_roles: Mapped[list] = mapped_column(JSON, nullable=False, default=lambda: ["BANK_ADMIN", "AUDITOR"])
    mask_pii_in_exports: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # Review policy
    mandatory_checks: Mapped[list] = mapped_column(JSON, nullable=False, default=lambda: [
        "validation.id_format", "validation.expiry", "matching.name_declared", "matching.dob_declared", "duplicates.identity"])
    allow_override: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # Give each submitted request to the available reviewer with the fewest open requests
    auto_assign_reviewers: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # Review SLA: elapsed hours from submission to decision, per priority
    sla_urgent_hours: Mapped[int] = mapped_column(Integer, nullable=False, default=DEFAULT_SLA_HOURS["URGENT"])
    sla_high_hours: Mapped[int] = mapped_column(Integer, nullable=False, default=DEFAULT_SLA_HOURS["HIGH"])
    sla_normal_hours: Mapped[int] = mapped_column(Integer, nullable=False, default=DEFAULT_SLA_HOURS["NORMAL"])
    sla_low_hours: Mapped[int] = mapped_column(Integer, nullable=False, default=DEFAULT_SLA_HOURS["LOW"])
    # Periodic re-KYC: years between verifications per customer risk level, and how early to show them
    rekyc_high_years: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    rekyc_medium_years: Mapped[int] = mapped_column(Integer, nullable=False, default=8)
    rekyc_low_years: Mapped[int] = mapped_column(Integer, nullable=False, default=10)
    rekyc_due_soon_days: Mapped[int] = mapped_column(Integer, nullable=False, default=60)
    # Verification thresholds
    name_match_pass: Mapped[float] = mapped_column(Float, nullable=False, default=0.9)
    name_match_warn: Mapped[float] = mapped_column(Float, nullable=False, default=0.75)
    expiry_warning_days: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    address_proof_max_age_days: Mapped[int] = mapped_column(Integer, nullable=False, default=90)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow, onupdate=utcnow)
    updated_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    __mapper_args__ = {"version_id_col": version}


class ReviewDecision(Base):
    """Immutable record of each reviewer decision, including any documented policy override."""

    __tablename__ = "review_decisions"
    __table_args__ = (
        CheckConstraint("decision IN ('APPROVED', 'REJECTED', 'CORRECTION_REQUIRED')", name="ck_review_decisions_decision"),
        CheckConstraint("override = 0 OR override_reason IS NOT NULL", name="ck_review_decisions_override_reason"),
        Index("ix_review_decisions_request", "request_id", "created_at"),
        Index("ix_review_decisions_bank_created", "bank_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    bank_id: Mapped[str] = mapped_column(ForeignKey("banks.id"), nullable=False)
    request_id: Mapped[str] = mapped_column(ForeignKey("kyc_requests.id", ondelete="CASCADE"), nullable=False)
    reviewer_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    decision: Mapped[str] = mapped_column(String(25), nullable=False)
    reason: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    override: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    override_reason: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    overridden_checks: Mapped[list | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)


class ReviewComment(Base):
    """Internal request-level notes. Never shown to the customer."""

    __tablename__ = "review_comments"
    __table_args__ = (Index("ix_review_comments_request", "request_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    bank_id: Mapped[str] = mapped_column(ForeignKey("banks.id"), nullable=False)
    request_id: Mapped[str] = mapped_column(ForeignKey("kyc_requests.id", ondelete="CASCADE"), nullable=False)
    author_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    body: Mapped[str] = mapped_column(String(1000), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)


class DeletionRequest(Base):
    """A customer's request to erase their personal data, approved by a second person."""

    __tablename__ = "deletion_requests"
    __table_args__ = (
        CheckConstraint("status IN ('PENDING', 'APPROVED', 'REJECTED', 'COMPLETED')", name="ck_deletion_requests_status"),
        CheckConstraint("decided_by IS NULL OR decided_by <> requested_by", name="ck_deletion_requests_four_eyes"),
        Index("ix_deletion_requests_bank_status", "bank_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    bank_id: Mapped[str] = mapped_column(ForeignKey("banks.id"), nullable=False)
    customer_id: Mapped[str] = mapped_column(ForeignKey("customers.id"), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="PENDING")
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    requested_by: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    decided_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    decision_note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # Earliest date erasure can run, when regulatory retention still applies.
    eligible_after: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    outcome: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    __mapper_args__ = {"version_id_col": version}


class SystemMarker(Base):
    """Small key/value markers used by maintenance jobs (e.g. the audit purge boundary)."""

    __tablename__ = "system_markers"

    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    value: Mapped[str] = mapped_column(String(100), nullable=False)
