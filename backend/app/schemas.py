import re
from datetime import date, datetime
from enum import StrEnum
from typing import Literal

from email_validator import EmailNotValidError, validate_email
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.vocabulary import REQUEST_PRIORITIES, REQUEST_STATUSES


class CustomerStatus(StrEnum):
    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"


class RiskLevel(StrEnum):
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


RequestStatus = StrEnum("RequestStatus", {value: value for value in REQUEST_STATUSES})
RequestPriority = StrEnum("RequestPriority", {value: value for value in REQUEST_PRIORITIES})


class DocumentCategory(StrEnum):
    PAN_CARD = "PAN_CARD"
    AADHAAR_CARD = "AADHAAR_CARD"
    PASSPORT = "PASSPORT"
    DRIVING_LICENCE = "DRIVING_LICENCE"
    VOTER_ID = "VOTER_ID"
    ADDRESS_PROOF = "ADDRESS_PROOF"


class SortOrder(StrEnum):
    ASC = "asc"
    DESC = "desc"


def normalize_mobile(value: str) -> str:
    stripped = re.sub(r"[\s()\-]", "", value)
    if not re.fullmatch(r"(?:\+91)?[6-9][0-9]{9}", stripped):
        raise ValueError("Enter a valid Indian 10-digit mobile number, optionally prefixed with +91")
    return "+91" + stripped.removeprefix("+91")


def normalize_email(value: str | None) -> str | None:
    if value is None or not value.strip():
        return None
    try:
        return validate_email(value.strip(), check_deliverability=False, allow_smtputf8=False).normalized.casefold()
    except EmailNotValidError as exc:
        raise ValueError("Enter a valid email address") from exc


def clean_name(value: str) -> str:
    value = " ".join(value.split())
    if not value:
        raise ValueError("Full name is required")
    return value


def clean_optional_text(value: str | None) -> str | None:
    return value.strip() or None if value is not None else None


def check_past_date(value: date | None) -> date | None:
    if value and value > date.today():
        raise ValueError("Date of birth cannot be in the future")
    if value and value.year < 1900:
        raise ValueError("Enter a valid date of birth")
    return value


def unique_documents(value):
    if len(set(value)) != len(value):
        raise ValueError("Document categories must be unique")
    return value


class InputModel(BaseModel):
    model_config = ConfigDict(extra="forbid", use_enum_values=True)


# --- customers ---------------------------------------------------------------

class CustomerInput(InputModel):
    full_name: str = Field(min_length=1, max_length=150)
    email: str | None = Field(default=None, max_length=254)
    mobile: str = Field(min_length=1, max_length=30)
    date_of_birth: date | None = None
    address: str | None = Field(default=None, max_length=500)
    status: CustomerStatus = CustomerStatus.ACTIVE

    _name = field_validator("full_name")(classmethod(lambda cls, value: clean_name(value)))
    _mobile = field_validator("mobile")(classmethod(lambda cls, value: normalize_mobile(value)))
    _email = field_validator("email")(classmethod(lambda cls, value: normalize_email(value)))
    _dob = field_validator("date_of_birth")(classmethod(lambda cls, value: check_past_date(value)))
    _address = field_validator("address")(classmethod(lambda cls, value: clean_optional_text(value)))


class CustomerUpdate(CustomerInput):
    version: int = Field(ge=1)


class CustomerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    reference: str
    full_name: str
    email: str | None
    mobile: str
    date_of_birth: date | None
    address: str | None
    status: CustomerStatus
    created_at: datetime
    updated_at: datetime
    version: int
    # Status of the customer's most recent KYC request (None when they have none).
    kyc_status: RequestStatus | None = None
    request_count: int = 0
    risk_level: RiskLevel
    last_kyc_at: datetime | None
    next_kyc_due: date | None
    # CURRENT, DUE_SOON or OVERDUE. Filled for a single customer and in the re-KYC list.
    rekyc_status: str | None = None


class CustomerPage(BaseModel):
    items: list[CustomerOut]
    total: int
    page: int
    page_size: int


class RiskInput(InputModel):
    risk_level: RiskLevel
    version: int = Field(ge=1)


class OpenRequest(BaseModel):
    id: str
    reference: str
    status: RequestStatus


class RekycItem(CustomerOut):
    open_request: OpenRequest | None


class RekycPage(BaseModel):
    items: list[RekycItem]
    total: int
    page: int
    page_size: int
    counts: dict[str, int]
    due_soon_days: int


# --- KYC requests ------------------------------------------------------------

class RequestInput(InputModel):
    customer_id: str | None = Field(default=None, min_length=1, max_length=36)
    new_customer: CustomerInput | None = None
    due_date: date | None = None
    required_documents: list[DocumentCategory] = Field(min_length=1, max_length=len(DocumentCategory))
    priority: RequestPriority = RequestPriority.NORMAL
    assigned_executive_id: str | None = Field(default=None, max_length=36)
    assigned_reviewer_id: str | None = Field(default=None, max_length=36)
    save_as_draft: bool = False
    remarks: str | None = Field(default=None, max_length=1000)

    _documents = field_validator("required_documents")(classmethod(lambda cls, value: unique_documents(value)))
    _remarks = field_validator("remarks")(classmethod(lambda cls, value: clean_optional_text(value)))

    @model_validator(mode="after")
    def one_customer_source(self):
        if bool(self.customer_id) == bool(self.new_customer):
            raise ValueError("Provide either an existing customer or new customer details, not both")
        return self


class RequestUpdate(InputModel):
    due_date: date | None = None
    required_documents: list[DocumentCategory] = Field(min_length=1, max_length=len(DocumentCategory))
    priority: RequestPriority | None = None
    remarks: str | None = Field(default=None, max_length=1000)
    version: int = Field(ge=1)

    _documents = field_validator("required_documents")(classmethod(lambda cls, value: unique_documents(value)))
    _remarks = field_validator("remarks")(classmethod(lambda cls, value: clean_optional_text(value)))


class AssignmentInput(InputModel):
    reviewer_id: str | None
    version: int = Field(ge=1)


class ExecutiveAssignmentInput(InputModel):
    executive_id: str | None
    version: int = Field(ge=1)


class PriorityInput(InputModel):
    priority: RequestPriority
    version: int = Field(ge=1)


class VersionInput(InputModel):
    version: int = Field(ge=1)


class TransitionInput(VersionInput):
    status: RequestStatus
    reason: str | None = Field(default=None, max_length=1000)

    _reason = field_validator("reason")(classmethod(lambda cls, value: clean_optional_text(value)))


class CancelInput(VersionInput):
    reason: str | None = Field(default=None, max_length=1000)

    _reason = field_validator("reason")(classmethod(lambda cls, value: clean_optional_text(value)))


class RequestOut(BaseModel):
    id: str
    reference: str
    bank_id: str
    customer_id: str
    customer_name: str
    customer_reference: str
    created_by: str
    created_by_name: str | None
    assigned_reviewer_id: str | None
    reviewer_name: str | None
    assigned_executive_id: str | None
    executive_name: str | None
    priority: RequestPriority
    due_date: date | None
    required_documents: list[DocumentCategory]
    status: RequestStatus
    status_reason: str | None
    remarks: str | None
    created_at: datetime
    updated_at: datetime
    version: int
    status_changed_at: datetime | None = None
    checks_failed: int = 0
    checks_flagged: int = 0
    # Review SLA; null unless the request is waiting for a review decision.
    sla_status: Literal["ON_TIME", "DUE_SOON", "OVERDUE"] | None = None
    sla_due_at: datetime | None = None
    # Status values the signed-in user may move this request to right now.
    allowed_transitions: list[RequestStatus] = []


class RequestPage(BaseModel):
    items: list[RequestOut]
    total: int
    page: int
    page_size: int


class AuditOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    actor_id: str | None
    actor_type: str
    actor_name: str | None = None
    bank_id: str
    action: str
    entity_type: str
    entity_id: str
    created_at: datetime
    from_status: str | None
    to_status: str | None
    from_reviewer_id: str | None
    to_reviewer_id: str | None
    details: dict | None = None


class MemberOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    username: str


class ReviewerOut(MemberOut):
    is_available: bool


# --- onboarding links and customer portal -------------------------------------

class OnboardingLinkIssued(BaseModel):
    # Returned exactly once; only the hash is stored.
    token: str
    expires_at: datetime
    request: RequestOut


class OnboardingLinkStatus(BaseModel):
    state: str  # NONE, ACTIVE, EXPIRED, REVOKED
    created_at: datetime | None = None
    expires_at: datetime | None = None
    revoked_at: datetime | None = None
    last_used_at: datetime | None = None


class PortalSessionInput(InputModel):
    token: str = Field(min_length=20, max_length=256)


class ApplicantDetailsInput(InputModel):
    full_name: str = Field(min_length=1, max_length=150)
    date_of_birth: date
    email: str | None = Field(default=None, max_length=254)
    address: str = Field(min_length=1, max_length=500)
    version: int | None = Field(default=None, ge=1)

    _name = field_validator("full_name")(classmethod(lambda cls, value: clean_name(value)))
    _email = field_validator("email")(classmethod(lambda cls, value: normalize_email(value)))
    _dob = field_validator("date_of_birth")(classmethod(lambda cls, value: check_past_date(value)))

    @field_validator("address")
    @classmethod
    def required_address(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("Address is required")
        return value


class PortalSubmitInput(InputModel):
    consent: bool
    version: int = Field(ge=1)

    @field_validator("consent")
    @classmethod
    def must_consent(cls, value: bool) -> bool:
        if not value:
            raise ValueError("Consent is required to submit")
        return value


class ApplicantDetailsOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    full_name: str
    date_of_birth: date
    email: str | None
    address: str
    consented_at: datetime | None
    submitted_at: datetime | None
    version: int


class PortalApplicationOut(BaseModel):
    reference: str
    bank_name: str
    status: RequestStatus
    required_documents: list[DocumentCategory]
    due_date: date | None
    masked_mobile: str
    greeting_name: str
    correction_reason: str | None
    can_edit: bool
    details: ApplicantDetailsOut | None
    link_expires_at: datetime
    consent_version: str
    documents: list[dict] = []
    max_upload_mb: int = 10
    # Not ready for submission: never uploaded, rejected by the reviewer, or failed the upload quality check.
    missing_documents: list[DocumentCategory] = []
    quality_failed_documents: list[DocumentCategory] = []


# --- documents ------------------------------------------------------------------

DocumentStatus = StrEnum("DocumentStatus", {value: value for value in (
    "UPLOADED", "PROCESSING", "PROCESSED", "VERIFICATION_FAILED", "PENDING_REVIEW", "ACCEPTED", "REJECTED", "RESUBMISSION_REQUIRED")})


class QualityIssueOut(BaseModel):
    code: str
    severity: str
    message: str
    expected_type: str | None = None   # WRONG_DOCUMENT_TYPE: the document that was requested
    detected_type: str | None = None   # WRONG_DOCUMENT_TYPE: what it looks like instead (None = not recognised)
    confidence: float | None = None    # document type classification confidence (0-1)


class QualityOut(BaseModel):
    status: str | None              # PASSED, WARNING, FAILED; None = not assessed (uploaded before the gate existed)
    issues: list[QualityIssueOut] = []
    checked_at: datetime | None = None


class DocumentVersionOut(BaseModel):
    id: str
    version_number: int
    original_filename: str
    content_type: str
    size_bytes: int
    page_count: int
    width: int | None
    height: int | None
    uploaded_by_type: str
    uploaded_by_name: str | None
    created_at: datetime
    submitted_at: datetime | None
    deleted: bool
    quality: QualityOut | None = None


class DocumentOut(BaseModel):
    id: str
    request_id: str
    category: DocumentCategory
    status: DocumentStatus
    current_version: DocumentVersionOut | None
    version_count: int
    resubmission_note: str | None
    updated_at: datetime
    version: int
    can_view: bool
    can_download: bool
    allowed_decisions: list[DocumentStatus]
    can_delete_current: bool


class DocumentCommentOut(BaseModel):
    id: str
    kind: str
    status: str | None
    body: str
    version_number: int | None
    author_name: str | None
    created_at: datetime


class DocumentDetailOut(DocumentOut):
    request_reference: str
    versions: list[DocumentVersionOut]
    comments: list[DocumentCommentOut]


class DocumentDecisionInput(VersionInput):
    status: DocumentStatus
    comment: str | None = Field(default=None, max_length=1000)

    _comment = field_validator("comment")(classmethod(lambda cls, value: clean_optional_text(value)))


class DocumentCommentInput(InputModel):
    body: str = Field(min_length=1, max_length=1000)

    @field_validator("body")
    @classmethod
    def required_body(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Comment is required")
        return value


# --- dashboard -----------------------------------------------------------------

class TrendBucketOut(BaseModel):
    start: date
    created: int
    approved: int
    rejected: int


class TrendOut(BaseModel):
    period: str
    buckets: list[TrendBucketOut]


class PerformanceOut(BaseModel):
    approved: int
    rejected: int
    decided: int
    approval_rate: float | None
    average_turnaround_hours: float | None
    turnaround_sample_size: int
