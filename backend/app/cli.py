import argparse
import getpass
import warnings

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import audit as audit_log
from app.config import get_settings
from app.database import create_database_engine
from app.models import AuditEvent, Bank, User
from app.storage import DocumentStore
from app.security import BANK_ROLES, Role, hash_password, normalize_username


def main() -> None:
    parser = argparse.ArgumentParser(description="Provision local DocuVerify security accounts")
    commands = parser.add_subparsers(dest="command", required=True)
    bank_command = commands.add_parser("create-bank")
    bank_command.add_argument("--name", required=True)
    user_command = commands.add_parser("create-user")
    user_command.add_argument("--username", required=True)
    user_command.add_argument("--role", required=True, choices=[role.value for role in Role])
    user_command.add_argument("--bank-id")
    args = parser.parse_args()

    settings = get_settings()
    engine = create_database_engine(settings)
    store = DocumentStore(settings.storage_dir, settings.storage_key, settings.environment)
    audit_log.configure(store.derive_key(b"docuverify-audit-mac"))
    try:
        with Session(engine) as db:
            if args.command == "create-bank":
                name = args.name.strip()
                if not 1 <= len(name) <= 150:
                    parser.error("Bank name must be 1-150 characters")
                record = Bank(name=name)
                db.add(record)
                db.flush()
                db.add(AuditEvent(actor_type="SYSTEM", bank_id=None, action="BANK_CREATED", entity_type="BANK", entity_id=record.id,
                                  details={"source": "cli"}))
            else:
                try:
                    username = normalize_username(args.username)
                except ValueError as exc:
                    parser.error(str(exc))
                role = Role(args.role)
                requires_bank = role in BANK_ROLES
                if requires_bank != bool(args.bank_id):
                    parser.error("BANK_ADMIN, KYC_EXECUTIVE, BANK_REVIEWER and AUDITOR require --bank-id; other roles must omit it")
                if args.bank_id and db.scalar(select(Bank.id).where(Bank.id == args.bank_id)) is None:
                    parser.error("Bank not found")
                try:
                    with warnings.catch_warnings():
                        warnings.simplefilter("error", getpass.GetPassWarning)
                        password = getpass.getpass("Password: ")
                        confirmation = getpass.getpass("Confirm password: ")
                except (getpass.GetPassWarning, EOFError) as exc:
                    raise SystemExit("A secure interactive terminal is required for password entry") from exc
                if password != confirmation:
                    parser.error("Passwords do not match")
                try:
                    password_hash = hash_password(password)
                except ValueError as exc:
                    parser.error(str(exc))
                record = User(username=username, password_hash=password_hash, role=role.value, bank_id=args.bank_id)
                db.add(record)
                db.flush()
                db.add(AuditEvent(actor_type="SYSTEM", bank_id=args.bank_id, action="USER_CREATED", entity_type="USER", entity_id=record.id,
                                  details={"role": role.value, "source": "cli"}))
            try:
                db.commit()
            except IntegrityError as exc:
                db.rollback()
                raise SystemExit("Unable to create record: a name or username may already exist") from exc
            print(f"Created {args.command.removeprefix('create-')} with ID {record.id}")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
