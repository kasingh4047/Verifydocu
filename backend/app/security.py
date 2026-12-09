import base64
import hashlib
import hmac
import logging
import re
import secrets
from enum import StrEnum


logger = logging.getLogger(__name__)
USERNAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]{2,149}$")
SCRYPT_N = 32768
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_MAXMEM = 64 * 1024 * 1024


class Role(StrEnum):
    SUPER_ADMIN = "SUPER_ADMIN"
    BANK_ADMIN = "BANK_ADMIN"
    KYC_EXECUTIVE = "KYC_EXECUTIVE"
    BANK_REVIEWER = "BANK_REVIEWER"
    AUDITOR = "AUDITOR"
    CUSTOMER = "CUSTOMER"


# Roles that belong to exactly one bank. Every bank-scoped query uses the user's bank_id.
BANK_ROLES = frozenset({Role.BANK_ADMIN, Role.KYC_EXECUTIVE, Role.BANK_REVIEWER, Role.AUDITOR})
# Operational staff who manage customers, create requests and issue onboarding links.
STAFF_ROLES = frozenset({Role.BANK_ADMIN, Role.KYC_EXECUTIVE})


class Permission(StrEnum):
    PLATFORM_MANAGE = "platform:manage"
    BANK_USERS_MANAGE = "bank:users:manage"
    REQUEST_CREATE = "request:create"
    REQUEST_VIEW = "request:view"
    REVIEW = "request:review"
    DECIDE = "request:decide"
    CONSENT = "request:consent"
    DOCUMENT_UPLOAD = "document:upload"
    AUDIT_VIEW = "audit:view"
    DOCUMENT_VIEW = "document:view"
    DOCUMENT_DOWNLOAD = "document:download"
    DOCUMENT_DECIDE = "document:decide"


ROLE_PERMISSIONS = {
    Role.SUPER_ADMIN: frozenset({Permission.PLATFORM_MANAGE}),
    Role.BANK_ADMIN: frozenset({Permission.BANK_USERS_MANAGE, Permission.REQUEST_CREATE, Permission.REQUEST_VIEW,
                                Permission.DOCUMENT_VIEW, Permission.DOCUMENT_DOWNLOAD}),
    Role.KYC_EXECUTIVE: frozenset({Permission.REQUEST_CREATE, Permission.REQUEST_VIEW, Permission.DOCUMENT_VIEW}),
    Role.BANK_REVIEWER: frozenset({Permission.REQUEST_VIEW, Permission.REVIEW, Permission.DECIDE,
                                   Permission.DOCUMENT_VIEW, Permission.DOCUMENT_DOWNLOAD, Permission.DOCUMENT_DECIDE}),
    Role.AUDITOR: frozenset({Permission.REQUEST_VIEW, Permission.AUDIT_VIEW}),
    Role.CUSTOMER: frozenset({Permission.REQUEST_VIEW, Permission.CONSENT, Permission.DOCUMENT_UPLOAD}),
}


def normalize_username(username: str) -> str:
    value = username.strip().lower()
    if not USERNAME_PATTERN.fullmatch(value):
        raise ValueError("Username must be 3-150 ASCII letters, digits, dots, underscores or hyphens")
    return value


def validate_password(password: str) -> None:
    if len(password) < 12 or len(password.encode("utf-8")) > 1024:
        raise ValueError("Password must be at least 12 characters and at most 1024 UTF-8 bytes")


def _derive_password(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=SCRYPT_N,
        r=SCRYPT_R,
        p=SCRYPT_P,
        maxmem=SCRYPT_MAXMEM,
        dklen=32,
    )


def hash_password(password: str) -> str:
    validate_password(password)
    salt = secrets.token_bytes(16)
    digest = _derive_password(password, salt)
    return f"scrypt${base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"


def verify_password(password: str, stored_hash: str | None) -> bool:
    salt = bytes(16)
    expected = bytes(32)
    valid = False
    if stored_hash is not None:
        try:
            algorithm, encoded_salt, encoded_digest = stored_hash.split("$")
            salt = base64.b64decode(encoded_salt, validate=True)
            expected = base64.b64decode(encoded_digest, validate=True)
            if algorithm != "scrypt" or len(salt) != 16 or len(expected) != 32:
                raise ValueError("Unsupported password hash")
            valid = True
        except (ValueError, TypeError):
            logger.error("An account has an invalid password hash")
            salt, expected = bytes(16), bytes(32)
    actual = _derive_password(password, salt)
    return hmac.compare_digest(actual, expected) and valid


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def can_access_request(user, permission: Permission, bank_id: str, customer_id: str, assigned_reviewer_id: str | None = None) -> bool:
    role = Role(user.role)
    request_permissions = {
        Permission.REQUEST_VIEW,
        Permission.REVIEW,
        Permission.DECIDE,
        Permission.CONSENT,
        Permission.DOCUMENT_UPLOAD,
    }
    if permission not in request_permissions or permission not in ROLE_PERMISSIONS[role] or role == Role.SUPER_ADMIN:
        return False
    if role == Role.CUSTOMER:
        return user.id == customer_id
    if role == Role.BANK_REVIEWER:
        return user.bank_id == bank_id and user.id == assigned_reviewer_id
    return user.bank_id == bank_id
