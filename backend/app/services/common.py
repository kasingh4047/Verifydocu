from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.models import AuditEvent, User


def audit(db: Session, user: User | None, action: str, entity_type: str, entity_id: str, from_status=None, to_status=None,
          from_reviewer_id=None, to_reviewer_id=None, *, details: dict | None = None, actor_type: str = "USER",
          bank_id: str | None = None, outcome: str = "SUCCESS"):
    """Record an audit event in the caller's transaction.

    ``details`` must contain only non-sensitive context: never passwords, tokens,
    document contents or customer personal data.
    """
    db.add(AuditEvent(
        actor_id=user.id if user else None,
        actor_type=actor_type,
        bank_id=bank_id or (user.bank_id if user else None),
        details=details,
        outcome=outcome,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        from_status=from_status,
        to_status=to_status,
        from_reviewer_id=from_reviewer_id,
        to_reviewer_id=to_reviewer_id,
    ))


def _raise_conflict(db: Session, exc: IntegrityError) -> None:
    db.rollback()
    if "customers.bank_id, customers.mobile" in str(exc.orig) or "uq_customers_bank_mobile" in str(exc.orig):
        raise HTTPException(status_code=409, detail="A customer with this mobile number already exists in this bank") from exc
    raise exc


def flush(db: Session) -> None:
    """Flush pending rows, mapping known constraint violations to API conflicts."""
    try:
        db.flush()
    except StaleDataError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="This record changed; reload and try again") from exc
    except IntegrityError as exc:
        _raise_conflict(db, exc)


def commit(db: Session) -> None:
    try:
        db.commit()
    except StaleDataError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="This record changed; reload and try again") from exc
    except IntegrityError as exc:
        _raise_conflict(db, exc)


def check_version(actual: int, expected: int) -> None:
    if actual != expected:
        raise HTTPException(status_code=409, detail="This record changed; reload and try again")
