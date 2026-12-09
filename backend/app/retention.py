"""Scheduled retention: ``python -m app.retention [--execute]`` for every bank (or ``--bank ID``).

Without --execute it only reports what would change. Schedule it (e.g. daily) with the
operating system's scheduler once the bank's retention settings are approved.
"""

import argparse
import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit
from app.config import get_settings
from app.database import create_database_engine
from app.models import Bank
from app.services.compliance import retention_run
from app.storage import DocumentStore


def main() -> None:
    parser = argparse.ArgumentParser(description="Apply DocuVerify retention settings")
    parser.add_argument("--bank", help="Bank ID (default: all banks)")
    parser.add_argument("--execute", action="store_true", help="Apply changes (default: preview only)")
    args = parser.parse_args()
    settings = get_settings()
    engine = create_database_engine(settings)
    store = DocumentStore(settings.storage_dir, settings.storage_key, settings.environment)
    audit.configure(store.derive_key(b"docuverify-audit-mac"))
    try:
        with Session(engine) as db:
            bank_ids = [args.bank] if args.bank else list(db.scalars(select(Bank.id)))
            for bank_id in bank_ids:
                report = retention_run(db, store, bank_id, execute=args.execute, actor=None)
                print(json.dumps({"bank_id": bank_id, **report}, default=str))
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
