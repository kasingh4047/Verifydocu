from datetime import datetime

from sqlalchemy import JSON, CheckConstraint, DateTime, ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.kyc import utcnow
from app.models.security import new_id
from app.models.vocabulary import DOCUMENT_CATEGORIES, DOCUMENT_STATUSES, sql_in


class Document(Base):
    """One required document slot on a KYC request (e.g. its PAN Card).

    Each upload creates an immutable DocumentVersion; ``current_version_id`` points
    at the one under consideration. Status describes the current version.
    """

    __tablename__ = "documents"
    __table_args__ = (
        UniqueConstraint("request_id", "category", name="uq_documents_request_category"),
        CheckConstraint(f"category IN ({sql_in(DOCUMENT_CATEGORIES)})", name="ck_documents_category"),
        CheckConstraint(f"status IN ({sql_in(DOCUMENT_STATUSES)})", name="ck_documents_status"),
        Index("ix_documents_bank_status", "bank_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    bank_id: Mapped[str] = mapped_column(ForeignKey("banks.id"), nullable=False, index=True)
    request_id: Mapped[str] = mapped_column(ForeignKey("kyc_requests.id", ondelete="CASCADE"), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(25), nullable=False, default="UPLOADED")
    current_version_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow, onupdate=utcnow)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    __mapper_args__ = {"version_id_col": version}


class DocumentVersion(Base):
    __tablename__ = "document_versions"
    __table_args__ = (
        UniqueConstraint("document_id", "version_number", name="uq_document_versions_number"),
        CheckConstraint("content_type IN ('application/pdf', 'image/jpeg', 'image/png')", name="ck_document_versions_type"),
        CheckConstraint("uploaded_by_type IN ('USER', 'CUSTOMER')", name="ck_document_versions_uploader"),
        Index("ix_document_versions_bank_hash", "bank_id", "sha256"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), nullable=False, index=True)
    bank_id: Mapped[str] = mapped_column(ForeignKey("banks.id"), nullable=False)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    # Random server-side name; never derived from user input. Null once the file is deleted.
    storage_key: Mapped[str | None] = mapped_column(String(32), nullable=True)
    original_filename: Mapped[str] = mapped_column(String(120), nullable=False)
    content_type: Mapped[str] = mapped_column(String(30), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    page_count: Mapped[int] = mapped_column(Integer, nullable=False)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    uploaded_by_type: Mapped[str] = mapped_column(String(10), nullable=False)
    uploaded_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    # Set when the customer submits; submitted versions are evidence and cannot be deleted by users.
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Upload quality gate (revision 0009): PASSED, WARNING or FAILED; NULL = not assessed yet.
    # Issues hold customer-safe codes and messages only, never extracted text.
    quality_status: Mapped[str | None] = mapped_column(String(10), nullable=True)
    quality_issues: Mapped[list | None] = mapped_column(JSON, nullable=True)
    quality_checked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class DocumentComment(Base):
    """Reviewer and staff notes on a document, including the reason for each decision."""

    __tablename__ = "document_comments"
    __table_args__ = (
        CheckConstraint("kind IN ('COMMENT', 'DECISION')", name="ck_document_comments_kind"),
        Index("ix_document_comments_document", "document_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    document_id: Mapped[str] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), nullable=False)
    bank_id: Mapped[str] = mapped_column(ForeignKey("banks.id"), nullable=False)
    version_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    author_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    kind: Mapped[str] = mapped_column(String(10), nullable=False, default="COMMENT")
    status: Mapped[str | None] = mapped_column(String(25), nullable=True)
    body: Mapped[str] = mapped_column(String(1000), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
