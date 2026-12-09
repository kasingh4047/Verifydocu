import sqlite3

import pytest

from test_migration_0004 import alembic


def test_upgrade_backfills_status_age_preserves_audit_and_installs_guards(tmp_path):
    db_path = tmp_path / "m7.db"
    alembic(db_path, "upgrade", "0006_verification")
    with sqlite3.connect(db_path) as db:
        db.execute("INSERT INTO banks VALUES ('bank', 'Synthetic Bank')")
        db.execute("INSERT INTO users (id, username, password_hash, role, bank_id, is_active) VALUES ('admin', 'admin', 'hash', 'BANK_ADMIN', 'bank', 1)")
        db.execute("INSERT INTO customers (id, reference, bank_id, full_name, normalized_name, mobile, status, created_at, updated_at, version) "
                   "VALUES ('cust', 'CUS-AAAAAAAA', 'bank', 'S', 's', '+919876543210', 'ACTIVE', '2025-01-01 00:00:00', '2025-01-01 00:00:00', 1)")
        db.execute("INSERT INTO kyc_requests (id, reference, bank_id, customer_id, created_by, priority, required_documents, status, "
                   "created_at, updated_at, version) VALUES ('req', 'KYC-250101-AAAAAA', 'bank', 'cust', 'admin', 'NORMAL', '[\"PAN_CARD\"]', "
                   "'AWAITING_DOCUMENTS', '2025-01-01 00:00:00', '2025-01-01 00:00:00', 2)")
        db.execute("INSERT INTO audit_events (id, actor_id, actor_type, bank_id, action, entity_type, entity_id, to_status, created_at) "
                   "VALUES ('e1', 'admin', 'USER', 'bank', 'STATUS_CHANGED', 'KYC_REQUEST', 'req', 'AWAITING_DOCUMENTS', '2025-02-03 04:05:06')")
    alembic(db_path, "upgrade", "head")
    with sqlite3.connect(db_path) as db:
        assert db.execute("SELECT status_changed_at, checks_failed FROM kyc_requests").fetchone() == ("2025-02-03 04:05:06", 0)
        assert db.execute("SELECT outcome, integrity_mac FROM audit_events WHERE id = 'e1'").fetchone() == ("SUCCESS", None)
        assert db.execute("SELECT must_change_password FROM users").fetchone() == (0,)
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE audit_events SET action = 'X'")
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("DELETE FROM audit_events")
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    assert "No new upgrade operations" in alembic(db_path, "check").stdout + alembic(db_path, "check").stderr


def test_downgrade_refuses_while_platform_events_exist(tmp_path):
    db_path = tmp_path / "m7-down.db"
    alembic(db_path, "upgrade", "head")
    with sqlite3.connect(db_path) as db:
        db.execute("INSERT INTO audit_events (id, actor_type, bank_id, action, entity_type, entity_id, outcome, created_at) "
                   "VALUES ('p1', 'SYSTEM', NULL, 'BANK_CREATED', 'BANK', 'x', 'SUCCESS', '2026-01-01 00:00:00')")
    result = alembic(db_path, "downgrade", "0006_verification", check=False)
    assert result.returncode != 0 and "platform-level audit events" in result.stderr
