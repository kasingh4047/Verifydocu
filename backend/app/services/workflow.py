"""KYC request status workflow.

Single source of truth for which actor may move a request between statuses.
Routers never change ``KycRequest.status`` directly; they call ``ensure_transition``
(through the request and portal services) so every path obeys the same rules.

Automated verification (Milestone 4) acts as SYSTEM and can only route requests to
review. Final approval and rejection are reserved for human reviewers.
"""

from enum import StrEnum

from fastapi import HTTPException

from app.security import Role, STAFF_ROLES


class Actor(StrEnum):
    STAFF = "STAFF"          # Bank admin or KYC executive
    REVIEWER = "REVIEWER"    # KYC reviewer assigned to the request
    CUSTOMER = "CUSTOMER"    # Holder of a valid onboarding link
    SYSTEM = "SYSTEM"        # Automated processing


S, R, C, Y = Actor.STAFF, Actor.REVIEWER, Actor.CUSTOMER, Actor.SYSTEM

TRANSITIONS: dict[str, dict[str, frozenset[Actor]]] = {
    "DRAFT": {"INITIATED": frozenset({S}), "CANCELLED": frozenset({S, Y})},
    "INITIATED": {"AWAITING_DOCUMENTS": frozenset({S}), "CANCELLED": frozenset({S, Y})},
    "AWAITING_DOCUMENTS": {"DOCUMENTS_SUBMITTED": frozenset({C}), "CANCELLED": frozenset({S, Y})},
    "DOCUMENTS_SUBMITTED": {
        "VERIFICATION_IN_PROGRESS": frozenset({S, Y}),
        "PENDING_REVIEW": frozenset({S, Y}),
        "CORRECTION_REQUIRED": frozenset({S, R}),
        "CANCELLED": frozenset({S}),
    },
    "VERIFICATION_IN_PROGRESS": {
        "PENDING_REVIEW": frozenset({S, Y}),
        "CORRECTION_REQUIRED": frozenset({S, R}),
        "CANCELLED": frozenset({S}),
    },
    "PENDING_REVIEW": {
        "APPROVED": frozenset({R}),
        "REJECTED": frozenset({R}),
        "CORRECTION_REQUIRED": frozenset({R}),
        "CANCELLED": frozenset({S}),  # e.g. the customer withdraws during review
    },
    "CORRECTION_REQUIRED": {"DOCUMENTS_SUBMITTED": frozenset({C}), "CANCELLED": frozenset({S, Y})},
    "APPROVED": {},
    "REJECTED": {},
    "CANCELLED": {},
}

TERMINAL_STATUSES = frozenset(status for status, targets in TRANSITIONS.items() if not targets)
# Outcomes that must carry an explanation; correction reasons are shown to the customer.
REASON_REQUIRED = frozenset({"REJECTED", "CORRECTION_REQUIRED"})
# Statuses that need an assigned reviewer before a request can enter them.
REVIEWER_REQUIRED = frozenset({"PENDING_REVIEW"})
EDITABLE_STATUSES = frozenset({"DRAFT", "INITIATED"})
# The customer may enter or change details only while the bank is waiting for them.
CUSTOMER_EDITABLE_STATUSES = frozenset({"AWAITING_DOCUMENTS", "CORRECTION_REQUIRED"})
ONBOARDING_LINK_STATUSES = frozenset({"INITIATED", "AWAITING_DOCUMENTS", "CORRECTION_REQUIRED"})


def actor_for(user) -> Actor | None:
    role = Role(user.role)
    if role in STAFF_ROLES:
        return Actor.STAFF
    if role == Role.BANK_REVIEWER:
        return Actor.REVIEWER
    return None


def allowed_targets(status: str, actor: Actor | None, *, is_assigned_reviewer: bool = True) -> list[str]:
    if actor is None or (actor == Actor.REVIEWER and not is_assigned_reviewer):
        return []
    return [target for target, actors in TRANSITIONS.get(status, {}).items() if actor in actors]


def ensure_transition(current: str, target: str, actor: Actor | None, *, reason: str | None = None,
                      has_reviewer: bool = True, is_assigned_reviewer: bool = True) -> None:
    if target not in allowed_targets(current, actor, is_assigned_reviewer=is_assigned_reviewer):
        raise HTTPException(status_code=409, detail="This status transition is not permitted")
    if target in REASON_REQUIRED and not reason:
        raise HTTPException(status_code=422, detail="A reason is required for this decision")
    if target in REVIEWER_REQUIRED and not has_reviewer:
        raise HTTPException(status_code=409, detail="Assign a reviewer before sending the request for review")
