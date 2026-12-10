import os
import tempfile

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel
from sqlalchemy import text

from app.verification.ocr import find_tesseract

router = APIRouter(tags=["health"])
EXPECTED_REVISION = "0011_auto_assignment"


class HealthResponse(BaseModel):
    status: str


@router.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    """Liveness: the process is up."""
    return HealthResponse(status="ok")


@router.get("/health/ready")
def ready(request: Request, response: Response):
    """Readiness for load balancers: database, schema version, storage and worker.

    Reports pass/fail per component without paths, versions or error details.
    """
    checks = {}
    try:
        with request.app.state.engine.connect() as connection:
            connection.execute(text("SELECT 1"))
            revision = connection.execute(text("SELECT version_num FROM alembic_version")).scalar()
        checks["database"] = "ok"
        checks["migrations"] = "ok" if revision == EXPECTED_REVISION else "pending"
    except Exception:  # noqa: BLE001
        checks["database"] = checks["migrations"] = "failed"
    try:
        with tempfile.NamedTemporaryFile(dir=request.app.state.document_store.root, delete=True):
            pass
        checks["storage"] = "ok" if os.access(request.app.state.document_store.root, os.W_OK) else "failed"
    except OSError:
        checks["storage"] = "failed"
    worker = request.app.state.worker
    checks["verification_worker"] = "external" if worker is None else ("running" if worker._thread.is_alive() else "stopped")
    checks["ocr_engine"] = "available" if find_tesseract(request.app.state.settings.tesseract_cmd) else "unavailable"
    healthy = all(checks[key] == "ok" for key in ("database", "migrations", "storage")) and checks["verification_worker"] != "stopped"
    response.status_code = 200 if healthy else 503
    response.headers["Cache-Control"] = "no-store"
    return {"status": "ready" if healthy else "not_ready", "checks": checks}
