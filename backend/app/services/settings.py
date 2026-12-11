"""Per-bank compliance and verification settings."""

from dataclasses import replace

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy.orm import Session

from app.models import BankSettings, User
from app.services.common import audit, check_version, commit
from app.verification.rules import DEFAULT_RULES, Rules

DOWNLOAD_ROLES = ("BANK_ADMIN", "KYC_EXECUTIVE", "BANK_REVIEWER")
EXPORT_ROLES = ("BANK_ADMIN", "KYC_EXECUTIVE", "BANK_REVIEWER", "AUDITOR")
# Checks a bank may make mandatory for approval (failures need a documented override).
MANDATORY_CANDIDATES = {
    "validation.id_format": "ID number format and checksum",
    "validation.expiry": "Document not expired",
    "validation.date_of_birth": "Date of birth plausible",
    "matching.name_declared": "Name matches customer-declared",
    "matching.name_bank": "Name matches bank record",
    "matching.dob_declared": "Date of birth matches customer-declared",
    "matching.dob_bank": "Date of birth matches bank record",
    "duplicates.identity": "No duplicate ID number",
    "duplicates.file": "No duplicate file",
    "extraction.document_type": "Document type confirmed",
    "quality.sharpness": "Image not blurred",
    "quality.resolution": "Sufficient resolution",
}
FIELDS = ("document_retention_days", "kyc_data_retention_days", "audit_retention_days", "incomplete_request_expiry_days",
          "document_download_roles", "export_roles", "mask_pii_in_exports", "mandatory_checks", "allow_override", "auto_assign_reviewers",
          "name_match_pass", "name_match_warn", "expiry_warning_days", "address_proof_max_age_days",
          "sla_urgent_hours", "sla_high_hours", "sla_normal_hours", "sla_low_hours",
          "rekyc_high_years", "rekyc_medium_years", "rekyc_low_years", "rekyc_due_soon_days")


class SettingsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    document_retention_days: int = Field(ge=30, le=3650)
    kyc_data_retention_days: int = Field(ge=30, le=3650)
    audit_retention_days: int = Field(ge=365, le=3650)
    incomplete_request_expiry_days: int = Field(ge=7, le=365)
    document_download_roles: list[str]
    export_roles: list[str]
    mask_pii_in_exports: bool
    mandatory_checks: list[str]
    allow_override: bool
    auto_assign_reviewers: bool
    name_match_pass: float = Field(ge=0.5, le=1.0)
    name_match_warn: float = Field(ge=0.3, le=1.0)
    expiry_warning_days: int = Field(ge=0, le=365)
    address_proof_max_age_days: int = Field(ge=30, le=730)
    # Review time limits in elapsed hours (up to 30 days).
    sla_urgent_hours: int = Field(ge=1, le=720)
    sla_high_hours: int = Field(ge=1, le=720)
    sla_normal_hours: int = Field(ge=1, le=720)
    sla_low_hours: int = Field(ge=1, le=720)
    # Periodic re-KYC: years between verifications, and days before the due date to list a customer.
    rekyc_high_years: int = Field(ge=1, le=10)
    rekyc_medium_years: int = Field(ge=1, le=10)
    rekyc_low_years: int = Field(ge=1, le=10)
    rekyc_due_soon_days: int = Field(ge=1, le=365)
    version: int = Field(ge=1)

    @field_validator("document_download_roles")
    @classmethod
    def valid_download_roles(cls, value):
        if not set(value) <= set(DOWNLOAD_ROLES):
            raise ValueError("Unknown role")
        return sorted(set(value))

    @field_validator("export_roles")
    @classmethod
    def valid_export_roles(cls, value):
        if not set(value) <= set(EXPORT_ROLES):
            raise ValueError("Unknown role")
        return sorted(set(value))

    @field_validator("mandatory_checks")
    @classmethod
    def valid_checks(cls, value):
        if not set(value) <= set(MANDATORY_CANDIDATES):
            raise ValueError("Unknown check")
        return sorted(set(value))

    @model_validator(mode="after")
    def thresholds_ordered(self):
        if self.name_match_warn > self.name_match_pass:
            raise ValueError("The warning threshold cannot exceed the pass threshold")
        return self

    @model_validator(mode="after")
    def sla_ordered(self):
        if not self.sla_urgent_hours <= self.sla_high_hours <= self.sla_normal_hours <= self.sla_low_hours:
            raise ValueError("A higher priority cannot have a longer review time limit than a lower one")
        return self

    @model_validator(mode="after")
    def rekyc_ordered(self):
        if not self.rekyc_high_years <= self.rekyc_medium_years <= self.rekyc_low_years:
            raise ValueError("A higher-risk customer cannot have a longer re-KYC period than a lower-risk one")
        return self


def get_or_create(db: Session, bank_id: str) -> BankSettings:
    settings = db.get(BankSettings, bank_id)
    if settings is None:
        settings = BankSettings(bank_id=bank_id)
        db.add(settings)
        db.flush()
    return settings


def output(settings: BankSettings) -> dict:
    return {**{name: getattr(settings, name) for name in FIELDS}, "version": settings.version, "updated_at": settings.updated_at,
            "mandatory_check_options": MANDATORY_CANDIDATES, "download_role_options": DOWNLOAD_ROLES, "export_role_options": EXPORT_ROLES}


def read(db: Session, user: User) -> dict:
    settings = get_or_create(db, user.bank_id)
    db.commit()
    return output(settings)


def update(db: Session, user: User, payload: SettingsInput) -> dict:
    settings = get_or_create(db, user.bank_id)
    check_version(settings.version, payload.version)
    changes = {}
    for name in FIELDS:
        new = getattr(payload, name)
        old = getattr(settings, name)
        if (sorted(old) if isinstance(old, list) else old) != new:
            changes[name] = {"from": old, "to": new}
            setattr(settings, name, new)
    if not changes:
        raise HTTPException(status_code=409, detail="No changes to save")
    settings.updated_by = user.id
    if any(name.startswith("rekyc_") and name.endswith("_years") for name in changes):
        from app.services.rekyc import reschedule_bank
        db.flush()
        reschedule_bank(db, settings)
    # Settings contain no personal data, so old and new values are recorded for accountability.
    audit(db, user, "SETTINGS_UPDATED", "BANK", user.bank_id, details={"changes": changes})
    commit(db)
    return output(settings)


def rules_for(db: Session, bank_id: str) -> Rules:
    settings = db.get(BankSettings, bank_id)
    if settings is None:
        return DEFAULT_RULES
    return replace(DEFAULT_RULES, name_match_pass=settings.name_match_pass, name_match_warn=settings.name_match_warn,
                   expiry_warning_days=settings.expiry_warning_days, address_proof_max_age_days=settings.address_proof_max_age_days)


def download_roles(db: Session, bank_id: str) -> list[str]:
    settings = db.get(BankSettings, bank_id)
    return settings.document_download_roles if settings else ["BANK_ADMIN", "BANK_REVIEWER"]
