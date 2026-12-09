"""Operations: in-app notifications, shared rate-limit events, PostgreSQL audit guards.

Additive. On PostgreSQL this revision installs the audit-event immutability triggers
that 0007 created for SQLite (same rules: no UPDATE; DELETE only behind the bank's
retention purge marker).
"""

from alembic import op
import sqlalchemy as sa

revision = "0008_operations"
down_revision = "0007_compliance"
branch_labels = None
depends_on = None

KINDS = ("ASSIGNED", "DOCUMENTS_SUBMITTED", "REVIEW_PENDING", "CORRECTION_REQUIRED", "APPROVED", "REJECTED")

POSTGRES_GUARDS = """
CREATE OR REPLACE FUNCTION docuverify_audit_guard() RETURNS trigger AS $$
BEGIN
    IF TG_OP = 'UPDATE' THEN
        RAISE EXCEPTION 'audit events are immutable';
    END IF;
    IF OLD.bank_id IS NULL OR OLD.created_at >= COALESCE(
        (SELECT value::timestamp FROM system_markers WHERE key = 'audit_purge_before:' || OLD.bank_id), '-infinity') THEN
        RAISE EXCEPTION 'audit events cannot be deleted within their retention period';
    END IF;
    RETURN OLD;
END;
$$ LANGUAGE plpgsql;
CREATE TRIGGER audit_events_guard BEFORE UPDATE OR DELETE ON audit_events FOR EACH ROW EXECUTE FUNCTION docuverify_audit_guard();
"""


def upgrade() -> None:
    op.create_table(
        "notifications",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("bank_id", sa.String(36), sa.ForeignKey("banks.id"), nullable=False),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("kind", sa.String(25), nullable=False),
        sa.Column("title", sa.String(150), nullable=False),
        sa.Column("body", sa.String(300), nullable=False),
        sa.Column("request_id", sa.String(36), sa.ForeignKey("kyc_requests.id", ondelete="CASCADE"), nullable=True),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("read_at", sa.DateTime(), nullable=True),
        sa.CheckConstraint("status IN ('UNREAD', 'READ', 'ARCHIVED')", name="ck_notifications_status"),
        sa.CheckConstraint(f"kind IN ({', '.join(repr(kind) for kind in KINDS)})", name="ck_notifications_kind"),
    )
    op.create_index("ix_notifications_user_status", "notifications", ["user_id", "status", "created_at"])
    op.create_table(
        "rate_limit_events",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("key", sa.String(200), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_rate_limit_events_key_time", "rate_limit_events", ["key", "created_at"])
    if op.get_bind().dialect.name == "postgresql":
        op.execute(POSTGRES_GUARDS)


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP TRIGGER IF EXISTS audit_events_guard ON audit_events")
        op.execute("DROP FUNCTION IF EXISTS docuverify_audit_guard()")
    op.drop_index("ix_rate_limit_events_key_time", table_name="rate_limit_events")
    op.drop_table("rate_limit_events")
    op.drop_index("ix_notifications_user_status", table_name="notifications")
    op.drop_table("notifications")
