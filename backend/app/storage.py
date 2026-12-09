"""Private, encrypted document storage.

* Files live under ``storage_dir`` (never a web root) in per-bank folders.
* Names are server-generated random hex; user input never becomes a path.
* Every resolved path is checked to stay inside the storage root (no traversal or
  symlink escape).
* Contents are encrypted with AES-256-GCM. The document version ID is bound as
  associated data, so a ciphertext cannot be swapped onto another record.
* Writes go to a temporary file and are atomically renamed into place.
"""

import base64
import os
import re
import secrets
from pathlib import Path

import hashlib
import hmac

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

KEY_PATTERN = re.compile(r"^[0-9a-f]{32}$")
BANK_PATTERN = re.compile(r"^[A-Za-z0-9-]{1,36}$")
FORMAT_VERSION = b"DV1"


class StorageError(Exception):
    """Raised for any storage failure; messages never include paths."""


class DocumentStore:
    def __init__(self, root: str, key_b64: str | None, environment: str):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        _restrict(self.root)
        key = self._load_key(key_b64, environment)
        self._master_key = key
        self._aead = AESGCM(key)
        # Separate subkey for fingerprints, so a fingerprint never reveals the encryption key.
        self._fingerprint_key = HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=b"docuverify-id-fingerprint").derive(key)

    def _load_key(self, key_b64: str | None, environment: str) -> bytes:
        if key_b64:
            return base64.b64decode(key_b64)
        if environment == "production":
            raise StorageError("A storage key is required in production")
        # Development only: a generated key kept beside the encrypted files.
        key_file = self.root / ".dev-storage.key"
        if not key_file.exists():
            fd = os.open(key_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as handle:
                handle.write(base64.b64encode(AESGCM.generate_key(bit_length=256)))
        return base64.b64decode(key_file.read_bytes())

    def _path(self, bank_id: str, storage_key: str) -> Path:
        if not BANK_PATTERN.fullmatch(bank_id) or not KEY_PATTERN.fullmatch(storage_key):
            raise StorageError("Invalid storage reference")
        path = (self.root / bank_id / f"{storage_key}.bin").resolve()
        if not path.is_relative_to(self.root):
            raise StorageError("Invalid storage reference")
        return path

    def save(self, bank_id: str, record_id: str, data: bytes) -> str:
        storage_key = secrets.token_hex(16)
        path = self._path(bank_id, storage_key)
        path.parent.mkdir(exist_ok=True)
        _restrict(path.parent)
        nonce = secrets.token_bytes(12)
        payload = FORMAT_VERSION + nonce + self._aead.encrypt(nonce, data, record_id.encode())
        temporary = path.with_suffix(".tmp")
        try:
            fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
        except OSError as exc:
            temporary.unlink(missing_ok=True)
            raise StorageError("Could not store the document") from exc
        return storage_key

    def read(self, bank_id: str, storage_key: str, record_id: str) -> bytes:
        path = self._path(bank_id, storage_key)
        try:
            payload = path.read_bytes()
        except OSError as exc:
            raise StorageError("The stored document is unavailable") from exc
        if not payload.startswith(FORMAT_VERSION):
            raise StorageError("The stored document is unreadable")
        nonce, ciphertext = payload[3:15], payload[15:]
        try:
            return self._aead.decrypt(nonce, ciphertext, record_id.encode())
        except InvalidTag as exc:
            raise StorageError("The stored document failed its integrity check") from exc

    def seal(self, data: bytes, record_id: str) -> bytes:
        """Encrypt a small value (e.g. extracted text) for storage in the database."""
        nonce = secrets.token_bytes(12)
        return FORMAT_VERSION + nonce + self._aead.encrypt(nonce, data, record_id.encode())

    def unseal(self, payload: bytes, record_id: str) -> bytes:
        try:
            return self._aead.decrypt(payload[3:15], payload[15:], record_id.encode())
        except (InvalidTag, ValueError) as exc:
            raise StorageError("The stored value failed its integrity check") from exc

    def derive_key(self, purpose: bytes) -> bytes:
        """Independent subkey for another purpose (e.g. audit signatures)."""
        return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=purpose).derive(self._master_key)

    def fingerprint(self, bank_id: str, value: str) -> str:
        """Keyed, bank-scoped hash of an identifier: comparable within a bank, not reversible."""
        return hmac.new(self._fingerprint_key, f"{bank_id}:{value}".encode(), hashlib.sha256).hexdigest()

    def delete(self, bank_id: str, storage_key: str) -> None:
        self._path(bank_id, storage_key).unlink(missing_ok=True)


def _restrict(path: Path) -> None:
    # Best effort: POSIX permissions. On Windows, protect the folder with NTFS ACLs (see README).
    try:
        os.chmod(path, 0o700)
    except OSError:
        pass
