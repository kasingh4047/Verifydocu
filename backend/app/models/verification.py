from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, Float, ForeignKey, Index, Integer, JSON, LargeBinary, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.kyc import utcnow
from app.models.security import new_id
from app.models.vocabulary import CHECK_STATUSES, JOB_STATUSES, sql_in


class VerificationJob(Base):
    """Queued automated processing of one document version. Processed by a background worker."""

    __tablename__ = "verification_jobs"
    __table_args__ = (
        CheckConstraint(f"status IN ({sql_in(JOB_STATUSES)})", name="ck_verification_jobs_status"),
        CheckConstraint("triggered_by_type IN ('USER', 'CUSTOMER', 'SYSTEM')", name="ck_verification_jobs_trigger"),
        Index("ix_verification_jobs_queue", "status", "created_at"),
        Index("ix_verification_jobs_request", "request_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    bank_id: Mapped[str] = mapped_column(ForeignKey("banks.id"), nullable=False)
    request_id: Mapped[str] = mapped_column(ForeignKey("kyc_requests.id", ondelete="CASCADE"), nullable=False)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), nullable=False)
    version_id: Mapped[str] = mapped_column(ForeignKey("document_versions.id", ondelete="CASCADE"), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="QUEUED")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    triggered_by_type: Mapped[str] = mapped_column(String(10), nullable=False, default="SYSTEM")
    triggered_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class VerificationResult(Base):
    """Outcome of one check. Document-level checks carry a document/version; request-level ones do not."""

    __tablename__ = "verification_results"
    __table_args__ = (
        CheckConstraint(f"status IN ({sql_in(CHECK_STATUSES)})", name="ck_verification_results_status"),
        CheckConstraint("confidence IS NULL OR (confidence >= 0 AND confidence <= 1)", name="ck_verification_results_confidence"),
        Index("ix_verification_results_run", "run_id"),
        Index("ix_verification_results_request", "request_id", "processed_at"),
        Index("ix_verification_results_bank_status", "bank_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    # Job ID for document checks; a generated ID for each request-level run.
    run_id: Mapped[str] = mapped_column(String(36), nullable=False)
    bank_id: Mapped[str] = mapped_column(ForeignKey("banks.id"), nullable=False)
    request_id: Mapped[str] = mapped_column(ForeignKey("kyc_requests.id", ondelete="CASCADE"), nullable=False)
    document_id: Mapped[str | None] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), nullable=True)
    version_id: Mapped[str | None] = mapped_column(ForeignKey("document_versions.id", ondelete="CASCADE"), nullable=True)
    check_id: Mapped[str] = mapped_column(String(40), nullable=False)
    check_name: Mapped[str] = mapped_column(String(80), nullable=False)
    group: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    extracted_value: Mapped[str | None] = mapped_column(String(300), nullable=True)
    expected_value: Mapped[str | None] = mapped_column(String(300), nullable=True)
    mismatch: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    failure_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    details: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    processed_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)


class DocumentExtraction(Base):
    """Latest text and fields extracted from a document version.

    The text is encrypted with the document storage key and has Aadhaar numbers masked.
    ``id_fingerprint`` is a keyed hash of the normalized ID number, used only for
    within-bank duplicate detection; the number itself is not stored.
    """

    __tablename__ = "document_extractions"
    __table_args__ = (Index("ix_document_extractions_fingerprint", "bank_id", "id_fingerprint"),)

    version_id: Mapped[str] = mapped_column(ForeignKey("document_versions.id", ondelete="CASCADE"), primary_key=True)
    bank_id: Mapped[str] = mapped_column(ForeignKey("banks.id"), nullable=False)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True)
    job_id: Mapped[str] = mapped_column(String(36), nullable=False)
    engine: Mapped[str] = mapped_column(String(40), nullable=False)
    mean_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    word_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    text_ciphertext: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    fields: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    id_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
