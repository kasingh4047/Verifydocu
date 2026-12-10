"""Bank user administration and platform bank provisioning.

Temporary passwords are generated server-side, returned exactly once, and must be
changed at first sign-in. Role changes, deactivation and resets revoke the user's
sessions so new permissions apply immediately. A bank always keeps at least one
active administrator, and administrators cannot demote or deactivate themselves.
"""

import secrets

from fastapi import HTTPException
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import AuthSession, Bank, User
from app.security import BANK_ROLES, Role, hash_password, normalize_username
from app.services.assignment import open_assignments
from app.services.common import audit


def temporary_password() -> str:
    return secrets.token_urlsafe(15)  # ~120 bits, satisfies the 12-character minimum


def user_output(user: User, open_count: int = 0) -> dict:
    return {"id": user.id, "username": user.username, "role": user.role, "is_active": user.is_active, "is_available": user.is_available,
            "must_change_password": user.must_change_password, "created_at": user.created_at, "open_assignments": open_count}


def list_users(db: Session, admin: User) -> list[dict]:
    open_counts = open_assignments(db, admin.bank_id)
    users = db.scalars(select(User).where(User.bank_id == admin.bank_id).order_by(User.username)).all()
    return [user_output(user, open_counts.get(user.id, 0)) for user in users]


def _find(db: Session, admin: User, user_id: str) -> User:
    user = db.scalar(select(User).where(User.id == user_id, User.bank_id == admin.bank_id))
    if user is None:
        raise HTTPException(status_code=404, detail="User not found")
    return user


def _commit_unique(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="That username is already taken") from exc


def _create(db: Session, actor: User, bank_id: str, username: str, role: Role) -> tuple[User, str]:
    try:
        username = normalize_username(username)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if role not in BANK_ROLES:
        raise HTTPException(status_code=422, detail="Choose a bank role")
    password = temporary_password()
    user = User(username=username, password_hash=hash_password(password), role=role.value, bank_id=bank_id,
                is_active=True, must_change_password=True)
    db.add(user)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="That username is already taken") from exc
    audit(db, actor, "USER_CREATED", "USER", user.id, bank_id=bank_id, details={"role": role.value})
    return user, password


def create_user(db: Session, admin: User, username: str, role: Role) -> dict:
    user, password = _create(db, admin, admin.bank_id, username, role)
    _commit_unique(db)
    return {"user": user_output(user), "temporary_password": password}


def _active_admins(db: Session, bank_id: str) -> int:
    return db.scalar(select(func.count()).where(User.bank_id == bank_id, User.role == Role.BANK_ADMIN, User.is_active.is_(True)))


def _revoke_sessions(db: Session, user: User) -> None:
    db.execute(delete(AuthSession).where(AuthSession.user_id == user.id))


def update_user(db: Session, admin: User, user_id: str, role: Role | None, is_active: bool | None,
                is_available: bool | None = None) -> dict:
    user = _find(db, admin, user_id)
    if user.id == admin.id and ((role and role != Role(user.role)) or is_active is False):
        raise HTTPException(status_code=409, detail="You cannot change your own role or deactivate your own account")
    removes_admin = user.role == Role.BANK_ADMIN and user.is_active and ((role and role != Role.BANK_ADMIN) or is_active is False)
    if removes_admin and _active_admins(db, admin.bank_id) <= 1:
        raise HTTPException(status_code=409, detail="The bank must keep at least one active administrator")
    if role and role != Role(user.role):
        if role not in BANK_ROLES:
            raise HTTPException(status_code=422, detail="Choose a bank role")
        audit(db, admin, "ROLE_CHANGED", "USER", user.id, details={"from": user.role, "to": role.value})
        user.role = role.value
        _revoke_sessions(db, user)
    if is_active is not None and is_active != user.is_active:
        user.is_active = is_active
        audit(db, admin, "USER_REACTIVATED" if is_active else "USER_DEACTIVATED", "USER", user.id)
        if not is_active:
            _revoke_sessions(db, user)
    if is_available is not None:
        change_availability(db, admin, user, is_available)
    db.commit()
    return user_output(user)


def change_availability(db: Session, actor: User, user: User, is_available: bool) -> None:
    """Whether automatic assignment may give this reviewer new requests (caller commits)."""
    if user.role != Role.BANK_REVIEWER:
        raise HTTPException(status_code=409, detail="Only reviewers can be set as available or away")
    if user.is_available != is_available:
        user.is_available = is_available
        audit(db, actor, "REVIEWER_AVAILABLE" if is_available else "REVIEWER_AWAY", "USER", user.id)


def reset_password(db: Session, admin: User, user_id: str) -> dict:
    user = _find(db, admin, user_id)
    if user.id == admin.id:
        raise HTTPException(status_code=409, detail="Use the change-password option for your own account")
    password = temporary_password()
    user.password_hash = hash_password(password)
    user.must_change_password = True
    _revoke_sessions(db, user)
    audit(db, admin, "PASSWORD_RESET", "USER", user.id)
    db.commit()
    return {"user": user_output(user), "temporary_password": password}


# --- platform (super admin) ---------------------------------------------------------

def create_bank(db: Session, actor: User, name: str) -> dict:
    name = " ".join(name.split())
    if not 1 <= len(name) <= 150:
        raise HTTPException(status_code=422, detail="Bank name must be 1-150 characters")
    bank = Bank(name=name)
    db.add(bank)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="A bank with this name already exists") from exc
    # Platform-level event: the super admin has no bank of their own.
    audit(db, actor, "BANK_CREATED", "BANK", bank.id, bank_id=None, details={"name": name})
    db.commit()
    return {"id": bank.id, "name": bank.name}


def create_bank_admin(db: Session, actor: User, bank_id: str, username: str) -> dict:
    if db.get(Bank, bank_id) is None:
        raise HTTPException(status_code=404, detail="Bank not found")
    user, password = _create(db, actor, bank_id, username, Role.BANK_ADMIN)
    _commit_unique(db)
    return {"user": user_output(user), "temporary_password": password}


def list_banks(db: Session) -> list[dict]:
    counts = dict(db.execute(select(User.bank_id, func.count()).where(User.bank_id.is_not(None), User.is_active.is_(True)).group_by(User.bank_id)).all())
    return [{"id": bank.id, "name": bank.name, "active_users": counts.get(bank.id, 0)} for bank in db.scalars(select(Bank).order_by(Bank.name))]
