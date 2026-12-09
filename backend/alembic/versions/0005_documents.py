"""Document management: documents, immutable versions and reviewer comments.

Additive only (new tables), so no existing data is touched and downgrade simply
drops them. Encrypted files in private storage are not deleted by a downgrade;
remove them separately according to the retention policy.
"""

from alembic import op
import sqlalchemy as sa

revision = "0005_documents"
down_revision = "0004_kyc_management"
branch_labels = None
depends_on = None

CATEGORIES = ("PAN_CARD", "AADHAAR_CARD", "PASSPORT", "DRIVING_LICENCE", "VOTER_ID", "ADDRESS_PROOF")
STATUSES = ("UPLOADED", "PROCESSING", "PROCESSED", "VERIFICATION_FAILED", "PENDING_REVIEW", "ACCEPTED", "REJECTED", "RESUBMISSION_REQUIRED")


def sql_in(values) -> str:
    return ", ".join(f"'{value}'" for value in values)


def upgrade() -> None:
    op.create_table(
        "documents",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("bank_id", sa.String(36), sa.ForeignKey("banks.id"), nullable=False),
        sa.Column("request_id", sa.String(36), sa.ForeignKey("kyc_requests.id", ondelete="CASCADE"), nullable=False),
        sa.Column("category", sa.String(20), nullable=False),
        sa.Column("status", sa.String(25), nullable=False),
        sa.Column("current_version_id", sa.String(36), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.UniqueConstraint("request_id", "category", name="uq_documents_request_category"),
        sa.CheckConstraint(f"category IN ({sql_in(CATEGORIES)})", name="ck_documents_category"),
        sa.CheckConstraint(f"status IN ({sql_in(STATUSES)})", name="ck_documents_status"),
    )
    op.create_index("ix_documents_bank_id", "documents", ["bank_id"])
    op.create_index("ix_documents_request_id", "documents", ["request_id"])
    op.create_index("ix_documents_bank_status", "documents", ["bank_id", "status"])
    op.create_table(
        "document_versions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("document_id", sa.String(36), sa.ForeignKey("documents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("bank_id", sa.String(36), sa.ForeignKey("banks.id"), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("storage_key", sa.String(32), nullable=True),
        sa.Column("original_filename", sa.String(120), nullable=False),
        sa.Column("content_type", sa.String(30), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("page_count", sa.Integer(), nullable=False),
        sa.Column("width", sa.Integer(), nullable=True),
        sa.Column("height", sa.Integer(), nullable=True),
        sa.Column("uploaded_by_type", sa.String(10), nullable=False),
        sa.Column("uploaded_by", sa.String(36), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("submitted_at", sa.DateTime(), nullable=True),
        sa.Column("deleted_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("document_id", "version_number", name="uq_document_versions_number"),
        sa.CheckConstraint("content_type IN ('application/pdf', 'image/jpeg', 'image/png')", name="ck_document_versions_type"),
        sa.CheckConstraint("uploaded_by_type IN ('USER', 'CUSTOMER')", name="ck_document_versions_uploader"),
    )
    op.create_index("ix_document_versions_document_id", "document_versions", ["document_id"])
    op.create_index("ix_document_versions_bank_hash", "document_versions", ["bank_id", "sha256"])
    op.create_table(
        "document_comments",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("document_id", sa.String(36), sa.ForeignKey("documents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("bank_id", sa.String(36), sa.ForeignKey("banks.id"), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=True),
        sa.Column("author_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("status", sa.String(25), nullable=True),
        sa.Column("body", sa.String(1000), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint("kind IN ('COMMENT', 'DECISION')", name="ck_document_comments_kind"),
    )
    op.create_index("ix_document_comments_document", "document_comments", ["document_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_document_comments_document", table_name="document_comments")
    op.drop_table("document_comments")
    op.drop_index("ix_document_versions_bank_hash", table_name="document_versions")
    op.drop_index("ix_document_versions_document_id", table_name="document_versions")
    op.drop_table("document_versions")
    op.drop_index("ix_documents_bank_status", table_name="documents")
    op.drop_index("ix_documents_request_id", table_name="documents")
    op.drop_index("ix_documents_bank_id", table_name="documents")
    op.drop_table("documents")
