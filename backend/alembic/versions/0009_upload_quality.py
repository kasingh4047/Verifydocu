"""Upload quality gate: store the quality assessment made when a document is uploaded.

Additive and backward compatible: three nullable columns on document_versions.
NULL means "not assessed" (versions uploaded before this revision); those are assessed
when the customer next submits.
"""

from alembic import op
import sqlalchemy as sa

revision = "0009_upload_quality"
down_revision = "0008_operations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("document_versions") as batch:
        batch.add_column(sa.Column("quality_status", sa.String(10), nullable=True))
        batch.add_column(sa.Column("quality_issues", sa.JSON(), nullable=True))
        batch.add_column(sa.Column("quality_checked_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("document_versions") as batch:
        batch.drop_column("quality_checked_at")
        batch.drop_column("quality_issues")
        batch.drop_column("quality_status")
