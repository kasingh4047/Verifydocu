import os
import sqlite3
import subprocess
import sys
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app


BACKEND_DIR = Path(__file__).resolve().parents[1]


def test_health_endpoint():
    response = TestClient(app).get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_database_migrations_initialize_and_can_be_repeated(tmp_path):
    db_path = tmp_path / "test.db"
    env = os.environ.copy()
    env["DOCUVERIFY_DATABASE_URL"] = f"sqlite:///{db_path.as_posix()}"
    command = [sys.executable, "-m", "alembic"]

    for args in [
        ["upgrade", "0001_foundation"],
        ["upgrade", "head"],
        ["upgrade", "head"],
        ["check"],
        ["downgrade", "0001_foundation"],
        ["upgrade", "head"],
    ]:
        subprocess.run(command + args, cwd=BACKEND_DIR, env=env, check=True)

    with sqlite3.connect(db_path) as connection:
        assert connection.execute(
            "SELECT version_num FROM alembic_version"
        ).fetchone() == ("0011_auto_assignment",)
        tables = {row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )}
        assert {"banks", "users", "auth_sessions", "customers", "kyc_requests", "audit_events",
                "onboarding_tokens", "applicant_submissions", "documents", "document_versions",
                "document_comments", "verification_jobs", "verification_results", "document_extractions",
                "bank_settings", "review_decisions", "review_comments", "deletion_requests", "system_markers", "notifications", "rate_limit_events"} <= tables


def test_upgrade_preserves_existing_security_data(tmp_path):
    db_path = tmp_path / "existing.db"
    env = os.environ.copy()
    env["DOCUVERIFY_DATABASE_URL"] = f"sqlite:///{db_path.as_posix()}"
    command = [sys.executable, "-m", "alembic", "upgrade"]
    subprocess.run(command + ["0002_security"], cwd=BACKEND_DIR, env=env, check=True)
    with sqlite3.connect(db_path) as connection:
        connection.execute("INSERT INTO banks (id, name) VALUES ('bank-id', 'Synthetic Bank')")
        connection.execute(
            "INSERT INTO users (id, username, password_hash, role, bank_id, is_active) "
            "VALUES ('user-id', 'synthetic', 'test-hash', 'BANK_ADMIN', 'bank-id', 1)"
        )
    subprocess.run(command + ["head"], cwd=BACKEND_DIR, env=env, check=True)
    with sqlite3.connect(db_path) as connection:
        assert connection.execute("SELECT id, bank_id FROM users").fetchall() == [("user-id", "bank-id")]
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
