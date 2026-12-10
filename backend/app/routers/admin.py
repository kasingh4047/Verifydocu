"""Bank administration: settings, users, audit log, erasure requests and retention."""

from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, aliased

from app import audit as audit_log
from app.dependencies import bank_member, bank_staff, current_user, get_db, require_origin, require_roles
from app.models import AuditEvent, User
from app.security import Role
from app.services import compliance, settings, users
from app.services.common import audit, commit

router = APIRouter(tags=["administration"])
bank_admin = require_roles(Role.BANK_ADMIN)
admin_or_auditor = require_roles(Role.BANK_ADMIN, Role.AUDITOR)
BankRole = Literal["BANK_ADMIN", "KYC_EXECUTIVE", "BANK_REVIEWER", "AUDITOR"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NewUser(StrictModel):
    username: str = Field(min_length=3, max_length=150)
    role: BankRole


class UserUpdate(StrictModel):
    role: BankRole | None = None
    is_active: bool | None = None
    is_available: bool | None = None


class ErasureInput(StrictModel):
    customer_id: str = Field(min_length=1, max_length=36)
    reason: str = Field(min_length=10, max_length=500, pattern=r"\S")


class ErasureDecision(StrictModel):
    approve: bool
    note: str | None = Field(default=None, max_length=500)
    version: int = Field(ge=1)


class RetentionInput(StrictModel):
    execute: bool = False


# --- settings -------------------------------------------------------------------------

@router.get("/settings")
def read_settings(user: User = Depends(bank_member), db: Session = Depends(get_db)):
    return settings.read(db, user)


@router.put("/settings", dependencies=[Depends(require_origin)])
def update_settings(payload: settings.SettingsInput, user: User = Depends(bank_admin), db: Session = Depends(get_db)):
    return settings.update(db, user, payload)


# --- users ----------------------------------------------------------------------------

@router.get("/users")
def list_users(user: User = Depends(bank_admin), db: Session = Depends(get_db)):
    return users.list_users(db, user)


@router.post("/users", status_code=201, dependencies=[Depends(require_origin)])
def create_user(payload: NewUser, user: User = Depends(bank_admin), db: Session = Depends(get_db)):
    """Returns a one-time temporary password; the user must change it at first sign-in."""
    return users.create_user(db, user, payload.username, Role(payload.role))


@router.patch("/users/{user_id}", dependencies=[Depends(require_origin)])
def update_user(user_id: str, payload: UserUpdate, user: User = Depends(bank_admin), db: Session = Depends(get_db)):
    return users.update_user(db, user, user_id, Role(payload.role) if payload.role else None, payload.is_active,
                             payload.is_available)


@router.post("/users/{user_id}/reset-password", dependencies=[Depends(require_origin)])
def reset_password(user_id: str, user: User = Depends(bank_admin), db: Session = Depends(get_db)):
    return users.reset_password(db, user, user_id)


# --- audit log ----------------------------------------------------------------------------

def _audit_user(user: User = Depends(current_user)) -> User:
    if user.role not in (Role.BANK_ADMIN, Role.AUDITOR, Role.SUPER_ADMIN):
        raise HTTPException(status_code=403, detail="Forbidden")
    return user


def _audit_scope(user: User):
    # Bank users see their bank's events; the super admin sees platform-level events only.
    return AuditEvent.bank_id.is_(None) if user.role == Role.SUPER_ADMIN else AuditEvent.bank_id == user.bank_id


def _actor_name(event: AuditEvent, username: str | None) -> str | None:
    if username:
        return username
    return {"CUSTOMER": "Customer", "SYSTEM": "System"}.get(event.actor_type)


@router.get("/audit-events")
def audit_events(
    action: str | None = Query(default=None, max_length=40),
    entity_type: str | None = Query(default=None, max_length=20),
    entity_id: str | None = Query(default=None, max_length=36),
    actor: str | None = Query(default=None, max_length=150),
    outcome: Literal["SUCCESS", "FAILURE", "DENIED"] | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    user: User = Depends(_audit_user),
    db: Session = Depends(get_db),
):
    actor_user = aliased(User)
    query = select(AuditEvent, actor_user.username).outerjoin(actor_user, actor_user.id == AuditEvent.actor_id).where(_audit_scope(user))
    if action:
        query = query.where(AuditEvent.action == action.upper())
    if entity_type:
        query = query.where(AuditEvent.entity_type == entity_type.upper())
    if entity_id:
        query = query.where(AuditEvent.entity_id == entity_id)
    if actor:
        query = query.where(or_(actor_user.username.contains(actor.lower(), autoescape=True), AuditEvent.actor_type == actor.upper()))
    if outcome:
        query = query.where(AuditEvent.outcome == outcome)
    if date_from:
        query = query.where(func.date(AuditEvent.created_at) >= date_from.isoformat())
    if date_to:
        query = query.where(func.date(AuditEvent.created_at) <= date_to.isoformat())
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.execute(query.order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc()).offset((page - 1) * page_size).limit(page_size)).all()
    actions = sorted(db.scalars(select(AuditEvent.action).where(_audit_scope(user)).distinct()))
    return {"total": total, "page": page, "page_size": page_size, "actions": actions, "items": [{
        "id": event.id, "created_at": event.created_at, "action": event.action, "outcome": event.outcome,
        "actor_type": event.actor_type, "actor_name": _actor_name(event, username),
        "entity_type": event.entity_type, "entity_id": event.entity_id, "from_status": event.from_status, "to_status": event.to_status,
        "details": event.details, "ip_address": event.ip_address, "signed": event.integrity_mac is not None,
    } for event, username in rows]}


@router.post("/audit-events/verify", dependencies=[Depends(require_origin)])
def verify_audit(user: User = Depends(_audit_user), db: Session = Depends(get_db)):
    """Recompute every event signature in scope. Records that the verification ran."""
    report = audit_log.verify(db, None if user.role == Role.SUPER_ADMIN else user.bank_id)
    audit(db, user, "AUDIT_INTEGRITY_VERIFIED", "AUDIT_LOG", user.bank_id or "platform",
          details={key: report[key] for key in ("verified", "unsigned_legacy", "invalid")})
    commit(db)
    return report


# --- erasure and retention --------------------------------------------------------------

@router.get("/compliance/erasure-requests")
def list_erasures(user: User = Depends(admin_or_auditor), db: Session = Depends(get_db)):
    return compliance.list_deletions(db, user)


@router.post("/compliance/erasure-requests", status_code=201, dependencies=[Depends(require_origin)])
def request_erasure(payload: ErasureInput, user: User = Depends(bank_staff), db: Session = Depends(get_db)):
    return compliance.request_deletion(db, user, payload.customer_id, payload.reason.strip())


@router.post("/compliance/erasure-requests/{deletion_id}/decision", dependencies=[Depends(require_origin)])
def decide_erasure(deletion_id: str, payload: ErasureDecision, request: Request, user: User = Depends(bank_admin), db: Session = Depends(get_db)):
    return compliance.decide_deletion(db, request.app.state.document_store, user, deletion_id, payload.approve, payload.note, payload.version)


@router.post("/compliance/retention-run", dependencies=[Depends(require_origin)])
def retention_run(payload: RetentionInput, request: Request, user: User = Depends(bank_admin), db: Session = Depends(get_db)):
    """Preview (execute=false) or apply the bank's retention settings."""
    return compliance.retention_run(db, request.app.state.document_store, user.bank_id, execute=payload.execute, actor=user)
