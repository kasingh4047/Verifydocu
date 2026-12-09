"""Add bank customers, KYC requests, and transactional audit events."""

from alembic import op
import sqlalchemy as sa

revision = "0003_bank_kyc"
down_revision = "0002_security"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "customers",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("bank_id", sa.String(36), sa.ForeignKey("banks.id"), nullable=False),
        sa.Column("full_name", sa.String(150), nullable=False),
        sa.Column("normalized_name", sa.String(150), nullable=False),
        sa.Column("email", sa.String(254), nullable=True),
        sa.Column("mobile", sa.String(13), nullable=False),
        sa.Column("date_of_birth", sa.Date(), nullable=True),
        sa.Column("address", sa.String(500), nullable=True),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.UniqueConstraint("bank_id", "mobile", name="uq_customers_bank_mobile"),
        sa.UniqueConstraint("id", "bank_id", name="uq_customers_id_bank"),
        sa.CheckConstraint("status IN ('ACTIVE', 'INACTIVE')", name="ck_customers_status"),
    )
    op.create_index("ix_customers_bank_id", "customers", ["bank_id"])
    op.create_table(
        "kyc_requests",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("bank_id", sa.String(36), sa.ForeignKey("banks.id"), nullable=False),
        sa.Column("customer_id", sa.String(36), nullable=False),
        sa.Column("created_by", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("assigned_reviewer_id", sa.String(36), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("due_date", sa.Date(), nullable=True),
        sa.Column("required_documents", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("remarks", sa.String(1000), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["customer_id", "bank_id"], ["customers.id", "customers.bank_id"]),
        sa.CheckConstraint(
            "status IN ('DRAFT','CREATED','AWAITING_CUSTOMER','IN_PROGRESS','UNDER_REVIEW','COMPLETED','REJECTED','CANCELLED')",
            name="ck_kyc_requests_status",
        ),
    )
    op.create_index("ix_kyc_requests_bank_id", "kyc_requests", ["bank_id"])
    op.create_table(
        "audit_events",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("actor_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("bank_id", sa.String(36), sa.ForeignKey("banks.id"), nullable=False),
        sa.Column("action", sa.String(40), nullable=False),
        sa.Column("entity_type", sa.String(20), nullable=False),
        sa.Column("entity_id", sa.String(36), nullable=False),
        sa.Column("from_status", sa.String(20), nullable=True),
        sa.Column("to_status", sa.String(20), nullable=True),
        sa.Column("from_reviewer_id", sa.String(36), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("to_reviewer_id", sa.String(36), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_audit_events_bank_id", "audit_events", ["bank_id"])
    op.create_index("ix_audit_events_entity_id", "audit_events", ["entity_id"])


def downgrade() -> None:
    op.drop_index("ix_audit_events_entity_id", table_name="audit_events")
    op.drop_index("ix_audit_events_bank_id", table_name="audit_events")
    op.drop_table("audit_events")
    op.drop_index("ix_kyc_requests_bank_id", table_name="kyc_requests")
    op.drop_table("kyc_requests")
    op.drop_index("ix_customers_bank_id", table_name="customers")
    op.drop_table("customers")
