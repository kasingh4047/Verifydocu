import os
import sys
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy.orm import Session
import uvicorn


BACKEND = Path(__file__).resolve().parents[2] / "backend"
sys.path.insert(0, str(BACKEND))
os.environ["DOCUVERIFY_DATABASE_URL"] = f"sqlite:///{Path(sys.argv[1]).resolve().as_posix()}"
os.environ["DOCUVERIFY_ALLOWED_ORIGINS"] = "http://127.0.0.1:4173"
os.environ["DOCUVERIFY_ENVIRONMENT"] = "development"
os.environ["DOCUVERIFY_STORAGE_DIR"] = str(Path(sys.argv[1]).resolve().parent / "storage")

from app.database import create_database_engine
from app.models import Bank, User
from app.security import Role, hash_password


config = Config(str(BACKEND / "alembic.ini"))
command.upgrade(config, "head")
engine = create_database_engine()
with Session(engine) as db:
    db.add(Bank(id="test-bank", name="Synthetic Bank"))
    password = hash_password("synthetic-browser-password")
    db.add_all([
        User(id="test-admin", username="test-admin", password_hash=password, role=Role.BANK_ADMIN, bank_id="test-bank", is_active=True),
        User(id="test-reviewer", username="test-reviewer", password_hash=password, role=Role.BANK_REVIEWER, bank_id="test-bank", is_active=True),
        User(id="test-executive", username="test-executive", password_hash=password, role=Role.KYC_EXECUTIVE, bank_id="test-bank", is_active=True),
        User(id="test-super", username="test-super", password_hash=password, role=Role.SUPER_ADMIN, is_active=True),
    ])
    db.commit()
engine.dispose()
uvicorn.run("app.main:app", host="127.0.0.1", port=18765, access_log=False)
