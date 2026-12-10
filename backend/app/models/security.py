from uuid import uuid4

from datetime import datetime, timezone

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.vocabulary import BANK_ROLE_VALUES, UNSCOPED_ROLE_VALUES, sql_in


def new_id() -> str:
    return str(uuid4())


class Bank(Base):
    __tablename__ = "banks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(150), unique=True, nullable=False)


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint(
            f"role IN ({sql_in(BANK_ROLE_VALUES + UNSCOPED_ROLE_VALUES)})",
            name="ck_users_role",
        ),
        CheckConstraint(
            f"(role IN ({sql_in(BANK_ROLE_VALUES)}) AND bank_id IS NOT NULL) OR "
            f"(role IN ({sql_in(UNSCOPED_ROLE_VALUES)}) AND bank_id IS NULL)",
            name="ck_users_role_bank",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    username: Mapped[str] = mapped_column(String(150), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(256), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    bank_id: Mapped[str | None] = mapped_column(ForeignKey("banks.id"), nullable=True, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # Set after an administrator creates the account or resets its password.
    must_change_password: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Reviewers only: while False, automatic assignment gives this reviewer no new requests.
    is_available: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None))


class AuthSession(Base):
    __tablename__ = "auth_sessions"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    expires_at: Mapped[int] = mapped_column(Integer, nullable=False)
