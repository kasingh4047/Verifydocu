from datetime import date, datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session, aliased

from app import exports
from app.dependencies import get_db, require_permission, require_roles
from app.models import AuditEvent, Customer, KycRequest, User
from app.schemas import RequestPriority, RequestStatus
from app.security import Permission, Role
from app.services import reports
from app.services import settings as bank_settings
from app.services.common import audit, commit

router = APIRouter(tags=["reports"])
report_viewer = require_roles(Role.BANK_ADMIN, Role.KYC_EXECUTIVE, Role.AUDITOR)
MAX_EXPORT_ROWS = 50_000
MAX_PDF_ROWS = 1_000
MEDIA = {"csv": "text/csv; charset=utf-8", "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "pdf": "application/pdf"}


def mask_name(value: str) -> str:
    return " ".join(f"{word[0]}***" for word in value.split()) if value else ""


def mask_mobile(value: str) -> str:
    return f"{value[:3]}******{value[-4:]}" if value and value.startswith("+91") else "******"


@router.get("/reports")
def bank_report(date_from: date | None = None, date_to: date | None = None, status: RequestStatus | None = None,
                priority: RequestPriority | None = None, user: User = Depends(report_viewer), db: Session = Depends(get_db)):
    report = reports.bank_report(db, user.bank_id, date_from, date_to, status, priority)
    settings = bank_settings.get_or_create(db, user.bank_id)
    db.commit()
    report["export"] = {"allowed": user.role in settings.export_roles, "masked": _masked(user, settings)}
    return report


def _masked(user: User, settings) -> bool:
    # Unmasked exports need the bank to disable masking AND a bank administrator.
    return settings.mask_pii_in_exports or user.role != Role.BANK_ADMIN


def _request_rows(db: Session, user: User, query, masked: bool) -> tuple[list[str], list[list]]:
    reviewer, executive = aliased(User), aliased(User)
    rows = db.execute(
        query.with_only_columns(KycRequest.reference, Customer.reference, Customer.full_name, Customer.mobile, KycRequest.status,
                                KycRequest.priority, KycRequest.required_documents, KycRequest.checks_failed, KycRequest.checks_flagged,
                                reviewer.username, executive.username, KycRequest.created_at, KycRequest.status_changed_at)
        .join(Customer, (Customer.id == KycRequest.customer_id) & (Customer.bank_id == KycRequest.bank_id))
        .outerjoin(reviewer, reviewer.id == KycRequest.assigned_reviewer_id)
        .outerjoin(executive, executive.id == KycRequest.assigned_executive_id)
        .order_by(KycRequest.created_at.desc()).limit(MAX_EXPORT_ROWS + 1)
    ).all()
    if len(rows) > MAX_EXPORT_ROWS:
        raise HTTPException(status_code=422, detail=f"More than {MAX_EXPORT_ROWS} rows; narrow the date range")
    headers = ["KYC reference", "Customer reference", "Customer name", "Mobile", "Status", "Priority", "Documents",
               "Failed checks", "Flagged checks", "Reviewer", "Executive", "Created (UTC)", "Status since (UTC)"]
    data = [[row[0], row[1], mask_name(row[2]) if masked else row[2], mask_mobile(row[3]) if masked else row[3], row[4], row[5],
             ", ".join(row[6]), row[7], row[8], row[9] or "", row[10] or "", row[11], row[12]] for row in rows]
    return headers, data


def _summary_sections(report: dict) -> list[tuple[str, list[str], list[list]]]:
    summary = report["summary"]
    processing = report["processing"]
    return [
        ("Summary", ["Measure", "Value"], [[key.replace("_", " ").capitalize(), "" if value is None else value] for key, value in summary.items()]),
        ("Processing time (hours)", ["Stage", "Count", "Average", "Median", "90th percentile"],
         [[stage.replace("_", " ").capitalize(), values["count"], values["average_hours"], values["median_hours"], values["p90_hours"]]
          for stage, values in processing.items()]),
        ("Status breakdown", ["Status", "Requests"], [[key.replace("_", " ").capitalize(), value] for key, value in sorted(report["by_status"].items())]),
        ("Document results", ["Document", "Total", "Accepted", "Rejected", "Resubmission required", "Verification failed"],
         [[row["category"], row.get("total", 0), row.get("ACCEPTED", 0), row.get("REJECTED", 0), row.get("RESUBMISSION_REQUIRED", 0),
           row.get("VERIFICATION_FAILED", 0)] for row in report["documents"]]),
        ("Checks with issues (requests affected)", ["Check", "Failed", "Manual review", "Warning"],
         [[row["check_name"], row["failed"], row["manual_review"], row["warning"]] for row in report["checks"]]),
        ("Reviewer productivity", ["Reviewer", "Decisions", "Approved", "Rejected", "Corrections", "Overrides", "Avg review (h)", "Open assigned"],
         [[row["reviewer"], row["decisions"], row["approved"], row["rejected"], row["corrections"], row["overrides"],
           row["average_review_hours"], row["open_assigned"]] for row in report["reviewers"]]),
        ("Trend", ["Period", "Created", "Approved", "Rejected"], [[row["period"], row["created"], row["approved"], row["rejected"]] for row in report["trend"]]),
    ]


def _audit_rows(db: Session, user: User, date_from: date, date_to: date) -> tuple[list[str], list[list]]:
    actor = aliased(User)
    rows = db.execute(select(AuditEvent, actor.username).outerjoin(actor, actor.id == AuditEvent.actor_id).where(
        AuditEvent.bank_id == user.bank_id, AuditEvent.created_at >= datetime.combine(date_from, datetime.min.time()),
        AuditEvent.created_at <= datetime.combine(date_to, datetime.max.time())).order_by(AuditEvent.created_at).limit(MAX_EXPORT_ROWS + 1)).all()
    if len(rows) > MAX_EXPORT_ROWS:
        raise HTTPException(status_code=422, detail=f"More than {MAX_EXPORT_ROWS} rows; narrow the date range")
    headers = ["Time (UTC)", "Action", "Outcome", "Actor", "Actor type", "Entity type", "Entity ID", "From status", "To status", "IP address", "Signed"]
    return headers, [[event.created_at, event.action, event.outcome, name or "", event.actor_type, event.entity_type, event.entity_id,
                      event.from_status or "", event.to_status or "", event.ip_address or "", "yes" if event.integrity_mac else "legacy"]
                     for event, name in rows]


@router.get("/reports/export")
def export(dataset: Literal["summary", "requests", "audit"], format: Literal["csv", "xlsx", "pdf"],
           date_from: date | None = None, date_to: date | None = None, status: RequestStatus | None = None,
           priority: RequestPriority | None = None, user: User = Depends(report_viewer), db: Session = Depends(get_db)):
    settings = bank_settings.get_or_create(db, user.bank_id)
    if user.role not in settings.export_roles:
        audit(db, user, "DATA_EXPORT_DENIED", "BANK", user.bank_id, outcome="DENIED", details={"dataset": dataset, "format": format})
        commit(db)
        raise HTTPException(status_code=403, detail="Your role is not permitted to export data")
    if dataset == "audit" and user.role not in (Role.BANK_ADMIN, Role.AUDITOR):
        raise HTTPException(status_code=403, detail="Only administrators and auditors can export the audit log")
    date_from, date_to = reports.resolve_range(date_from, date_to)
    masked = _masked(user, settings)
    title = f"DocuVerify {dataset} report"
    meta = f"{date_from} to {date_to} · generated {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC by {user.username}" + (" · personal data masked" if masked else "")
    if dataset == "summary":
        sections = _summary_sections(reports.bank_report(db, user.bank_id, date_from, date_to, status, priority))
        row_count = sum(len(rows) for _, _, rows in sections)
        if format == "pdf":
            content = exports.to_pdf(title, meta, sections)
        else:
            flat = [[heading, *row] for heading, _, rows in sections for row in rows]
            headers = ["Section", "Item", "Value 1", "Value 2", "Value 3", "Value 4", "Value 5", "Value 6", "Value 7"]
            content = exports.to_csv(headers, flat) if format == "csv" else exports.to_xlsx("Summary", headers, flat)
    else:
        if dataset == "requests":
            headers, rows = _request_rows(db, user, reports.scoped(user.bank_id, date_from, date_to, status, priority), masked)
        else:
            headers, rows = _audit_rows(db, user, date_from, date_to)
        row_count = len(rows)
        if format == "pdf":
            if len(rows) > MAX_PDF_ROWS:
                raise HTTPException(status_code=422, detail=f"PDF exports are limited to {MAX_PDF_ROWS} rows; use CSV or Excel")
            content = exports.to_pdf(title, meta, [(dataset.capitalize(), headers, rows)])
        elif format == "csv":
            content = exports.to_csv(headers, rows)
        else:
            content = exports.to_xlsx(dataset.capitalize(), headers, rows)
    audit(db, user, "DATA_EXPORTED", "BANK", user.bank_id,
          details={"dataset": dataset, "format": format, "rows": row_count, "masked": masked, "from": date_from.isoformat(), "to": date_to.isoformat()})
    commit(db)
    filename = f"docuverify-{dataset}-{date_from}-{date_to}.{format}"
    return Response(content=content, media_type=MEDIA[format], headers={
        "Content-Disposition": f'attachment; filename="{filename}"', "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


@router.get("/platform/reports")
def platform_report(date_from: date | None = None, date_to: date | None = None,
                    user: User = Depends(require_permission(Permission.PLATFORM_MANAGE)), db: Session = Depends(get_db)):
    """Bank-wise aggregate statistics; no customer or request details."""
    return reports.platform_report(db, date_from, date_to)
