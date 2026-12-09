"""Tamper-evident audit events.

Every AuditEvent is signed on insert with an HMAC over its fields (key derived from
the storage key, never stored in the database). ``verify`` recomputes the MACs, so
any edit made outside the application (for example directly in the database) is
detected. Database triggers additionally refuse UPDATE and out-of-retention DELETE.

The client IP of the HTTP request is attached automatically via a context variable.
"""

import hashlib
import hmac
import json
from contextvars import ContextVar
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import event, select
from sqlalchemy.orm import Session

from app.models import AuditEvent

client_ip: ContextVar[str | None] = ContextVar("client_ip", default=None)
_key: bytes | None = None

SIGNED_FIELDS = ("id", "actor_id", "actor_type", "bank_id", "action", "entity_type", "entity_id", "from_status", "to_status",
                 "from_reviewer_id", "to_reviewer_id", "details", "outcome", "ip_address", "created_at")


def configure(key: bytes) -> None:
    global _key
    _key = key


def _canonical(record: AuditEvent) -> bytes:
    values = {}
    for name in SIGNED_FIELDS:
        value = getattr(record, name)
        values[name] = value.isoformat(timespec="microseconds") if isinstance(value, datetime) else value
    return json.dumps(values, sort_keys=True, separators=(",", ":"), default=str).encode()


def compute_mac(record: AuditEvent, key: bytes | None = None) -> str:
    return hmac.new(key or _key, _canonical(record), hashlib.sha256).hexdigest()


@event.listens_for(AuditEvent, "before_insert")
def _sign(_mapper, _connection, target: AuditEvent) -> None:
    # Column defaults are applied later than this hook, so set the signed values explicitly.
    target.id = target.id or str(uuid4())
    target.created_at = target.created_at or datetime.now(timezone.utc).replace(tzinfo=None)
    target.outcome = target.outcome or "SUCCESS"
    if target.ip_address is None:
        target.ip_address = client_ip.get()
    if _key is not None:
        target.integrity_mac = compute_mac(target)


@event.listens_for(AuditEvent, "before_update")
def _refuse_update(_mapper, _connection, _target) -> None:
    raise PermissionError("Audit events are immutable")


def verify(db: Session, bank_id: str | None) -> dict:
    """Recompute signatures for a bank's events (or platform events when bank_id is None)."""
    query = select(AuditEvent).where(AuditEvent.bank_id == bank_id if bank_id else AuditEvent.bank_id.is_(None))
    verified, unsigned, invalid = 0, 0, []
    for record in db.scalars(query.execution_options(yield_per=500)):
        if record.integrity_mac is None:
            unsigned += 1
        elif hmac.compare_digest(record.integrity_mac, compute_mac(record)):
            verified += 1
        else:
            invalid.append(record.id)
    return {"verified": verified, "unsigned_legacy": unsigned, "invalid": len(invalid), "invalid_event_ids": invalid[:50],
            "checked_at": datetime.now(timezone.utc).replace(tzinfo=None)}
