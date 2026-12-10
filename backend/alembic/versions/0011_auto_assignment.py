"""Automatic reviewer assignment: a bank setting and a reviewer availability flag.

Additive: two boolean columns that default to on / available. Columns are added in place
(no batch table copy), as in 0010.
"""

from alembic import op
import sqlalchemy as sa

revision = "0011_auto_assignment"
down_revision = "0010_review_sla"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("bank_settings", sa.Column("auto_assign_reviewers", sa.Boolean(), nullable=False, server_default=sa.true()))
    op.add_column("users", sa.Column("is_available", sa.Boolean(), nullable=False, server_default=sa.true()))


def downgrade() -> None:
    op.drop_column("users", "is_available")
    op.drop_column("bank_settings", "auto_assign_reviewers")
