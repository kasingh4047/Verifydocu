import base64
import os
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError


BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_DIR = BACKEND_DIR.parent


class Settings(BaseModel):
    environment: Literal["development", "production"] = "development"
    database_url: str = f"sqlite:///{(BACKEND_DIR / 'docuverify.db').as_posix()}"
    allowed_origins: list[str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]
    session_hours: int = Field(default=8, ge=1, le=24)
    # Lifetime of customer onboarding links (1 hour to 14 days).
    onboarding_token_hours: int = Field(default=72, ge=1, le=336)
    # Private document storage. Never inside a web root; outside the project in production.
    storage_dir: str = str(PROJECT_DIR / "private-storage")
    max_upload_mb: int = Field(default=10, ge=1, le=25)
    # Base64 32-byte AES-256 key for document encryption at rest. Required in production;
    # development generates a local key file inside storage_dir when unset.
    storage_key: str | None = Field(default=None, repr=False)
    # Verification engine. "thread" runs a background worker inside the API process;
    # "off" leaves jobs queued for a separate worker (python -m app.worker) or tests.
    verification_worker: Literal["thread", "off"] = "thread"
    # Path to the Tesseract executable; auto-discovered when unset.
    tesseract_cmd: str | None = None

    @field_validator("storage_dir")
    @classmethod
    def validate_storage_dir(cls, value: str) -> str:
        if not Path(value).is_absolute():
            raise ValueError("The storage directory must be an absolute path")
        return value

    @field_validator("storage_key")
    @classmethod
    def validate_storage_key(cls, value: str | None) -> str | None:
        if value is None:
            return None
        try:
            key = base64.b64decode(value, validate=True)
        except ValueError as exc:
            raise ValueError("The storage key must be base64") from exc
        if len(key) != 32:
            raise ValueError("The storage key must decode to 32 bytes")
        return value

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, value: str) -> str:
        try:
            url = make_url(value)
        except ArgumentError as exc:
            raise ValueError("Invalid database URL") from exc
        if url.drivername != "sqlite" or not url.database or url.database == ":memory:":
            raise ValueError("A local SQLite file URL is required")
        if not Path(url.database).is_absolute():
            raise ValueError("The SQLite database path must be absolute")
        return value

    @field_validator("allowed_origins")
    @classmethod
    def validate_origins(cls, origins: list[str]) -> list[str]:
        if not origins:
            raise ValueError("At least one origin is required")
        for origin in origins:
            parsed = urlsplit(origin)
            if (
                parsed.scheme not in {"http", "https"}
                or not parsed.hostname
                or parsed.username is not None
                or parsed.password is not None
                or parsed.path
                or parsed.query
                or parsed.fragment
                or parsed.netloc.endswith(":")
            ):
                raise ValueError("Origins must be exact HTTP(S) origins without paths")
            try:
                _ = parsed.port
            except ValueError as exc:
                raise ValueError("Invalid origin port") from exc
        return origins

    @model_validator(mode="after")
    def validate_production(self):
        if self.environment == "production":
            if any(not origin.startswith("https://") for origin in self.allowed_origins):
                raise ValueError("Production origins must use HTTPS")
            if Path(make_url(self.database_url).database).resolve().is_relative_to(PROJECT_DIR):
                raise ValueError("Production database must be outside the application directory")
            if Path(self.storage_dir).resolve().is_relative_to(PROJECT_DIR):
                raise ValueError("Production document storage must be outside the application directory")
            if not self.storage_key:
                raise ValueError("DOCUVERIFY_STORAGE_KEY is required in production")
        return self


def get_settings() -> Settings:
    values = {}
    for field in ("environment", "database_url", "session_hours", "onboarding_token_hours", "storage_dir", "max_upload_mb", "storage_key",
                  "verification_worker", "tesseract_cmd"):
        value = os.environ.get(f"DOCUVERIFY_{field.upper()}")
        if value is not None:
            values[field] = value
    origins = os.environ.get("DOCUVERIFY_ALLOWED_ORIGINS")
    if origins is not None:
        values["allowed_origins"] = [origin.strip() for origin in origins.split(",") if origin.strip()]
    return Settings(**values)


def database_url() -> str:
    return get_settings().database_url
