import logging
import secrets
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app import audit as audit_log
from app.config import get_settings
from app.database import create_database_engine
from app.observability import configure_logging, request_id
from app.ratelimit import DatabaseRateLimiter
from app.routers import (
    admin, auth, customers, dashboard, documents, health, kyc_requests, notifications, platform, portal, rekyc, reports, review, verification,
)
from app.storage import DocumentStore
from app.verification.jobs import Worker

logger = logging.getLogger("docuverify.http")
NO_STORE_PREFIXES = ("/api/customers", "/api/kyc-requests", "/api/dashboard", "/api/portal", "/api/documents", "/api/review-queue",
                     "/api/users", "/api/audit-events", "/api/settings", "/api/compliance", "/api/platform", "/api/reports",
                     "/api/notifications", "/api/auth", "/api/re-kyc")


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging()
    app.state.settings = get_settings()
    app.state.engine = create_database_engine(app.state.settings)
    app.state.document_store = DocumentStore(app.state.settings.storage_dir, app.state.settings.storage_key, app.state.settings.environment)
    audit_log.configure(app.state.document_store.derive_key(b"docuverify-audit-mac"))
    # Shared through the database so limits hold across API processes.
    app.state.rate_limiters = {
        # Token exchange is unauthenticated: bound guessing per client address.
        "portal_session": DatabaseRateLimiter(app.state.engine, "portal_session", limit=20, window_seconds=300),
        # Failed sign-ins per client address and username.
        "login_failures": DatabaseRateLimiter(app.state.engine, "login_failures", limit=10, window_seconds=900),
    }
    app.state.worker = None
    if app.state.settings.verification_worker == "thread":
        app.state.worker = Worker(app.state.engine, app.state.document_store, app.state.settings.tesseract_cmd)
        app.state.worker.start()
    try:
        yield
    finally:
        if app.state.worker:
            app.state.worker.stop()
        app.state.engine.dispose()


def create_app() -> FastAPI:
    application = FastAPI(title="DocuVerify API", version="1.0.0", lifespan=lifespan)

    @application.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        if request.url.path == "/api/auth/login":
            return JSONResponse(status_code=422, content={"detail": "Invalid login request"})
        return await request_validation_exception_handler(request, exc)

    @application.exception_handler(Exception)
    async def unhandled_error(request: Request, exc: Exception):
        # Details go to the log with the request ID; the client gets a generic message.
        logger.exception("Unhandled error", extra={"method": request.method, "path": request.url.path})
        return JSONResponse(status_code=500, content={"detail": "An unexpected error occurred", "request_id": request_id.get()})

    for module in (health, auth, platform, customers, rekyc, kyc_requests, dashboard, portal, documents, verification, review, admin,
                   reports, notifications):
        application.include_router(module.router, prefix="/api")

    @application.middleware("http")
    async def request_context(request: Request, call_next):
        incoming = request.headers.get("x-request-id", "")
        rid = incoming if incoming.isalnum() and 8 <= len(incoming) <= 64 else secrets.token_hex(8)
        tokens = (request_id.set(rid), audit_log.client_ip.set(request.client.host if request.client else None))
        started = time.perf_counter()
        try:
            response = await call_next(request)
        finally:
            audit_log.client_ip.reset(tokens[1])
        duration = round((time.perf_counter() - started) * 1000, 1)
        path = request.url.path
        if path.startswith(NO_STORE_PREFIXES):
            response.headers["Cache-Control"] = "no-store"
        # Baseline headers for every API response; document endpoints add stricter ones.
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=()")
        response.headers.setdefault("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
        response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        settings = getattr(request.app.state, "settings", None)
        if settings is not None and settings.environment == "production":
            response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        response.headers["X-Request-ID"] = rid
        logger.info("request", extra={"method": request.method, "path": path, "status": response.status_code, "duration_ms": duration})
        request_id.reset(tokens[0])
        return response

    return application


app = create_app()
