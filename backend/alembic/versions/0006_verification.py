"""Verification engine: job queue, per-check results and encrypted extractions.

Additive only. Downgrade drops the tables; extracted text is stored only here
(encrypted), so it is removed with them.
"""

from alembic import op
import sqlalchemy as sa

revision = "0006_verification"
down_revision = "0005_documents"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "verification_jobs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("bank_id", sa.String(36), sa.ForeignKey("banks.id"), nullable=False),
        sa.Column("request_id", sa.String(36), sa.ForeignKey("kyc_requests.id", ondelete="CASCADE"), nullable=False),
        sa.Column("document_id", sa.String(36), sa.ForeignKey("documents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("version_id", sa.String(36), sa.ForeignKey("document_versions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("error", sa.String(300), nullable=True),
        sa.Column("triggered_by_type", sa.String(10), nullable=False),
        sa.Column("triggered_by", sa.String(36), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.CheckConstraint("status IN ('QUEUED', 'RUNNING', 'COMPLETED', 'FAILED')", name="ck_verification_jobs_status"),
        sa.CheckConstraint("triggered_by_type IN ('USER', 'CUSTOMER', 'SYSTEM')", name="ck_verification_jobs_trigger"),
    )
    op.create_index("ix_verification_jobs_queue", "verification_jobs", ["status", "created_at"])
    op.create_index("ix_verification_jobs_request", "verification_jobs", ["request_id", "created_at"])
    op.create_table(
        "verification_results",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("run_id", sa.String(36), nullable=False),
        sa.Column("bank_id", sa.String(36), sa.ForeignKey("banks.id"), nullable=False),
        sa.Column("request_id", sa.String(36), sa.ForeignKey("kyc_requests.id", ondelete="CASCADE"), nullable=False),
        sa.Column("document_id", sa.String(36), sa.ForeignKey("documents.id", ondelete="CASCADE"), nullable=True),
        sa.Column("version_id", sa.String(36), sa.ForeignKey("document_versions.id", ondelete="CASCADE"), nullable=True),
        sa.Column("check_id", sa.String(40), nullable=False),
        sa.Column("check_name", sa.String(80), nullable=False),
        sa.Column("group", sa.String(20), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("extracted_value", sa.String(300), nullable=True),
        sa.Column("expected_value", sa.String(300), nullable=True),
        sa.Column("mismatch", sa.Boolean(), nullable=False),
        sa.Column("failure_reason", sa.String(500), nullable=True),
        sa.Column("details", sa.JSON(), nullable=True),
        sa.Column("processed_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint("status IN ('PASSED', 'FAILED', 'WARNING', 'MANUAL_REVIEW', 'NOT_APPLICABLE')", name="ck_verification_results_status"),
        sa.CheckConstraint("confidence IS NULL OR (confidence >= 0 AND confidence <= 1)", name="ck_verification_results_confidence"),
    )
    op.create_index("ix_verification_results_run", "verification_results", ["run_id"])
    op.create_index("ix_verification_results_request", "verification_results", ["request_id", "processed_at"])
    op.create_index("ix_verification_results_bank_status", "verification_results", ["bank_id", "status"])
    op.create_table(
        "document_extractions",
        sa.Column("version_id", sa.String(36), sa.ForeignKey("document_versions.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("bank_id", sa.String(36), sa.ForeignKey("banks.id"), nullable=False),
        sa.Column("document_id", sa.String(36), sa.ForeignKey("documents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("job_id", sa.String(36), nullable=False),
        sa.Column("engine", sa.String(40), nullable=False),
        sa.Column("mean_confidence", sa.Float(), nullable=True),
        sa.Column("word_count", sa.Integer(), nullable=False),
        sa.Column("text_ciphertext", sa.LargeBinary(), nullable=True),
        sa.Column("fields", sa.JSON(), nullable=False),
        sa.Column("id_fingerprint", sa.String(64), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_document_extractions_document_id", "document_extractions", ["document_id"])
    op.create_index("ix_document_extractions_fingerprint", "document_extractions", ["bank_id", "id_fingerprint"])


def downgrade() -> None:
    op.drop_index("ix_document_extractions_fingerprint", table_name="document_extractions")
    op.drop_index("ix_document_extractions_document_id", table_name="document_extractions")
    op.drop_table("document_extractions")
    op.drop_index("ix_verification_results_bank_status", table_name="verification_results")
    op.drop_index("ix_verification_results_request", table_name="verification_results")
    op.drop_index("ix_verification_results_run", table_name="verification_results")
    op.drop_table("verification_results")
    op.drop_index("ix_verification_jobs_request", table_name="verification_jobs")
    op.drop_index("ix_verification_jobs_queue", table_name="verification_jobs")
    op.drop_table("verification_jobs")
