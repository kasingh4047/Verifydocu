"""Stored vocabularies and identifier formats shared by models, migrations and services.

Keep these in one place so database CHECK constraints, Pydantic enums and the
workflow engine cannot drift apart.
"""

import secrets
from datetime import datetime, timezone

# Crockford base32 without ambiguous characters (I, L, O, U).
REFERENCE_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"

REQUEST_STATUSES = (
    "DRAFT",
    "INITIATED",
    "AWAITING_DOCUMENTS",
    "DOCUMENTS_SUBMITTED",
    "VERIFICATION_IN_PROGRESS",
    "PENDING_REVIEW",
    "CORRECTION_REQUIRED",
    "APPROVED",
    "REJECTED",
    "CANCELLED",
)
REQUEST_PRIORITIES = ("LOW", "NORMAL", "HIGH", "URGENT")
# Default review time limits (elapsed hours from submission); each bank can change them in its settings.
DEFAULT_SLA_HOURS = {"URGENT": 4, "HIGH": 8, "NORMAL": 24, "LOW": 72}
BANK_ROLE_VALUES = ("BANK_ADMIN", "KYC_EXECUTIVE", "BANK_REVIEWER", "AUDITOR")
UNSCOPED_ROLE_VALUES = ("SUPER_ADMIN", "CUSTOMER")
AUDIT_ACTOR_TYPES = ("USER", "CUSTOMER", "SYSTEM")
DOCUMENT_CATEGORIES = ("PAN_CARD", "AADHAAR_CARD", "PASSPORT", "DRIVING_LICENCE", "VOTER_ID", "ADDRESS_PROOF")
DOCUMENT_STATUSES = (
    "UPLOADED", "PROCESSING", "PROCESSED", "VERIFICATION_FAILED", "PENDING_REVIEW",
    "ACCEPTED", "REJECTED", "RESUBMISSION_REQUIRED",
)
JOB_STATUSES = ("QUEUED", "RUNNING", "COMPLETED", "FAILED")
CHECK_STATUSES = ("PASSED", "FAILED", "WARNING", "MANUAL_REVIEW", "NOT_APPLICABLE")


def sql_in(values) -> str:
    return ", ".join(f"'{value}'" for value in values)


def _random_code(length: int) -> str:
    return "".join(secrets.choice(REFERENCE_ALPHABET) for _ in range(length))


def new_customer_reference() -> str:
    return f"CUS-{_random_code(8)}"


def new_request_reference(now: datetime | None = None) -> str:
    stamp = (now or datetime.now(timezone.utc)).strftime("%y%m%d")
    return f"KYC-{stamp}-{_random_code(6)}"
