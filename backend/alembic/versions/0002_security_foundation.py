"""Add minimal security accounts, banks, and revocable sessions."""

from alembic import op
import sqlalchemy as sa

revision = "0002_security"
down_revision = "0001_foundation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "banks",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(150), nullable=False, unique=True),
    )
    op.create_table(
        "users",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("username", sa.String(150), nullable=False, unique=True),
        sa.Column("password_hash", sa.String(256), nullable=False),
        sa.Column("role", sa.String(20), nullable=False),
        sa.Column("bank_id", sa.String(36), sa.ForeignKey("banks.id"), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.CheckConstraint(
            "role IN ('SUPER_ADMIN', 'BANK_ADMIN', 'BANK_REVIEWER', 'CUSTOMER')",
            name="ck_users_role",
        ),
        sa.CheckConstraint(
            "(role IN ('BANK_ADMIN', 'BANK_REVIEWER') AND bank_id IS NOT NULL) OR "
            "(role IN ('SUPER_ADMIN', 'CUSTOMER') AND bank_id IS NULL)",
            name="ck_users_role_bank",
        ),
    )
    op.create_table(
        "auth_sessions",
        sa.Column("token_hash", sa.String(64), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("expires_at", sa.Integer(), nullable=False),
    )
    op.create_index("ix_auth_sessions_user_id", "auth_sessions", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_auth_sessions_user_id", table_name="auth_sessions")
    op.drop_table("auth_sessions")
    op.drop_table("users")
    op.drop_table("banks")
