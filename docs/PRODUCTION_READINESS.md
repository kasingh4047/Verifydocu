# DocuVerify production readiness review

Review date: 2026-11-18 (end of Milestone 6). Scope: the backend API, verification
worker, customer portal and bank web application in this repository.

**Verdict: not yet ready for real customer data.** The controls below are implemented
and covered by automated tests, but the items under *Blocking before production* must be
closed, and an independent security assessment and legal/compliance sign-off are required.
Nothing in this repository certifies compliance with the DPDP Act, RBI KYC directions or
any other regulation.

Test baseline at review: 140 backend tests (unit, API, authorisation, tenant isolation,
migrations, OCR integration) and 13 Playwright browser tests, all passing.
Update (upload quality gate, revision `0009`): 153 backend and 14 browser tests, all passing.
Update (document type validation): 178 backend and 15 browser tests, all passing.

## Blocking before production

| # | Item | Why it matters | Suggested approach |
|---|---|---|---|
| 1 | Malware scanning and quarantine of uploads | Uploaded files are parsed and stored without antivirus scanning. | Scan in a quarantine step (e.g. ClamAV) before parsing; reject or hold infected files. |
| 2 | Sandboxed document parsing | PDF/image parsing and OCR run in the worker process. A parser exploit would reach the database and storage. | Run parsing/OCR in an isolated worker (separate container/user, no network, read-only inputs). |
| 3 | PyMuPDF licence | PyMuPDF is AGPL-3.0. | Buy a commercial licence or replace it (all use is in `file_inspection.py`, `ocr.py`, `exports.py`, `imaging.py`). |
| 4 | Database platform | SQLite serialises writes and is not encrypted. | Move to PostgreSQL with encryption at rest; port the audit triggers (provided in revision `0008`) and test the migrations on PostgreSQL. |
| 5 | Key management | The storage key comes from an environment variable. | Store it in a secrets manager/KMS; document rotation and re-encryption; back it up separately from data. |
| 6 | Multi-factor authentication | Staff sign in with a password only. | Add TOTP/WebAuthn for all bank roles, mandatory for admins. |
| 7 | Retention schedule | Retention defaults are placeholders. | Compliance must approve periods per purpose and jurisdiction before go-live. |
| 8 | Independent assessment | No external penetration test or privacy impact assessment yet. | Commission both; fix findings. |

## Controls in place

### Authentication and sessions
- scrypt password hashing; minimum length 12; generic failure messages.
- Opaque random session tokens in HttpOnly, SameSite=Strict cookies (`__Host-`, Secure in production); only SHA-256 digests stored; 1-24 h expiry; revocation on logout, password change, role change, deactivation and reset.
- Temporary passwords generated server-side, shown once, and must be changed before any other API is usable (enforced server-side).
- Failed sign-ins limited to 10 per client address and username per 15 minutes, shared across API processes (database-backed, keys hashed).
- Origin checks on every state-changing request (CSRF defence for cookie authentication).

### Authorisation and tenant isolation
- Role checks in the backend for every endpoint (Super Admin, Bank Admin, KYC Executive, KYC Reviewer, Auditor).
- All bank data queries use the authenticated user's bank; reviewers see only assigned requests. Tests cover cross-bank access for customers, requests, documents, verification, audit, reports, notifications and exports.
- The super admin provisions banks but cannot read any bank's KYC data; platform reports are aggregate counts only.
- Customer portal access is a time-limited, revocable link bound to one request; portal cookies never authenticate bank APIs.

### Workflow integrity
- A single transition table governs every status change; automation cannot approve or reject.
- Approval requires finished checks, accepted documents and no failed mandatory checks, or a documented override where the bank allows it.
- Optimistic locking (version numbers) prevents lost updates.

### Documents and data protection
- Uploads validated by content signature and full parsing, with size, page and pixel limits; server-generated names; path confinement; AES-256-GCM encryption at rest bound to the record ID.
- Previews are re-rendered server-side; documents are served with `nosniff`, sandbox CSP and `no-store`.
- Upload quality gate: blank, dark, low-resolution, blurry and (with OCR) unreadable uploads are flagged at upload, explained to the customer and block submission until replaced; so do uploads that are not the requested identity document type (heuristic classification of OCR text, not an authenticity check); unusable never-submitted uploads are deleted when replaced. Only submitted requests reach the review queue.
- Aadhaar numbers are never stored in full; extracted text is masked and encrypted; ID duplicates are compared via bank-scoped HMAC fingerprints.
- Exports are permissioned per bank, masked by default, CSV/Excel formula-injection-safe, and audited (including denials).
- Customer erasure needs a second administrator and respects the retention period; the retention job erases files, expires idle applications and purges old audit events.

### Audit
- Attributable, timestamped, outcome-tagged events with client IP for sign-in, data changes, document access, verification, decisions, exports, settings and administration; no passwords, tokens or document contents.
- HMAC signature on every event, verifiable on demand; database triggers block updates and premature deletion (SQLite in `0007`, PostgreSQL in `0008`).

### Operations
- Security headers on all API responses (`nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`, `Permissions-Policy`, restrictive CSP, COOP; HSTS in production).
- Request IDs (accepted from a trusted proxy or generated) returned in `X-Request-ID` and included in logs.
- Structured JSON logs to stdout with method, path (no query strings), status and duration. **The process supervisor must consume stdout**: an unread pipe eventually blocks request handling.
- Unhandled errors return a generic message with the request ID; details stay in the logs.
- `/api/health` (liveness) and `/api/health/ready` (database, schema revision, storage, worker; 503 when not ready).
- Background verification queue with atomic claiming, retries and crash recovery; a separate worker process is supported (`python -m app.worker`).
- Consistent online backups with integrity check and checksummed manifest (`python -m app.backup --target DIR`, `--verify FOLDER`); the storage key is never included.

## Deployment checklist

1. `DOCUVERIFY_ENVIRONMENT=production`; HTTPS only; same-origin reverse proxy serving the built frontend and `/api`.
2. Set `DOCUVERIFY_ALLOWED_ORIGINS` (HTTPS), `DOCUVERIFY_DATABASE_URL` and `DOCUVERIFY_STORAGE_DIR` outside the application directory, `DOCUVERIFY_STORAGE_KEY` from the secrets manager.
3. Restrict OS permissions on the database and storage directories to the service account.
4. Run `alembic upgrade head`; confirm `/api/health/ready` returns 200.
5. Run the verification worker as a separate, sandboxed process (`DOCUVERIFY_VERIFICATION_WORKER=off` on API processes).
6. Configure the proxy to add a CSP for the web application, forward a sanitised `X-Request-ID`, and avoid logging query strings.
7. Schedule `python -m app.retention --execute` and `python -m app.backup`; test restores regularly.
8. Ship stdout logs to central logging with retention and alerting on 5xx rates, failed sign-ins and integrity-check failures.
9. Configure bank settings (mandatory checks, override policy, download/export roles, retention) with compliance sign-off.

## Residual risks and limitations
- OCR and field extraction are heuristic; reviewers must compare values with the document image. No official (e.g. UIDAI or government database) verification is performed.
- Alteration indicators are weak signals and are presented as such.
- Face verification is disabled pending consent design, security controls and legal approval.
- Contact details (mobile, email) are not verified; DocuVerify sends no messages.
- Notifications are in-app only.
- Audit events created before revision `0007` are unsigned (reported as legacy).
