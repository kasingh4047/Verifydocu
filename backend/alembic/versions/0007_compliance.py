"""Review and compliance: decisions, comments, bank settings, deletion requests,
queue counters, user lifecycle fields and tamper-resistant audit events.

audit_events is rebuilt (bank_id becomes nullable for platform-level events; adds
outcome, ip_address and integrity_mac). Existing events keep a NULL integrity_mac
and are reported as legacy (unsigned) by the integrity check.

SQLite triggers make audit events immutable: UPDATE is always refused and DELETE is
refused unless the row is older than the bank's purge boundary in system_markers,
which only the retention job sets. PostgreSQL deployments need equivalent triggers
(or a role without UPDATE/DELETE on the table).
"""

from alembic import op
import sqlalchemy as sa

revision = "0007_compliance"
down_revision = "0006_verification"
branch_labels = None
depends_on = None

EPOCH = "1970-01-01 00:00:00"


def audit_table(name: str, new: bool):
    columns = [
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("actor_id", sa.String(36), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("actor_type", sa.String(10), nullable=False),
        sa.Column("bank_id", sa.String(36), sa.ForeignKey("banks.id"), nullable=new),
        sa.Column("action", sa.String(40), nullable=False),
        sa.Column("entity_type", sa.String(20), nullable=False),
        sa.Column("entity_id", sa.String(36), nullable=False),
        sa.Column("from_status", sa.String(30), nullable=True),
        sa.Column("to_status", sa.String(30), nullable=True),
        sa.Column("from_reviewer_id", sa.String(36), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("to_reviewer_id", sa.String(36), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("details", sa.JSON(), nullable=True),
    ]
    if new:
        columns += [
            sa.Column("outcome", sa.String(10), nullable=False),
            sa.Column("ip_address", sa.String(45), nullable=True),
            sa.Column("integrity_mac", sa.String(64), nullable=True),
        ]
    columns += [
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint("actor_type IN ('USER', 'CUSTOMER', 'SYSTEM')", name="ck_audit_events_actor_type"),
        sa.CheckConstraint("actor_type <> 'USER' OR actor_id IS NOT NULL", name="ck_audit_events_user_actor"),
    ]
    if new:
        columns.append(sa.CheckConstraint("outcome IN ('SUCCESS', 'FAILURE', 'DENIED')", name="ck_audit_events_outcome"))
    return op.create_table(name, *columns)


def create_audit_indexes(new: bool) -> None:
    op.create_index("ix_audit_events_bank_id", "audit_events", ["bank_id"])
    op.create_index("ix_audit_events_entity_id", "audit_events", ["entity_id"])
    op.create_index("ix_audit_events_bank_created", "audit_events", ["bank_id", "created_at"])
    if new:
        op.create_index("ix_audit_events_bank_action", "audit_events", ["bank_id", "action"])


def upgrade() -> None:
    sqlite = op.get_bind().dialect.name == "sqlite"

    op.add_column("kyc_requests", sa.Column("status_changed_at", sa.DateTime(), nullable=False, server_default=EPOCH))
    op.add_column("kyc_requests", sa.Column("checks_failed", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("kyc_requests", sa.Column("checks_flagged", sa.Integer(), nullable=False, server_default="0"))
    # Backfill: the latest status-change audit event, or the creation time.
    op.execute(
        "UPDATE kyc_requests SET status_changed_at = COALESCE((SELECT MAX(created_at) FROM audit_events "
        "WHERE audit_events.entity_id = kyc_requests.id AND audit_events.to_status IS NOT NULL), created_at)"
    )
    op.create_index("ix_kyc_requests_bank_status_changed", "kyc_requests", ["bank_id", "status", "status_changed_at"])
    op.add_column("users", sa.Column("must_change_password", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("users", sa.Column("created_at", sa.DateTime(), nullable=True))

    audit_table("audit_events_new", new=True)
    op.execute(
        "INSERT INTO audit_events_new (id, actor_id, actor_type, bank_id, action, entity_type, entity_id, from_status, to_status, "
        "from_reviewer_id, to_reviewer_id, details, outcome, ip_address, integrity_mac, created_at) "
        "SELECT id, actor_id, actor_type, bank_id, action, entity_type, entity_id, from_status, to_status, from_reviewer_id, "
        "to_reviewer_id, details, 'SUCCESS', NULL, NULL, created_at FROM audit_events"
    )
    op.drop_table("audit_events")
    op.rename_table("audit_events_new", "audit_events")
    create_audit_indexes(new=True)

    op.create_table(
        "system_markers",
        sa.Column("key", sa.String(60), primary_key=True),
        sa.Column("value", sa.String(100), nullable=False),
    )
    op.create_table(
        "bank_settings",
        sa.Column("bank_id", sa.String(36), sa.ForeignKey("banks.id"), primary_key=True),
        sa.Column("document_retention_days", sa.Integer(), nullable=False),
        sa.Column("kyc_data_retention_days", sa.Integer(), nullable=False),
        sa.Column("audit_retention_days", sa.Integer(), nullable=False),
        sa.Column("incomplete_request_expiry_days", sa.Integer(), nullable=False),
        sa.Column("document_download_roles", sa.JSON(), nullable=False),
        sa.Column("export_roles", sa.JSON(), nullable=False),
        sa.Column("mask_pii_in_exports", sa.Boolean(), nullable=False),
        sa.Column("mandatory_checks", sa.JSON(), nullable=False),
        sa.Column("allow_override", sa.Boolean(), nullable=False),
        sa.Column("name_match_pass", sa.Float(), nullable=False),
        sa.Column("name_match_warn", sa.Float(), nullable=False),
        sa.Column("expiry_warning_days", sa.Integer(), nullable=False),
        sa.Column("address_proof_max_age_days", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("updated_by", sa.String(36), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.CheckConstraint("document_retention_days >= 30", name="ck_bank_settings_document_retention"),
        sa.CheckConstraint("kyc_data_retention_days >= 30", name="ck_bank_settings_kyc_retention"),
        sa.CheckConstraint("audit_retention_days >= 365", name="ck_bank_settings_audit_retention"),
        sa.CheckConstraint("incomplete_request_expiry_days BETWEEN 7 AND 365", name="ck_bank_settings_expiry"),
        sa.CheckConstraint("name_match_warn <= name_match_pass", name="ck_bank_settings_name_thresholds"),
    )
    op.create_table(
        "review_decisions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("bank_id", sa.String(36), sa.ForeignKey("banks.id"), nullable=False),
        sa.Column("request_id", sa.String(36), sa.ForeignKey("kyc_requests.id", ondelete="CASCADE"), nullable=False),
        sa.Column("reviewer_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("decision", sa.String(25), nullable=False),
        sa.Column("reason", sa.String(1000), nullable=True),
        sa.Column("override", sa.Boolean(), nullable=False),
        sa.Column("override_reason", sa.String(1000), nullable=True),
        sa.Column("overridden_checks", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint("decision IN ('APPROVED', 'REJECTED', 'CORRECTION_REQUIRED')", name="ck_review_decisions_decision"),
        sa.CheckConstraint("override = 0 OR override_reason IS NOT NULL", name="ck_review_decisions_override_reason"),
    )
    op.create_index("ix_review_decisions_request", "review_decisions", ["request_id", "created_at"])
    op.create_index("ix_review_decisions_bank_created", "review_decisions", ["bank_id", "created_at"])
    op.create_table(
        "review_comments",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("bank_id", sa.String(36), sa.ForeignKey("banks.id"), nullable=False),
        sa.Column("request_id", sa.String(36), sa.ForeignKey("kyc_requests.id", ondelete="CASCADE"), nullable=False),
        sa.Column("author_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("body", sa.String(1000), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_review_comments_request", "review_comments", ["request_id", "created_at"])
    op.create_table(
        "deletion_requests",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("bank_id", sa.String(36), sa.ForeignKey("banks.id"), nullable=False),
        sa.Column("customer_id", sa.String(36), sa.ForeignKey("customers.id"), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("requested_by", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("decided_by", sa.String(36), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("decision_note", sa.String(500), nullable=True),
        sa.Column("eligible_after", sa.DateTime(), nullable=True),
        sa.Column("outcome", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("decided_at", sa.DateTime(), nullable=True),
        sa.Column("completed_at", sa.DateTime(), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.CheckConstraint("status IN ('PENDING', 'APPROVED', 'REJECTED', 'COMPLETED')", name="ck_deletion_requests_status"),
        sa.CheckConstraint("decided_by IS NULL OR decided_by <> requested_by", name="ck_deletion_requests_four_eyes"),
    )
    op.create_index("ix_deletion_requests_bank_status", "deletion_requests", ["bank_id", "status"])

    if sqlite:
        op.execute("CREATE TRIGGER audit_events_immutable BEFORE UPDATE ON audit_events "
                   "BEGIN SELECT RAISE(ABORT, 'audit events are immutable'); END")
        op.execute("CREATE TRIGGER audit_events_retention_guard BEFORE DELETE ON audit_events "
                   "WHEN OLD.bank_id IS NULL OR OLD.created_at >= COALESCE((SELECT value FROM system_markers "
                   "WHERE key = 'audit_purge_before:' || OLD.bank_id), '0') "
                   "BEGIN SELECT RAISE(ABORT, 'audit events cannot be deleted within their retention period'); END")


def downgrade() -> None:
    connection = op.get_bind()
    if connection.exec_driver_sql("SELECT count(*) FROM audit_events WHERE bank_id IS NULL").scalar():
        raise RuntimeError("Cannot downgrade 0007_compliance while platform-level audit events exist")
    if connection.dialect.name == "sqlite":
        op.execute("DROP TRIGGER IF EXISTS audit_events_retention_guard")
        op.execute("DROP TRIGGER IF EXISTS audit_events_immutable")
    op.drop_index("ix_deletion_requests_bank_status", table_name="deletion_requests")
    op.drop_table("deletion_requests")
    op.drop_index("ix_review_comments_request", table_name="review_comments")
    op.drop_table("review_comments")
    op.drop_index("ix_review_decisions_bank_created", table_name="review_decisions")
    op.drop_index("ix_review_decisions_request", table_name="review_decisions")
    op.drop_table("review_decisions")
    op.drop_table("bank_settings")
    op.drop_table("system_markers")

    audit_table("audit_events_new", new=False)
    op.execute(
        "INSERT INTO audit_events_new (id, actor_id, actor_type, bank_id, action, entity_type, entity_id, from_status, to_status, "
        "from_reviewer_id, to_reviewer_id, details, created_at) SELECT id, actor_id, actor_type, bank_id, action, entity_type, "
        "entity_id, from_status, to_status, from_reviewer_id, to_reviewer_id, details, created_at FROM audit_events"
    )
    op.drop_table("audit_events")
    op.rename_table("audit_events_new", "audit_events")
    create_audit_indexes(new=False)

    with op.batch_alter_table("users") as batch:
        batch.drop_column("created_at")
        batch.drop_column("must_change_password")
    op.drop_index("ix_kyc_requests_bank_status_changed", table_name="kyc_requests")
    with op.batch_alter_table("kyc_requests") as batch:
        batch.drop_column("checks_flagged")
        batch.drop_column("checks_failed")
        batch.drop_column("status_changed_at")
