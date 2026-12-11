"""Periodic re-KYC: customer risk level, last approval, next due date, and the bank's intervals.

Additive, with columns added in place (no batch table copy), as in 0010. Customers who already
have an approved request get their due date from the latest approval, using the starting risk
level (Medium) and the default interval.
"""

from alembic import op
import sqlalchemy as sa

revision = "0012_periodic_rekyc"
down_revision = "0011_auto_assignment"
branch_labels = None
depends_on = None

DEFAULTS = {"rekyc_high_years": 2, "rekyc_medium_years": 8, "rekyc_low_years": 10, "rekyc_due_soon_days": 60}

requests = sa.table("kyc_requests", sa.column("customer_id", sa.String), sa.column("status", sa.String), sa.column("status_changed_at", sa.DateTime))
customers = sa.table("customers", sa.column("id", sa.String), sa.column("last_kyc_at", sa.DateTime), sa.column("next_kyc_due", sa.Date))


def upgrade() -> None:
    for name, value in DEFAULTS.items():
        op.add_column("bank_settings", sa.Column(name, sa.Integer(), nullable=False, server_default=str(value)))
    op.add_column("customers", sa.Column("risk_level", sa.String(10), nullable=False, server_default="MEDIUM"))
    op.add_column("customers", sa.Column("last_kyc_at", sa.DateTime(), nullable=True))
    op.add_column("customers", sa.Column("next_kyc_due", sa.Date(), nullable=True))
    op.create_index("ix_customers_bank_kyc_due", "customers", ["bank_id", "next_kyc_due"])

    connection = op.get_bind()
    approvals = connection.execute(sa.select(requests.c.customer_id, sa.func.max(requests.c.status_changed_at).label("approved_at"))
                                   .where(requests.c.status == "APPROVED").group_by(requests.c.customer_id)).all()
    for row in approvals:
        day, year = row.approved_at.date(), row.approved_at.year + DEFAULTS["rekyc_medium_years"]
        try:
            due = day.replace(year=year)
        except ValueError:  # 29 February in a year without one
            due = day.replace(year=year, day=28)
        connection.execute(customers.update().where(customers.c.id == row.customer_id).values(last_kyc_at=row.approved_at, next_kyc_due=due))


def downgrade() -> None:
    op.drop_index("ix_customers_bank_kyc_due", table_name="customers")
    for name in ("next_kyc_due", "last_kyc_at", "risk_level"):
        op.drop_column("customers", name)
    for name in DEFAULTS:
        op.drop_column("bank_settings", name)
