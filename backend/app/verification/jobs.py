"""Database-backed verification job queue and worker.

* Submission enqueues one job per current document version; the API returns at once.
* A worker claims jobs atomically (QUEUED -> RUNNING with a conditional UPDATE), so
  several workers or processes can share the queue.
* Failures are retried up to MAX_ATTEMPTS; a job that keeps failing is marked FAILED
  and the document is routed to manual review, never silently dropped.
* When every job for a request has finished, request-level checks run and the request
  moves from VERIFICATION_IN_PROGRESS to PENDING_REVIEW (if a reviewer is assigned).
  If no reviewer is assigned yet, the move happens as soon as one is (``route_to_review``,
  called on assignment and swept periodically by the worker).
  The engine has no path to APPROVED or REJECTED.

Runs in a background thread (DOCUVERIFY_VERIFICATION_WORKER=thread) or as a separate
process (``python -m app.worker``). For production volumes the same functions can be
driven by a dedicated task queue.
"""

import logging
import threading
from datetime import timedelta
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models import Document, KycRequest, User, VerificationJob
from app.models.kyc import utcnow
from app.security import Role, STAFF_ROLES
from app.services import workflow
from app.services.assignment import assign_waiting_requests
from app.services.common import audit, commit
from app.services.requests import apply_transition, get_request
from app.verification import checks
from app.verification.engine import DECIDED, request_context, run_job, save_results

logger = logging.getLogger("docuverify.verification")
MAX_ATTEMPTS = 3
STALE_AFTER = timedelta(minutes=15)
ACTIVE = ("QUEUED", "RUNNING")
RERUN_STATUSES = frozenset({"DOCUMENTS_SUBMITTED", "VERIFICATION_IN_PROGRESS", "PENDING_REVIEW"})


def enqueue_for_request(db: Session, record: KycRequest, *, triggered_by_type: str, user: User | None = None, force: bool = False) -> int:
    """Stage jobs for current versions that have not been processed (or all, when forced). Caller commits."""
    count = 0
    for document in db.scalars(select(Document).where(Document.request_id == record.id, Document.current_version_id.is_not(None))):
        statuses = set(db.scalars(select(VerificationJob.status).where(VerificationJob.version_id == document.current_version_id)))
        if statuses & set(ACTIVE) or ("COMPLETED" in statuses and not force):
            continue
        db.add(VerificationJob(bank_id=record.bank_id, request_id=record.id, document_id=document.id, version_id=document.current_version_id,
                               triggered_by_type=triggered_by_type, triggered_by=user.id if user else None))
        count += 1
    db.flush()
    pending = db.scalar(select(VerificationJob.id).where(VerificationJob.request_id == record.id, VerificationJob.status.in_(ACTIVE)).limit(1))
    if pending and record.status == "DOCUMENTS_SUBMITTED":
        apply_transition(db, record, "VERIFICATION_IN_PROGRESS", actor=workflow.Actor.SYSTEM, user=None)
    return count


def rerun(db: Session, user: User, request_id: str) -> int:
    record = get_request(db, user, request_id)
    if Role(user.role) not in STAFF_ROLES and record.assigned_reviewer_id != user.id:
        raise HTTPException(status_code=403, detail="Forbidden")
    if record.status not in RERUN_STATUSES:
        raise HTTPException(status_code=409, detail="Verification can only be re-run after submission and before a decision")
    count = enqueue_for_request(db, record, triggered_by_type="USER", user=user, force=True)
    if not count:
        raise HTTPException(status_code=409, detail="Verification is already running for every document")
    audit(db, user, "VERIFICATION_REQUESTED", "KYC_REQUEST", record.id, details={"jobs": count})
    commit(db)
    return count


def claim_next(db: Session) -> VerificationJob | None:
    candidate = db.scalar(select(VerificationJob.id).where(VerificationJob.status == "QUEUED").order_by(VerificationJob.created_at).limit(1))
    if candidate is None:
        return None
    claimed = db.execute(update(VerificationJob).where(VerificationJob.id == candidate, VerificationJob.status == "QUEUED")
                         .values(status="RUNNING", started_at=utcnow(), attempts=VerificationJob.attempts + 1))
    db.commit()
    return db.get(VerificationJob, candidate) if claimed.rowcount == 1 else None


def recover_stale(db: Session) -> int:
    """Re-queue jobs left RUNNING by a crashed worker."""
    result = db.execute(update(VerificationJob).where(VerificationJob.status == "RUNNING", VerificationJob.started_at < utcnow() - STALE_AFTER)
                        .values(status="QUEUED"))
    db.commit()
    return result.rowcount


def process_next(engine, store, tesseract_cmd: str | None) -> bool:
    """Process one queued job. Returns False when the queue is empty."""
    with Session(engine) as db:
        job = claim_next(db)
        if job is None:
            return False
        try:
            # Inside the try: a failure here (e.g. a locked database) must re-queue the job, not
            # leave it RUNNING with nobody working on it.
            document = db.get(Document, job.document_id)
            if document and document.status not in DECIDED and document.current_version_id == job.version_id:
                document.status = "PROCESSING"
                db.commit()
            run_job(db, store, job, tesseract_cmd)
            job.status, job.finished_at, job.error = "COMPLETED", utcnow(), None
            db.commit()
        except Exception as exc:  # noqa: BLE001 - every failure is recorded, then retried or surfaced
            db.rollback()
            job = db.get(VerificationJob, job.id)
            job.error = f"{type(exc).__name__}: {exc}"[:300]
            logger.warning("Verification job %s failed (attempt %s)", job.id, job.attempts, exc_info=True)
            if job.attempts < MAX_ATTEMPTS:
                job.status = "QUEUED"
            else:
                _give_up(db, job)
            db.commit()
        finalize_request(db, job.request_id)
        return True


def _give_up(db: Session, job: VerificationJob) -> None:
    job.status, job.finished_at = "FAILED", utcnow()
    record = db.get(KycRequest, job.request_id)
    document = db.get(Document, job.document_id)
    save_results(db, [checks.result("system.processing", "Automated processing", "SYSTEM", "MANUAL_REVIEW",
                                    failure_reason="Automated checks could not be completed for this document. Review it manually.")],
                 run_id=job.id, record=record, document=document, version=None)
    if document.status not in DECIDED and document.current_version_id == job.version_id:
        document.status = "PENDING_REVIEW"
    audit(db, None, "VERIFICATION_FAILED", "DOCUMENT", document.id, actor_type="SYSTEM", bank_id=record.bank_id,
          details={"request_id": record.id, "attempts": job.attempts})


def finalize_request(db: Session, request_id: str) -> None:
    if db.scalar(select(VerificationJob.id).where(VerificationJob.request_id == request_id, VerificationJob.status.in_(ACTIVE)).limit(1)):
        return
    record = db.get(KycRequest, request_id)
    if record is None or record.status not in {"VERIFICATION_IN_PROGRESS", "PENDING_REVIEW"}:
        return
    results = checks.run_checks(checks.REQUEST_CHECKS, request_context(db, record))
    save_results(db, results, run_id=str(uuid4()), record=record)
    db.flush()
    from app.services.review import refresh_counters
    refresh_counters(db, record)
    audit(db, None, "VERIFICATION_COMPLETED", "KYC_REQUEST", record.id, actor_type="SYSTEM", bank_id=record.bank_id,
          details={"request_checks": len(results)})
    route_to_review(db, record)
    db.commit()


def verification_finished(db: Session, record: KycRequest) -> bool:
    """Every check job for the request has run (at least one exists, none queued or running)."""
    jobs = select(VerificationJob.id).where(VerificationJob.request_id == record.id)
    return (db.scalar(jobs.limit(1)) is not None
            and db.scalar(jobs.where(VerificationJob.status.in_(ACTIVE)).limit(1)) is None)


def route_to_review(db: Session, record: KycRequest) -> bool:
    """Move a request whose checks have finished to PENDING_REVIEW once it has a reviewer (caller commits).

    The only workflow move automation can make: hand the request to a human reviewer.
    """
    if record.status != "VERIFICATION_IN_PROGRESS" or not record.assigned_reviewer_id or not verification_finished(db, record):
        return False
    apply_transition(db, record, "PENDING_REVIEW", actor=workflow.Actor.SYSTEM, user=None)
    return True


def route_waiting_requests(db: Session) -> int:
    """Safety net: route any request that finished checks before a reviewer was assigned."""
    moved = 0
    for record in db.scalars(select(KycRequest).where(KycRequest.status == "VERIFICATION_IN_PROGRESS",
                                                      KycRequest.assigned_reviewer_id.is_not(None)).limit(100)):
        moved += route_to_review(db, record)
    if moved:
        db.commit()
    return moved


def run_pending(engine, store, tesseract_cmd: str | None = None, limit: int = 100) -> int:
    """Synchronously drain the queue (tests and the CLI worker's one-shot mode)."""
    processed = 0
    while processed < limit and process_next(engine, store, tesseract_cmd):
        processed += 1
    return processed


class Worker:
    """Background thread that polls the queue until stopped."""

    def __init__(self, engine, store, tesseract_cmd: str | None, poll_seconds: float = 1.0):
        self.engine, self.store, self.tesseract_cmd, self.poll_seconds = engine, store, tesseract_cmd, poll_seconds
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, name="verification-worker", daemon=True)

    def start(self) -> None:
        with Session(self.engine) as db:
            recovered = recover_stale(db)
        if recovered:
            logger.info("Re-queued %s stale verification jobs", recovered)
        self._thread.start()

    def stop(self, timeout: float = 10) -> None:
        self._stop.set()
        self._thread.join(timeout)

    def _loop(self) -> None:
        idle_polls = 0
        while not self._stop.is_set():
            try:
                busy = process_next(self.engine, self.store, self.tesseract_cmd)
            except Exception:  # noqa: BLE001 - keep the worker alive; the job stays queued
                logger.exception("Verification worker error")
                busy = False
            if not busy:
                if idle_polls % 30 == 0:  # about every 30 s when idle (and once at start-up)
                    try:
                        with Session(self.engine) as db:
                            if recovered := recover_stale(db):
                                logger.info("Re-queued %s stale verification jobs", recovered)
                            if assigned := assign_waiting_requests(db):
                                logger.info("Assigned %s waiting requests to reviewers", assigned)
                            if moved := route_waiting_requests(db):
                                logger.info("Routed %s verified requests to review", moved)
                    except Exception:  # noqa: BLE001
                        logger.exception("Routing verified requests failed")
                idle_polls += 1
                self._stop.wait(self.poll_seconds)
