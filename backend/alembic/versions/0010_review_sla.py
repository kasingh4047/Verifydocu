"""Review SLA: time limits per priority and a review deadline on each request.

Additive: four settings columns with defaults and two nullable columns on kyc_requests.
Requests already waiting for review get a deadline from their latest submission and the
default limits, so long-waiting ones show as overdue straight away.

Columns are added in place (no batch table copy): recreating kyc_requests on SQLite would
drop the original table and could cascade to its documents and decisions.
"""

from datetime import timedelta

from alembic import op
import sqlalchemy as sa

revision = "0010_review_sla"
down_revision = "0009_upload_quality"
branch_labels = None
depends_on = None

DEFAULT_HOURS = {"URGENT": 4, "HIGH": 8, "NORMAL": 24, "LOW": 72}
REVIEW_STATUSES = ("DOCUMENTS_SUBMITTED", "VERIFICATION_IN_PROGRESS", "PENDING_REVIEW")

requests = sa.table("kyc_requests", sa.column("id", sa.String), sa.column("status", sa.String), sa.column("priority", sa.String),
                    sa.column("status_changed_at", sa.DateTime), sa.column("review_started_at", sa.DateTime),
                    sa.column("review_due_at", sa.DateTime))
events = sa.table("audit_events", sa.column("entity_type", sa.String), sa.column("entity_id", sa.String),
                  sa.column("to_status", sa.String), sa.column("created_at", sa.DateTime))


def upgrade() -> None:
    for priority, hours in DEFAULT_HOURS.items():
        op.add_column("bank_settings", sa.Column(f"sla_{priority.lower()}_hours", sa.Integer(), nullable=False, server_default=str(hours)))
    op.add_column("kyc_requests", sa.Column("review_started_at", sa.DateTime(), nullable=True))
    op.add_column("kyc_requests", sa.Column("review_due_at", sa.DateTime(), nullable=True))

    connection = op.get_bind()
    submitted = sa.select(sa.func.max(events.c.created_at)).where(
        events.c.entity_type == "KYC_REQUEST", events.c.entity_id == requests.c.id,
        events.c.to_status == "DOCUMENTS_SUBMITTED").scalar_subquery()
    rows = connection.execute(sa.select(requests.c.id, requests.c.priority, requests.c.status_changed_at, submitted.label("submitted_at"))
                              .where(requests.c.status.in_(REVIEW_STATUSES))).all()
    for row in rows:
        started = row.submitted_at or row.status_changed_at
        connection.execute(requests.update().where(requests.c.id == row.id).values(
            review_started_at=started, review_due_at=started + timedelta(hours=DEFAULT_HOURS[row.priority])))


def downgrade() -> None:
    op.drop_column("kyc_requests", "review_due_at")
    op.drop_column("kyc_requests", "review_started_at")
    for priority in DEFAULT_HOURS:
        op.drop_column("bank_settings", f"sla_{priority.lower()}_hours")
