"""Consistent backups: ``python -m app.backup --target DIR``.

* The database is copied with SQLite's online backup API (safe while the API runs)
  and the copy is checked with ``PRAGMA integrity_check``.
* Encrypted document files are archived as-is (they stay encrypted). The storage
  key is never included: back it up separately in a secrets manager. A development
  key file, if present, is excluded on purpose.
* A manifest records SHA-256 checksums so a restore can be verified.

Restore: stop the API and worker, copy ``docuverify.db`` to the configured database
path, extract ``documents.zip`` into the storage directory, provide the same
``DOCUVERIFY_STORAGE_KEY``, then run ``alembic upgrade head`` and check
``/api/health/ready``.
"""

import argparse
import hashlib
import json
import sqlite3
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy.engine import make_url

from app.config import get_settings

EXCLUDED = {".dev-storage.key"}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def create_backup(target: Path) -> Path:
    settings = get_settings()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    folder = target / f"docuverify-backup-{stamp}"
    folder.mkdir(parents=True, exist_ok=False)

    database = folder / "docuverify.db"
    source = sqlite3.connect(make_url(settings.database_url).database)
    copy = sqlite3.connect(database)
    try:
        source.backup(copy)
        result = copy.execute("PRAGMA integrity_check").fetchone()[0]
        revision = copy.execute("SELECT version_num FROM alembic_version").fetchone()[0]
    finally:
        copy.close()
        source.close()
    if result != "ok":
        raise SystemExit(f"Backup integrity check failed: {result}")

    storage = Path(settings.storage_dir)
    archive = folder / "documents.zip"
    files = 0
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_STORED) as bundle:
        if storage.exists():
            for path in sorted(storage.rglob("*")):
                if path.is_file() and path.name not in EXCLUDED and path.suffix != ".tmp":
                    bundle.write(path, path.relative_to(storage).as_posix())
                    files += 1
    manifest = {
        "created_at": stamp, "schema_revision": revision, "database_integrity": result, "document_files": files,
        "sha256": {"docuverify.db": _sha256(database), "documents.zip": _sha256(archive)},
        "note": "The storage key is not included. Without it the documents cannot be decrypted.",
    }
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=2))
    return folder


def verify_backup(folder: Path) -> dict:
    manifest = json.loads((folder / "manifest.json").read_text())
    for name, expected in manifest["sha256"].items():
        if _sha256(folder / name) != expected:
            raise SystemExit(f"Checksum mismatch for {name}")
    with sqlite3.connect(folder / "docuverify.db") as db:
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise SystemExit("Database copy failed its integrity check")
    with zipfile.ZipFile(folder / "documents.zip") as bundle:
        if bundle.testzip() is not None:
            raise SystemExit("Document archive is corrupt")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="Back up or verify a DocuVerify backup")
    parser.add_argument("--target", type=Path, help="Directory to write a new backup into")
    parser.add_argument("--verify", type=Path, help="Existing backup folder to verify")
    args = parser.parse_args()
    if args.verify:
        print(json.dumps(verify_backup(args.verify), indent=2))
    elif args.target:
        folder = create_backup(args.target)
        print(json.dumps({"backup": str(folder), **verify_backup(folder)}, indent=2))
    else:
        parser.error("Use --target DIR or --verify FOLDER")


if __name__ == "__main__":
    main()
