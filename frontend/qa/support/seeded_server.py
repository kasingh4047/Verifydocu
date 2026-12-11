"""Starts the API on port 18766 with a temporary database of synthetic review requests.

    python seeded_server.py [--bulk N] [--port P]

--bulk adds N more requests for the performance test. The database path is printed and is
also written to frontend/test-results/release-db-<port>.txt.
"""
import argparse
import os
import sys
import tempfile
from datetime import timedelta
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("--bulk", type=int, default=0)
parser.add_argument("--port", type=int, default=18766)
args = parser.parse_args()

FRONTEND = Path(__file__).resolve().parents[2]
BACKEND = FRONTEND.parent / "backend"
sys.path.insert(0, str(BACKEND))
folder = Path(tempfile.mkdtemp(prefix="docuverify-release-"))
os.environ["DOCUVERIFY_DATABASE_URL"] = f"sqlite:///{(folder / 'release.db').as_posix()}"
os.environ["DOCUVERIFY_ALLOWED_ORIGINS"] = "http://127.0.0.1:4174"
os.environ["DOCUVERIFY_ENVIRONMENT"] = "development"
os.environ["DOCUVERIFY_STORAGE_DIR"] = str(folder / "storage")
os.environ["DOCUVERIFY_VERIFICATION_WORKER"] = "off"

from alembic import command
from alembic.config import Config
from sqlalchemy.orm import Session
import uvicorn

from app.database import create_database_engine
from app.models import Bank, Customer, KycRequest, User
from app.models.kyc import utcnow
from app.models.vocabulary import DEFAULT_SLA_HOURS
from app.security import Role, hash_password

PASSWORD = "synthetic-browser-password"
USERS = [
    ("qa-admin", Role.BANK_ADMIN, "qa-bank"), ("qa-reviewer", Role.BANK_REVIEWER, "qa-bank"),
    ("qa-executive", Role.KYC_EXECUTIVE, "qa-bank"), ("qa-auditor", Role.AUDITOR, "qa-bank"),
    ("qa-other-admin", Role.BANK_ADMIN, "other-bank"), ("qa-super", Role.SUPER_ADMIN, None),
]
# id, customer, priority, minutes until the deadline, reviewer, status, bank
REQUESTS = [
    ("late", "Synthetic Late", "NORMAL", -185, "qa-reviewer", "PENDING_REVIEW", "qa-bank"),
    ("just-late", "Synthetic Justlate", "HIGH", -1, None, "PENDING_REVIEW", "qa-bank"),
    # NORMAL allows 24 hours, so "due soon" starts 6 hours (360 minutes) before the deadline.
    ("inside-window", "Synthetic Inside", "NORMAL", 345, "qa-reviewer", "PENDING_REVIEW", "qa-bank"),
    ("outside-window", "Synthetic Outside", "NORMAL", 375, None, "PENDING_REVIEW", "qa-bank"),
    ("early", "Synthetic Early", "NORMAL", 1380, "qa-reviewer", "PENDING_REVIEW", "qa-bank"),
    ("checking", "Synthetic Checking", "LOW", 4000, None, "VERIFICATION_IN_PROGRESS", "qa-bank"),
    # Submitted 5 hours ago: on time as NORMAL, overdue as URGENT (4 hours).
    ("priority-ui", "Synthetic Priorityui", "NORMAL", 1140, None, "PENDING_REVIEW", "qa-bank"),
    ("priority-api", "Synthetic Priorityapi", "NORMAL", 1140, None, "PENDING_REVIEW", "qa-bank"),
    ("markup", "<img src=x onerror=window.hacked=1>", "LOW", 4100, None, "PENDING_REVIEW", "qa-bank"),
    ("decided", "Synthetic Decided", "NORMAL", -600, "qa-reviewer", "APPROVED", "qa-bank"),
    ("renew-late", "Synthetic Renewlate", "NORMAL", -600, "qa-reviewer", "APPROVED", "qa-bank"),
    ("renew-soon", "Synthetic Renewsoon", "NORMAL", -600, "qa-reviewer", "APPROVED", "qa-bank"),
    ("other-bank", "Synthetic Otherbank", "NORMAL", -60, None, "PENDING_REVIEW", "other-bank"),
]
# Approved customers whose next KYC is due: days from today
REKYC_DUE = {"renew-late": -40, "renew-soon": 20}


def seed(db: Session) -> None:
    now = utcnow()
    db.add_all([Bank(id="qa-bank", name="Synthetic QA Bank"), Bank(id="other-bank", name="Synthetic Other Bank")])
    db.flush()
    hashed = hash_password(PASSWORD)
    db.add_all([User(id=name, username=name, password_hash=hashed, role=role, bank_id=bank, is_active=True) for name, role, bank in USERS])
    db.flush()
    priorities = list(DEFAULT_SLA_HOURS)
    bulk = [(f"bulk-{n}", f"Synthetic Bulk {n}", priorities[n % 4], (n % 97) * 45 - 900, "qa-reviewer" if n % 3 else None, "PENDING_REVIEW", "qa-bank")
            for n in range(args.bulk)]
    records = []
    for number, (key, name, priority, minutes, reviewer, status, bank) in enumerate(REQUESTS + bulk):
        due = now + timedelta(minutes=minutes)
        started = due - timedelta(hours=DEFAULT_SLA_HOURS[priority])
        db.add(Customer(id=f"c-{key}", reference=f"CUS-{number:08d}", bank_id=bank, full_name=name, normalized_name=name.casefold(), mobile=f"+91{9000000000 + number}"))
        records.append(KycRequest(
            id=key, reference=f"KYC-QA-{number:06d}", bank_id=bank, customer_id=f"c-{key}", created_by="qa-admin" if bank == "qa-bank" else "qa-other-admin",
            assigned_reviewer_id=reviewer, priority=priority, required_documents=["PAN_CARD"], status=status,
            status_changed_at=started, review_started_at=started, review_due_at=due, created_at=started))
    db.flush()
    for key, days in REKYC_DUE.items():
        customer = db.get(Customer, f"c-{key}")
        customer.next_kyc_due = now.date() + timedelta(days=days)
        customer.last_kyc_at = now - timedelta(days=8 * 365 - days)
    db.add_all(records)
    db.commit()


config = Config(str(BACKEND / "alembic.ini"))
command.upgrade(config, "head")
engine = create_database_engine()
with Session(engine) as session:
    seed(session)
engine.dispose()
marker = FRONTEND / "test-results" / f"release-db-{args.port}.txt"
marker.parent.mkdir(exist_ok=True)
marker.write_text(str(folder / "release.db"), encoding="utf-8")
print(f"DATABASE {folder / 'release.db'}", flush=True)
uvicorn.run("app.main:app", host="127.0.0.1", port=args.port, access_log=False)
