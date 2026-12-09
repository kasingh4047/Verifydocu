import pytest
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.config import Settings, get_settings
from app.database import Base, create_database_engine
from app import models


def test_settings_are_read_from_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("DOCUVERIFY_DATABASE_URL", f"sqlite:///{(tmp_path / 'test.db').as_posix()}")
    monkeypatch.setenv("DOCUVERIFY_SESSION_HOURS", "4")
    monkeypatch.setenv("DOCUVERIFY_ALLOWED_ORIGINS", "http://localhost:5173")
    settings = get_settings()
    assert settings.session_hours == 4
    assert settings.allowed_origins == ["http://localhost:5173"]
    assert settings.database_url.endswith("/test.db")


@pytest.mark.parametrize(
    "values",
    [
        {"environment": "staging"},
        {"database_url": "sqlite:///relative.db"},
        {"database_url": "postgresql://localhost/db"},
        {"session_hours": 0},
        {"allowed_origins": []},
        {"allowed_origins": ["http://localhost:5173/path"]},
        {"environment": "production"},
        {"environment": "production", "allowed_origins": ["https://example.test"]},
        {"storage_dir": "relative/storage"},
        {"storage_key": "not base64!"},
        {"storage_key": "c2hvcnQ="},
        {"max_upload_mb": 0},
        {"max_upload_mb": 100},
    ],
)
def test_invalid_settings_are_rejected(values):
    with pytest.raises(ValidationError):
        Settings(**values)


def test_foreign_keys_are_enabled_on_each_connection(monkeypatch, tmp_path):
    monkeypatch.setenv("DOCUVERIFY_DATABASE_URL", f"sqlite:///{(tmp_path / 'test.db').as_posix()}")
    engine = create_database_engine()
    try:
        Base.metadata.create_all(engine)
        with engine.connect() as connection:
            assert connection.execute(text("PRAGMA foreign_keys")).scalar_one() == 1
            with pytest.raises(IntegrityError):
                connection.execute(
                    text("INSERT INTO auth_sessions (token_hash, user_id, expires_at) "
                         "VALUES ('missing-user', 'missing', 0)")
                )
    finally:
        engine.dispose()


def test_production_requires_external_storage_and_key(tmp_path):
    base = {"environment": "production", "allowed_origins": ["https://example.test"],
            "database_url": f"sqlite:///{(tmp_path / 'p.db').as_posix()}"}
    with pytest.raises(ValidationError, match="storage must be outside"):
        Settings(**base, storage_key="A" * 43 + "=")
    with pytest.raises(ValidationError, match="STORAGE_KEY is required"):
        Settings(**base, storage_dir=str(tmp_path / "storage"))
    assert Settings(**base, storage_dir=str(tmp_path / "storage"), storage_key="A" * 43 + "=").max_upload_mb == 10
