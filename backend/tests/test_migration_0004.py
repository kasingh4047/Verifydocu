import os
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]


def alembic(db_path, *args, check=True):
    env = os.environ.copy()
    env["DOCUVERIFY_DATABASE_URL"] = f"sqlite:///{db_path.as_posix()}"
    return subprocess.run([sys.executable, "-m", "alembic", *args], cwd=BACKEND_DIR, env=env, check=check, capture_output=True, text=True)


def seed_0003(db_path):
    alembic(db_path, "upgrade", "0003_bank_kyc")
    with sqlite3.connect(db_path) as db:
        db.execute("INSERT INTO banks VALUES ('bank', 'Synthetic Bank')")
        db.execute("INSERT INTO users VALUES ('admin', 'admin', 'hash', 'BANK_ADMIN', 'bank', 1)")
        db.execute("INSERT INTO auth_sessions VALUES ('digest', 'admin', 9999999999)")
        db.execute("INSERT INTO customers VALUES ('cust', 'bank', 'Synthetic', 'synthetic', NULL, '+919876543210', NULL, NULL, "
                   "'ACTIVE', '2025-03-04 10:00:00', '2025-03-04 10:00:00', 1)")
        for index, status in enumerate(("DRAFT", "CREATED", "AWAITING_CUSTOMER", "IN_PROGRESS", "UNDER_REVIEW", "COMPLETED", "REJECTED", "CANCELLED")):
            db.execute("INSERT INTO kyc_requests VALUES (?, 'bank', 'cust', 'admin', NULL, NULL, '[\"PAN_CARD\"]', ?, 'note', "
                       "'2025-03-04 10:00:00', '2025-03-04 10:00:00', 1)", (f"req-{index}", status))
            db.execute("INSERT INTO audit_events VALUES (?, 'admin', 'bank', 'STATUS_CHANGED', 'KYC_REQUEST', ?, 'CREATED', ?, NULL, NULL, "
                       "'2025-03-04 10:00:00')", (f"event-{index}", f"req-{index}", status))


def test_upgrade_maps_statuses_backfills_references_and_preserves_data(tmp_path):
    db_path = tmp_path / "upgrade.db"
    seed_0003(db_path)
    alembic(db_path, "upgrade", "head")
    with sqlite3.connect(db_path) as db:
        statuses = dict(db.execute("SELECT id, status FROM kyc_requests"))
        assert statuses == {
            "req-0": "DRAFT", "req-1": "INITIATED", "req-2": "AWAITING_DOCUMENTS", "req-3": "VERIFICATION_IN_PROGRESS",
            "req-4": "PENDING_REVIEW", "req-5": "APPROVED", "req-6": "REJECTED", "req-7": "CANCELLED",
        }
        assert {row[0] for row in db.execute("SELECT from_status FROM audit_events")} == {"INITIATED"}
        assert db.execute("SELECT to_status FROM audit_events WHERE entity_id = 'req-5'").fetchone() == ("APPROVED",)
        assert {row[0] for row in db.execute("SELECT actor_type FROM audit_events")} == {"USER"}
        references = [row[0] for row in db.execute("SELECT reference FROM kyc_requests")]
        assert len(set(references)) == 8 and all(re.fullmatch(r"KYC-250304-[0-9A-Z]{6}", value) for value in references)
        assert re.fullmatch(r"CUS-[0-9A-Z]{8}", db.execute("SELECT reference FROM customers").fetchone()[0])
        assert {row[0] for row in db.execute("SELECT priority FROM kyc_requests")} == {"NORMAL"}
        assert db.execute("SELECT * FROM auth_sessions").fetchall() == [("digest", "admin", 9999999999)]
        assert db.execute("SELECT remarks FROM kyc_requests WHERE id = 'req-1'").fetchone() == ("note",)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    assert "No new upgrade operations" in alembic(db_path, "check").stdout + alembic(db_path, "check").stderr

    alembic(db_path, "downgrade", "0003_bank_kyc")
    with sqlite3.connect(db_path) as db:
        assert dict(db.execute("SELECT id, status FROM kyc_requests")) == {
            "req-0": "DRAFT", "req-1": "CREATED", "req-2": "AWAITING_CUSTOMER", "req-3": "IN_PROGRESS",
            "req-4": "UNDER_REVIEW", "req-5": "COMPLETED", "req-6": "REJECTED", "req-7": "CANCELLED",
        }
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []


def test_downgrade_refuses_to_drop_new_roles_or_customer_audit(tmp_path):
    db_path = tmp_path / "blocked.db"
    alembic(db_path, "upgrade", "0004_kyc_management")
    with sqlite3.connect(db_path) as db:
        db.execute("INSERT INTO banks VALUES ('bank', 'Synthetic Bank')")
        db.execute("INSERT INTO users VALUES ('exec', 'exec', 'hash', 'KYC_EXECUTIVE', 'bank', 1)")
    result = alembic(db_path, "downgrade", "0003_bank_kyc", check=False)
    assert result.returncode != 0 and "KYC_EXECUTIVE or AUDITOR" in result.stderr
    with sqlite3.connect(db_path) as db:
        assert db.execute("SELECT version_num FROM alembic_version").fetchone() == ("0004_kyc_management",)
        assert db.execute("SELECT role FROM users").fetchone() == ("KYC_EXECUTIVE",)


def test_new_role_constraints_are_enforced(tmp_path):
    db_path = tmp_path / "roles.db"
    alembic(db_path, "upgrade", "0004_kyc_management")
    with sqlite3.connect(db_path) as db:
        db.execute("INSERT INTO banks VALUES ('bank', 'Synthetic Bank')")
        db.execute("INSERT INTO users VALUES ('auditor', 'auditor', 'hash', 'AUDITOR', 'bank', 1)")
        for values in (("x1", "x1", "hash", "AUDITOR", None, 1), ("x2", "x2", "hash", "UNKNOWN", "bank", 1)):
            try:
                db.execute("INSERT INTO users VALUES (?, ?, ?, ?, ?, ?)", values)
            except sqlite3.IntegrityError:
                continue
            raise AssertionError(f"Constraint did not reject {values}")
