# DocuVerify

DocuVerify is a KYC request-management prototype. The bank portal supports
customer records, KYC requests with a role-controlled status workflow, and a
token-based customer onboarding portal with encrypted document upload and an
in-page document viewer, an automated verification engine (OCR, quality,
matching, duplicate and alteration checks) and a reviewer workspace, using React,
FastAPI, and SQLite. Automated results support human reviewers; they do **not**
establish identity. The application does not verify contacts, perform official
(e.g. UIDAI) verification, or provide production-grade security or regulatory
compliance. Use synthetic
data only.

## Architecture

- `backend/app/routers/`: health, authentication, platform, customer, request,
  and dashboard APIs.
- `backend/app/models/`: security, customer, request, and audit models.
- `backend/app/services/`: tenant-scoped queries and transactional workflows.
- `backend/app/security.py`: password hashing and role permissions.
- `backend/alembic/`: versioned migrations; `env.py` imports the model package
  so SQLAlchemy metadata is registered for autogeneration.
- `backend/tests/`: API, authorization, configuration, and migration tests.
- `backend/app/services/analytics.py`: read-only dashboard trends and performance metrics,
  scoped through the same query as the request APIs.
- `frontend/`: React/Vite/Material UI bank portal and browser tests.
  - `src/theme.js`: design tokens (palette, radius, elevation, validated chart colours) and the MUI theme.
  - `src/components/Shared.jsx`: shared UI kit (`KpiCard`, `SectionCard`, `StatusChip`, `MeterList`,
    `UnavailableNotice`, tables, dialogs, empty/error/loading states).
  - `src/components/Icon.jsx`: semantic icon names mapped to Lucide icons.
  - `src/components/dashboard/`: dashboard cards and the Recharts trend chart.
  - `src/services/`, `src/hooks/`: API clients and the `useApiResource` loading/error/retry hook.

Planned modules (verification queue, documents, reports, audit logs, settings) appear in the
sidebar as disabled "Soon" entries. The dashboard's verification-failure panel states that no
data exists until the verification engine is built; it never shows sample figures.
`/api/auth/me` also returns the user's `bank_name` (`null` for non-bank roles).

`GET /api/platform/banks` is restricted to `SUPER_ADMIN`. Bank API queries use
the authenticated user's bank and, for reviewers, their assignment. Customer
records are separate from customer login accounts. Customers act only through
onboarding links, which are bound to one request by a persisted token; portal APIs
never accept client-supplied request or bank IDs.

## Roles and intended permissions

| Role | Intended permissions and scope |
| --- | --- |
| `SUPER_ADMIN` | Platform administration, including listing banks; no automatic access to any bank's KYC requests or documents. |
| `BANK_ADMIN` | Manage customers and requests, assign executives and reviewers, set priority, issue/revoke onboarding links, and perform staff workflow transitions in their own bank. |
| `KYC_EXECUTIVE` | Same customer and request operations as a bank admin, except user administration, settings, erasure decisions and retention runs. |
| `BANK_REVIEWER` (shown as "KYC Reviewer") | View only requests assigned to them; approve, reject or request correction for assigned requests in `PENDING_REVIEW`. |
| `AUDITOR` | Read-only view of requests, history, dashboards, the audit log, settings and erasure requests in their bank; no customer directory, document images or extracted personal data; no mutations. |
| `CUSTOMER` | No bank-portal access. Customers use time-limited onboarding links instead of accounts. |

Bank-user administration, review decisions, consent, and uploads remain
unimplemented even if named in the future permission model. Access defaults to
deny for other roles or missing associations.

## Authentication and sessions

Accounts are locally provisioned; there is no public registration or default
account. Passwords must be at least 12 characters and at most 1024 UTF-8 bytes.
They are salted and hashed using Python's scrypt (`N=32768`, `r=8`, `p=1`).
Passwords and hashes are never returned by the API; session tokens are sent
only in HttpOnly cookies, not response bodies.

`POST /api/auth/login` takes JSON `username` and `password`, checks an exact
allowed `Origin`, and sets a random opaque, HttpOnly, SameSite=Strict cookie.
Only its SHA-256 digest and fixed expiry are stored in SQLite. Signing in again
rotates the presented session; `POST /api/auth/logout` checks the origin and
revokes it. Expired sessions are rejected and cleaned up during a later
successful login. The default lifetime is eight hours, bounded to 1-24 hours.
Disabled accounts cannot use existing sessions. Login failures return generic
credential errors.

In production the cookie is Secure and uses the `__Host-` prefix; HTTPS and a
same-origin reverse proxy are required. Every future state-changing
cookie-authenticated endpoint must enforce the same origin check and define
its CSRF protection. No CORS access is enabled. Non-browser API clients must
send the configured `Origin` on login and logout. The cookie is a bearer
credential: keep it out of logs and client-side storage.

## Setup

Requirements: Python 3.11+ (tested with 3.13), Node.js 20.19+, 22.12+, or
newer, and npm. Playwright browser tests need Chromium. Pillow, PyMuPDF and
cryptography, OpenCV (headless) and NumPy are installed with the backend.
Tesseract OCR 5 is a separate system install (Apache-2.0), e.g.
`winget install UB-Mannheim.TesseractOCR`; it is found on `PATH`, in the default
Windows folders, or via `DOCUVERIFY_TESSERACT_CMD`. Without it, digital PDFs are
still read from their text layer and image documents are routed to manual review.
Face models are not installed.

From the project root in PowerShell:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".\backend[dev]"
Set-Location backend
..\.venv\Scripts\python.exe -m alembic upgrade head
..\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --no-access-log
```

In a second window:

```powershell
Set-Location frontend
npm.cmd ci
npm.cmd run dev
```

Vite proxies `/api` to `http://127.0.0.1:8000`. Configure an equivalent
same-origin proxy in deployment; `vite preview` is not a production server.
Open the Vite URL and choose **Bank sign in**. Provision a bank administrator
and optionally a bank reviewer with the CLI first; sign in using that username
and password. Avoid access logging of query strings, which may contain
customer search terms.
The public health endpoint `/api/health` reports process availability;
`/api/health/ready` checks the database, schema revision, storage and worker.

### Configuration

[`.env.example`](.env.example) lists supported environment variables. The
application reads **process environment variables** and does not automatically
load `.env` files. Set them in the shell or through the deployment's secret and
configuration system; do not commit real configuration or credentials.

| Variable | Development default | Validation |
| --- | --- | --- |
| `DOCUVERIFY_ENVIRONMENT` | `development` | `development` or `production`. |
| `DOCUVERIFY_DATABASE_URL` | Absolute SQLite URL for `backend/docuverify.db` | Absolute local SQLite file URL; production file must be outside the project directory. |
| `DOCUVERIFY_ALLOWED_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | Comma-separated exact HTTP(S) origins without paths; production requires HTTPS. Include the browser's actual origin and port. |
| `DOCUVERIFY_SESSION_HOURS` | `8` | Integer from 1 through 24. |
| `DOCUVERIFY_ONBOARDING_TOKEN_HOURS` | `72` | Integer from 1 through 336 (14 days). |
| `DOCUVERIFY_STORAGE_DIR` | `<project>/private-storage` | Absolute path; must be outside the project in production. |
| `DOCUVERIFY_MAX_UPLOAD_MB` | `10` | Integer from 1 through 25. |
| `DOCUVERIFY_STORAGE_KEY` | *(none)* | Base64 of 32 random bytes. Required in production. |

For example, set `$env:DOCUVERIFY_ALLOWED_ORIGINS = "http://localhost:5173"`
before starting the API and before running commands that need the same
configuration. Invalid settings fail application startup and migration
commands. The development defaults are not production security settings.
Production configuration validation does not make the application production
ready. File permissions, HTTPS, proxy configuration, and encryption are
operator responsibilities and are not implemented here.

### Local account provisioning

After applying migrations, from `backend/`:

```powershell
..\.venv\Scripts\python.exe -m app.cli create-bank --name "Example Bank"
..\.venv\Scripts\python.exe -m app.cli create-user --username platform-admin --role SUPER_ADMIN
..\.venv\Scripts\python.exe -m app.cli create-user --username bank-admin --role BANK_ADMIN --bank-id <bank-id>
..\.venv\Scripts\python.exe -m app.cli create-user --username bank-reviewer --role BANK_REVIEWER --bank-id <bank-id>
```

Replace `<bank-id>` with the ID printed by `create-bank`. Passwords are prompted
twice without echo, not passed on the command line. Usernames are normalized
to lowercase and must contain 3-150 ASCII letters, digits, dots, underscores or
hyphens. `BANK_ADMIN` and `BANK_REVIEWER` require an existing bank ID;
`SUPER_ADMIN` and `CUSTOMER` must not have one. Restrict command and database
access to trusted operators. CLI provisioning is not an end-user onboarding
workflow.

### Database and migrations

Run Alembic explicitly before starting a changed application:

```powershell
..\.venv\Scripts\python.exe -m alembic upgrade head
..\.venv\Scripts\python.exe -m alembic check
```

The initial revisions remain intact. Revision `0002_security` adds banks,
users, and revocable sessions. Revision `0003_bank_kyc` adds bank-scoped
customers, KYC requests, and audit events, with a unique per-bank mobile
constraint and a composite customer/bank foreign key. SQLite foreign keys
are enabled on every application and migration connection. Sessions use
explicit commits for changes and rollback on failure when closed. Migration
downgrades can delete security data; back up and review before any downgrade.
Import future models in `backend/app/models/__init__.py`, generate a revision,
review its operations and data-preservation strategy, and test upgrades from
the previous revision. SQLite is local but **not encrypted** by this project.
Do not treat ignoring database files in Git as access control.

## Data protection and future storage design

The database stores bank names, account usernames, roles, password hashes,
session-token digests and expiry, customer names, mobile numbers, optional
email, birth date and address, and request metadata and remarks. These can be
personal information. Since Milestone 2 it also stores customer-declared details
and consent records; since Milestone 3, encrypted identity documents and their
metadata. No biometric data or KYC verification results are stored. Do not enter
document numbers or sensitive contents in remarks or comments.

Future collection must be limited to approved, necessary identity and bank
matching fields, request status, consent evidence, document metadata, and
review decisions. The specific fields and lawful basis require approval before
collection. Documents and any derived images would be stored in a private local
directory outside the application tree and web root, with restrictive OS
permissions and encryption at rest and in backups. Do not mount that directory
as static content. Access must go through authenticated, authorized,
tenant-and-owner-scoped application services, with audited access. Neither
original documents nor biometric data may be transmitted to external AI
services. Capture explicit, purpose-specific consent, including policy version,
timestamp, actor and request reference, before processing; withdrawal handling
must be designed and enforced.

Retention periods for completed, failed, abandoned, and incomplete requests
must be approved for each purpose and jurisdiction **before real data is
collected**. Until then use synthetic data only and remove development data
when no longer needed. The future deletion process must cover originals,
extracted fields, derived images, biometric templates, temporary files, and
backups according to their approved schedules, with documented legal holds and
an auditable outcome. Failed or incomplete requests must not be retained
indefinitely; a separately approved expiry and cleanup workflow is required.
Avoid persisting biometric templates unless strictly necessary and explicitly
approved; isolate, encrypt, limit access, and delete them on schedule.

## Verification engine (Milestone 4)

On every customer submission the request moves `DOCUMENTS_SUBMITTED` →
`VERIFICATION_IN_PROGRESS` and one job per current document version is queued in
`verification_jobs`. The API responds immediately; a worker processes the queue:
a background thread in the API process (`DOCUVERIFY_VERIFICATION_WORKER=thread`,
default) or separate processes (`=off` on the API, then `python -m app.worker`;
`--once` drains and exits). Jobs are claimed atomically, retried up to 3 times,
then marked `FAILED` with a manual-review result; jobs left `RUNNING` for 15
minutes after a crash are re-queued at worker start. When all jobs finish,
application-level checks run and, if a reviewer is assigned, the request moves to
`PENDING_REVIEW`. **Automation can never approve or reject**: the workflow table
gives the `SYSTEM` actor no route to `APPROVED` or `REJECTED`, and reviewer
document decisions are never overwritten.

Checks (`backend/app/verification/checks.py`) are independent functions in a
registry; each returns a check ID, name, status (`PASSED`, `FAILED`, `WARNING`,
`MANUAL_REVIEW`, `NOT_APPLICABLE`), confidence where meaningful, extracted and
expected values, a mismatch flag, a failure reason and a timestamp:

| Group | Checks |
| --- | --- |
| Image quality (OpenCV) | Resolution, blur (Laplacian variance), brightness/contrast, orientation (Tesseract OSD), cropping/boundaries. Not applicable to digital PDFs. |
| Text extraction | PDF text layer when present, otherwise Tesseract on preprocessed images (upscale, denoise, Otsu threshold, rotation correction); document-type confirmation (unsupported/wrong document → manual review). |
| Field validation | Expected fields per type, PAN/voter/licence formats with OCR-confusion correction, Aadhaar Verhoeff checksum, passport MRZ check digits, expiry (expired → failed, within 30 days → warning), address-proof recency, implausible dates. |
| Data matching | Name (order-insensitive similarity; ≥90% pass, ≥75% warning) and date of birth against both the customer-declared details and the bank record, with explanations. |
| Duplicate detection | Identical file or same ID number on another customer's application **in the same bank**; similar customers (name + DOB); other open requests for the customer. Never across banks. |
| Alteration indicators | Editing software in image/PDF metadata, PDF incremental saves and modification dates, JPEG error-level analysis. Reported as warnings and explicitly **not** as proof of tampering. |
| Biometrics | Face verification is disabled and reported as not applicable. |

Thresholds live in `backend/app/verification/rules.py`. Document status after
processing: any failed check → `VERIFICATION_FAILED`, any manual-review result →
`PENDING_REVIEW`, otherwise `PROCESSED`. Results never block the request from
reaching a reviewer.

**Privacy**: extracted text is stored encrypted (AES-GCM, document storage key)
with Aadhaar-like 12-digit numbers masked first; Aadhaar numbers appear only as
`XXXX XXXX 1234` and are never stored in full. ID numbers are compared across a
bank only as HMAC fingerprints (HKDF subkey of the storage key, bank-scoped).
Viewing extracted text is audited. Auditors see check outcomes and reasons but no
extracted personal values, document images or text. Extraction is heuristic and
OCR can misread; reviewers must compare against the document image. No official
UIDAI or government database verification is performed.

**Reviewer workspace** (`/bank/requests/{id}/workspace`): document preview (zoom,
rotate, pages) beside tabs for checks (with a needs-attention summary), field
comparison (document vs customer-declared vs bank record, mismatches highlighted),
extracted text, document decision and comments, and job history; plus the request
decision actions and a re-run control. It refreshes automatically while checks run.

| API | Access |
| --- | --- |
| `GET /api/kyc-requests/{id}/verification` | Bank users (scoped); values hidden for auditors. |
| `POST /api/kyc-requests/{id}/verification/rerun` | Staff or the assigned reviewer, after submission and before a decision. |
| `GET /api/documents/{id}/text` | Staff or assigned reviewer; redacted text; audited. |

SQLite serialises writes; the in-process worker is suitable for development and
small deployments. Higher volumes need PostgreSQL and separate worker processes.

## Review, audit and compliance (Milestone 5)

**Review policy** (`backend/app/services/review.py`). Approval requires: automated
checks finished for every current document version, every required document
accepted by the reviewer, and no `FAILED` result among the bank's *mandatory checks*
(configurable). A mandatory-check failure may be overridden only when the bank
allows overrides and the reviewer records a justification of at least 20 characters;
missing or unaccepted documents can never be overridden. Rejections and correction
requests need a reason of at least 10 characters. Every decision is stored in
`review_decisions` (reviewer, reason, override, overridden checks) and audited.
The generic status endpoint applies the same policy without an override path; the
`/decision` endpoint supports overrides. Internal request comments are never shown
to customers.

**Verification queue** (`/bank/queue`): views for pending review, failed checks,
flagged, correction requested, high priority, unassigned, assigned to me and all
open, with counts, search, priority filter, sorting (priority, waiting time, check
issues, due date), pagination, and inline reviewer and priority changes for staff.
Requests carry `status_changed_at` and denormalised `checks_failed` /
`checks_flagged` counters (refreshed when verification completes) so the queue
filters and sorts in SQL.

**Audit log.** Events cover sign-in (success, failure, rate-limited), sign-out,
password changes and resets, user creation, role changes, deactivation, settings
changes (old and new values; settings hold no personal data), customer and request
changes, onboarding links, uploads, document views, downloads and text views,
verification, review decisions and comments, erasure, retention runs and integrity
verification. Each event records actor, bank (null for platform-level events),
action, entity, timestamp, outcome (`SUCCESS`, `FAILURE`, `DENIED`), client IP and
non-sensitive details; never passwords, tokens or document contents. Failed
sign-ins for unknown usernames are recorded without the username.

Tamper resistance: each event is signed on insert with an HMAC (key derived from the
storage key via HKDF; never stored in the database), and `POST
/api/audit-events/verify` recomputes the signatures. SQLite triggers refuse every
`UPDATE` and any `DELETE` newer than the bank's retention purge boundary; the ORM also
refuses updates. Events created before revision `0007_compliance` are reported as
legacy (unsigned). Bank admins and auditors see their bank's events; the super admin
sees platform events only. PostgreSQL deployments need equivalent triggers or a
database role without `UPDATE`/`DELETE` on the table.

**Sign-in protection**: 10 failed sign-ins per client address and username within
15 minutes block further attempts (including correct passwords) for the rest of the
window. This uses the in-process limiter; see the production notes.

**Users and banks.** Bank admins create users (any bank role), change roles,
deactivate and reactivate them, and reset passwords at Settings, Users and roles.
Temporary passwords are generated by the server, shown once, and must be changed at
first sign-in; until then every other API returns 403. Role changes, deactivation
and resets revoke the user's sessions. A bank always keeps an active administrator,
and administrators cannot demote or deactivate themselves. The super admin
(`/platform`) creates banks and their first administrator but has no access to any
bank's KYC data. The CLI remains available and its actions are audited.

**Compliance settings** (per bank): mandatory checks, override permission, review time limits,
name-matching thresholds, expiry warning, address-proof age, roles allowed to
download original documents and to export data, export masking, and retention
periods (document files after closure, KYC records before erasure, audit events,
idle-application expiry). Defaults are placeholders: set them from the bank's
approved retention schedule.

**Customer erasure** (designed with the DPDP Act's erasure right in mind). Staff
record the request from the customer page; a *different* administrator approves it
(enforced in code and by a database constraint). Approval is refused while the
customer has open applications. If a decided application is within the KYC record
retention period, erasure is scheduled for when it ends. Erasure deletes document
files and extractions, customer-entered details and onboarding links, clears
extracted values and free-text notes, and replaces the customer's personal fields;
pseudonymous references and the audit trail (which holds no personal data) remain.

**Retention run** (Settings, Retention run, or scheduled
`python -m app.retention [--bank ID] --execute`; preview without `--execute`):
erases document files of applications closed longer than the document retention
period, cancels applications idle in a customer-waiting status beyond the expiry
period (as `SYSTEM`, revoking links), purges audit events past their retention (by
setting the purge boundary the trigger enforces), and completes erasures that have
become eligible. Each run is audited.

These are configurable controls designed with DPDP and RBI KYC practice in mind.
They do not constitute or certify regulatory compliance.

| API | Access |
| --- | --- |
| `GET /api/review-queue` | Bank users (scoped). |
| `GET /api/kyc-requests/{id}/review`, `POST .../decision`, `POST .../comments` | Policy, decisions and comments; decisions by the assigned reviewer; comments by staff or the assigned reviewer. |
| `GET`/`PUT /api/settings` | Read: bank users; update: bank admin. |
| `GET`/`POST /api/users`, `PATCH /api/users/{id}`, `POST .../reset-password` | Bank admin. |
| `POST /api/auth/password` | Signed-in user. |
| `GET /api/audit-events`, `POST /api/audit-events/verify` | Bank admin and auditor (bank scope); super admin (platform scope). |
| `GET`/`POST /api/compliance/erasure-requests`, `POST .../{id}/decision` | List: admin, auditor; request: staff; decide: a different admin. |
| `POST /api/compliance/retention-run` | Bank admin (`execute` false = preview). |
| `GET`/`POST /api/platform/banks`, `POST /api/platform/banks/{id}/admins` | Super admin. |

## Reports, notifications and operations (Milestone 6)

**Reports** (`/bank/reports`; bank admins, KYC executives and auditors): for a date
range (default 30 days, at most two years) with status and priority filters,
calculated from the database: totals, open, approved, rejected, failed and flagged
verification, approval rate, decisions and overrides; processing time (creation to
decision, submission to ready-for-review, reviewer time: count, average, median,
90th percentile, from the audit trail); daily or monthly trend; status breakdown;
document-wise results; checks with issues (applications affected); reviewer
productivity. The super admin's platform page shows bank-wise aggregate counts only.

**Exports** (`GET /api/reports/export?dataset=summary|requests|audit&format=csv|xlsx|pdf`):
allowed for the roles in the bank's export settings (the audit log only for admins
and auditors). Customer names and mobile numbers are masked unless the bank turns
masking off *and* the requester is a bank admin. CSV/Excel cells starting with
`= + - @` are neutralised. Excel files are generated with the standard library; PDFs
with PyMuPDF (applications PDF limited to 1,000 rows; exports to 50,000). Every
export, and every denied attempt, is audited.

**Notifications**: in-app, per user, created in the same transaction as the change:
new assignment, documents submitted (assigned executive or creator), review pending
(assigned reviewer, when checks finish), correction required, approved and rejected.
Messages carry request references, not customer data; the user who acted is not
notified. Unread, read and archived states; the bell polls every 30 seconds.

**Operations**
- Security headers on every API response and HSTS in production; `X-Request-ID` on
  every response.
- JSON request logs to stdout (method, path without query string, status, duration,
  request ID). The process supervisor **must** consume stdout.
- Unhandled errors return a generic message with the request ID.
- `GET /api/health/ready` reports database, schema revision, storage and worker
  status (503 when not ready).
- Sign-in and portal-token rate limits are stored in the database, so they apply
  across API processes; keys are hashed.
- `python -m app.backup --target DIR` takes a consistent online database backup with
  an integrity check plus an archive of the (still encrypted) document files and a
  checksummed manifest; `--verify FOLDER` re-checks a backup. The storage key is
  never included: back it up separately. Restore steps are in `app/backup.py`.
- Revision `0008_operations` adds notifications and rate-limit tables, and installs
  the audit immutability triggers on PostgreSQL.

See `docs/PRODUCTION_READINESS.md` for the production readiness review, deployment
checklist and the items that must be closed before handling real customer data.

| API | Access |
| --- | --- |
| `GET /api/reports`, `GET /api/reports/export` | Bank admin, KYC executive, auditor (exports per bank settings). |
| `GET /api/platform/reports` | Super admin (aggregates only). |
| `GET /api/notifications`, `POST .../{id}/read|unread|archive`, `POST .../read-all` | Signed-in bank user (own notifications). |
| `GET /api/dashboard/check-failures` | Bank users (role-scoped). |
| `GET /api/health/ready` | Public readiness probe (component status only). |

## Upload quality gate

Every upload (customer portal or bank staff) is quality-checked in the upload request
itself, so an unusable document is caught while the customer is still on the page:

- **Checks** (`app/verification/quality.py`): blank or almost empty, too dark, resolution
  too low, too blurry (the same OpenCV measurements and per-bank thresholds as the
  verification engine), and readability via OCR when Tesseract is installed. Digital PDFs
  with a text layer pass without image checks. OCR adds about 1.5 s to an image upload.
- **Result** is stored on the version (`quality_status` PASSED / WARNING / FAILED and
  customer-facing reasons, revision `0009_upload_quality`) and returned in the portal and
  staff document APIs. The customer sees the reason and how to fix it under the document.
- **FAILED blocks submission.** The document counts as missing (`missing_documents`, plus
  `quality_failed_documents`), *Continue* and *Submit* stay disabled, and the API refuses
  submission (409, audited as `SUBMISSION_BLOCKED`). Replacing the document re-runs the
  check; the unusable, never-submitted upload is then deleted (audited).
- **Uploads made before the gate existed** (quality not assessed) are checked when the
  customer submits; if one fails, the portal returns the customer to the documents step.
- WARNING (e.g. slightly blurred) is advice only and does not block.
- Without Tesseract, readability is not assessed at upload (the result says so); the
  verification engine still reports OCR problems to the reviewer.

**Document type check.** For PAN, Aadhaar, Passport, Driving Licence and Voter ID slots, the
upload's text (PDF text layer, plus OCR of the rendered pages for scanned or unidentified
PDFs) is classified by `app/verification/classify.py`. Each type is scored from several
signals: headings and labels, identifier formats (strict checks via the existing extractors,
plus looser formats such as masked Aadhaar numbers) and supporting fields (name, date of
birth, gender...). A number pattern alone never identifies a type. Outcomes:

| Outcome | Customer sees | Blocks submission |
| --- | --- | --- |
| Selected type confirmed | "PAN card detected successfully." | No |
| Another type detected | "This appears to be a passport, not an Aadhaar card. Please upload your Aadhaar card." | Yes |
| Clearly read, no sign of any ID document | "This is not a PAN card. Please upload your PAN card." | Yes |
| Too few or conflicting signals | "We could not confidently identify this document. Please upload a clearer, complete copy..." | Yes |
| OCR could not read it | "We could not read the document. Please check the image quality..." (never "wrong document") | Yes |

Thresholds are `Rules.type_match_score`, `type_margin`, `type_clear_text_confidence` and
`type_clear_text_words`. Each attempt is logged (`docuverify.classification`: selected and
detected type, outcome, confidence, OCR status, signal names; no document values).
Address proof is recognised but not enforced (acceptance is bank policy). OCR now retries
other orientations when a page reads poorly, deskews small tilts and lifts low contrast.
`tests/fixtures/synthetic_25` holds the 25-case synthetic dataset used as a regression set;
results on synthetic mockups do not measure accuracy on genuine documents.

The gate is a usability check, not identity verification: passing it, including the type
check, says nothing about whether a document is genuine or officially issued, and it never
approves or rejects a customer.

**Review queue** (`/api/review-queue`): every view now contains only submitted requests
(`DOCUMENTS_SUBMITTED`, `VERIFICATION_IN_PROGRESS`, `PENDING_REVIEW`). Requests waiting for
the customer (including ones sent back for correction) stay on the Requests page. The
`correction` view now lists requests the customer **resubmitted** after a correction.

**Review SLA** (`app/services/sla.py`, revision `0010_review_sla`): each submitted request gets a
review deadline from its priority. Defaults are Urgent 4 h, High 8 h, Normal 24 h and Low 72 h;
bank admins change them under Settings, Review time limits. Hours are elapsed time, so nights,
weekends and holidays count. The clock starts when the customer submits (waiting for a reviewer to
be assigned counts) and restarts on resubmission after a correction. Changing the priority
recalculates the deadline; changing the settings affects new submissions only. Requests show as
`ON_TIME`, `DUE_SOON` (last quarter of the limit) or `OVERDUE`, and the queue has `overdue` and
`due_soon` views and a `deadline` sort. There are no SLA alerts or on-time reports yet.

**Automatic reviewer assignment** (`app/services/assignment.py`, revision `0011_auto_assignment`):
when a customer submits, the request goes to the bank's reviewer with the fewest open requests
(ties go by username). Only active, available reviewers who have replaced their temporary password
are considered. It is on by default; bank admins turn it off under Settings, Reviewer assignment.
Reviewers switch between Available and Away in the profile menu, and admins can do it for them under
Settings, Users and roles. Going away stops new requests only; requests already held stay with the reviewer.
A request that already has an active reviewer keeps them, including after a correction. If nobody is
available, the request waits as unassigned and the verification worker assigns it later (about every
30 seconds when idle). A request staff unassigned after submission is left for staff. Each automatic
choice is audited as `REVIEWER_ASSIGNED` by `SYSTEM` and the reviewer is notified.

**Periodic re-KYC** (`app/services/rekyc.py`, revision `0012_periodic_rekyc`): each approval sets the
customer's next due date from their risk level. Defaults are High 2, Medium 8 and Low 10 years, and
customers start as Medium until staff set a level on the customer page. Bank admins change the years
under Settings, Periodic re-KYC; saving recalculates every due date from the last approval. The Re-KYC
page (bank admins and KYC executives) lists active customers who are overdue or due within 60 days
(configurable). Starting re-KYC creates a request for the same documents as the last approved one and
a customer link, then the usual checks, reviewer assignment and review SLA apply. A customer can have
only one open request when re-KYC starts. Starts and risk changes are audited as `REKYC_STARTED` and
`CUSTOMER_RISK_CHANGED`. Not included: messages to customers, a "nothing has changed" declaration,
prefilled details, updating the customer record from the new submission, or account restrictions.
The default periods are placeholders for the bank's compliance team to confirm.

## Upload security: outstanding before real data

Implemented in Milestone 3: type, signature and content validation; streaming size
limits; page, pixel and decompression limits; random server-side names; traversal
confinement; encryption at rest; authorized and audited access; server-rendered
previews. **Not implemented: malware scanning and quarantine.** The original
design required these before uploads handle real data. Until a scanner (for
example ClamAV through a quarantine step) is integrated and tested, uploads must be
used with synthetic files only. Parsing untrusted PDFs in the API process is also a
risk; isolating parsing in a sandboxed worker is planned with background
processing (Milestone 4/6).

## KYC workflow (Milestone 2)

Statuses: `DRAFT`, `INITIATED`, `AWAITING_DOCUMENTS`, `DOCUMENTS_SUBMITTED`,
`VERIFICATION_IN_PROGRESS`, `PENDING_REVIEW`, `CORRECTION_REQUIRED`, `APPROVED`,
`REJECTED`, `CANCELLED`. Every status change goes through
`backend/app/services/workflow.py`, which defines who may make each move:

| From | To | Actor |
| --- | --- | --- |
| `DRAFT` | `INITIATED`, `CANCELLED` | Staff (admin/executive) |
| `INITIATED` | `AWAITING_DOCUMENTS` (automatic when a link is issued), `CANCELLED` | Staff |
| `AWAITING_DOCUMENTS` | `DOCUMENTS_SUBMITTED` | Customer (portal) |
| `AWAITING_DOCUMENTS` | `CANCELLED` | Staff |
| `DOCUMENTS_SUBMITTED` | `VERIFICATION_IN_PROGRESS`, `PENDING_REVIEW` | Staff or system |
| `DOCUMENTS_SUBMITTED` | `CORRECTION_REQUIRED` | Staff or assigned reviewer |
| `DOCUMENTS_SUBMITTED` | `CANCELLED` | Staff |
| `VERIFICATION_IN_PROGRESS` | `PENDING_REVIEW` | Staff or system |
| `VERIFICATION_IN_PROGRESS` | `CORRECTION_REQUIRED` | Staff or assigned reviewer |
| `VERIFICATION_IN_PROGRESS` | `CANCELLED` | Staff |
| `PENDING_REVIEW` | `APPROVED`, `REJECTED`, `CORRECTION_REQUIRED` | Assigned reviewer only (subject to the review policy) |
| `PENDING_REVIEW` | `CANCELLED` | Staff |
| `DRAFT`, `INITIATED`, `AWAITING_DOCUMENTS`, `CORRECTION_REQUIRED` | `CANCELLED` | Staff, or system (retention expiry of idle applications) |
| `CORRECTION_REQUIRED` | `DOCUMENTS_SUBMITTED` | Customer |
| `CORRECTION_REQUIRED` | `CANCELLED` | Staff |

Rejection and correction require a reason; correction reasons are shown to the
customer, rejection reasons are not. A reviewer must be assigned before
`PENDING_REVIEW`. Automated processing (`SYSTEM`) can never approve or reject.
Cancelling revokes any active onboarding link. Each API response includes
`allowed_transitions` for the signed-in user so the UI only offers permitted actions.

Revision `0004_kyc_management` migrated old statuses (`CREATED`→`INITIATED`,
`AWAITING_CUSTOMER`→`AWAITING_DOCUMENTS`, `IN_PROGRESS`→`VERIFICATION_IN_PROGRESS`,
`UNDER_REVIEW`→`PENDING_REVIEW`, `COMPLETED`→`APPROVED`) in requests and audit
history, added customer references (`CUS-XXXXXXXX`), request references
(`KYC-YYMMDD-XXXXXX`), priority (`LOW`/`NORMAL`/`HIGH`/`URGENT`), executive
assignment, the new roles, onboarding links and applicant submissions. Its
downgrade maps statuses back and refuses to run while executive/auditor
accounts or customer-actor audit events exist, rather than deleting them.
SQLite migrations run with foreign keys disabled (required to rebuild referenced
tables) and verify `PRAGMA foreign_key_check` before finishing.

## Customer onboarding portal

Staff issue a link from the request page (`/onboard#token=...`). The token is
256 bits from `secrets`; only its SHA-256 digest is stored, and it is shown once.
Issuing a new link revokes the previous one; links can be revoked explicitly and
expire after `DOCUVERIFY_ONBOARDING_TOKEN_HOURS` (default 72). DocuVerify does not
send the link; share it through an approved channel.

The token travels in the URL fragment, which is not sent to servers or logged.
The portal exchanges it (`POST /api/portal/session`, origin-checked, rate limited
to 20 attempts per 5 minutes per client address) for an HttpOnly, SameSite=Strict
cookie (`__Host-` prefixed and Secure in production) and removes it from the address
bar. The portal cookie authenticates only `/api/portal/*` for that one request;
it never authenticates bank APIs, and bank sessions never authenticate the portal.

Customers enter their name, date of birth, optional email and address. These are
stored separately from the bank's customer record (`applicant_submissions`) for
later comparison. Submission requires explicit consent; the consent version and
timestamp are recorded and audited. The portal shows a masked mobile number and
customer-friendly status, and never shows staff names, remarks, internal IDs or
rejection reasons. Submission requires details, consent and every requested
document (see Document management).

## Document management (Milestone 3)

Supported document types: PAN Card, Aadhaar Card, Passport, Driving Licence,
Voter ID and Address proof. Each requested type is a *document* on the request;
every upload creates an immutable *version*. Document statuses: `UPLOADED`,
`PROCESSING`, `PROCESSED`, `VERIFICATION_FAILED`, `PENDING_REVIEW` (set by
processing, Milestone 4), and `ACCEPTED`, `REJECTED`, `RESUBMISSION_REQUIRED`
(set by the assigned reviewer; rejection and resubmission require a comment, and
resubmission comments are shown to the customer).

**Upload validation** (`backend/app/file_inspection.py`): PDF, JPEG and PNG only,
identified by file signature, then fully parsed; the extension and declared MIME
type must agree with the content. Rejected: empty, malformed, password-protected
or encrypted PDFs, PDFs over 20 pages, images under 200 px per side, and images
over 40 megapixels (decompression-bomb guard). Size is limited to
`DOCUVERIFY_MAX_UPLOAD_MB` (default 10) while streaming, before parsing. Files are
sent as the raw request body (`X-File-Name` header, URL-encoded), so no multipart
parser is needed. The same exact file cannot be uploaded twice in one request.
Accepted documents cannot be replaced.

**Storage** (`backend/app/storage.py`): files are stored under
`DOCUVERIFY_STORAGE_DIR` (default `private-storage/` in development; must be outside
the project in production) in per-bank folders with random server-generated names;
user-supplied names are display-only and sanitized. Every path is checked to stay
under the storage root. Contents are encrypted with AES-256-GCM using
`DOCUVERIFY_STORAGE_KEY` (required in production; development generates a local
key file inside the storage folder, which is **not** suitable for real data), with
the version ID bound as associated data. Writes are atomic. On Windows, restrict
the storage folder with NTFS permissions to the service account; POSIX permissions
are set to `0700`/`0600` where supported. Back up the key separately from the files:
losing it makes the documents unrecoverable.

**Access**: previews are always re-rendered server-side to PNG (PDF pages at up to
144 dpi; images re-encoded without metadata), so PDF scripts and embedded content
never reach the browser. Document responses send `Cache-Control: no-store`,
`X-Content-Type-Options: nosniff` and a sandboxing CSP.

| Role | Metadata | Preview | Download original | Decide | Comment | Upload |
| --- | --- | --- | --- | --- | --- | --- |
| Bank admin | Yes | Yes | Yes | No | Yes | While awaiting documents |
| KYC executive | Yes | Yes | No | No | Yes | While awaiting documents |
| KYC reviewer (assigned) | Yes | Yes | Yes | Yes, after submission | Yes | No |
| Auditor | Yes | No | No | No | No | No |
| Customer (portal) | Own documents | Own current upload | No | No | No | While awaiting documents or correction |

Uploads, views (once per opened version), downloads, decisions, comments and
deletions are audited; audit details record category, version, type and size,
never file names or contents. The request timeline shows document activity except
routine views. **Retention**: a version can be deleted (file erased, record kept
with `deleted_at`) only while uploads are open and only if it has never been
submitted. Submitted versions are retained as evidence; purging them belongs to the
retention policy (Milestone 5).

**Licensing**: PDF parsing and rendering use PyMuPDF, which is AGPL-3.0 (commercial
licences are sold by Artifex). Confirm licensing before commercial distribution;
all PyMuPDF use is isolated in `file_inspection.py` so it can be replaced (for
example with pypdfium2).

## Bank workflow and APIs

Staff (bank admins and KYC executives) manage customers and requests. Requests
name one or more of PAN Card, Aadhaar Card, Passport, Driving Licence, Voter ID
or Address proof, and may create the customer inline in the same transaction.
Mobile numbers accept Indian 10-digit or `+91` format, normalize to `+91` plus 10
digits, and must be unique per bank. Email is optional and may be shared;
validation is local and does not check DNS. Matching names or emails produce a
reviewable warning in the customer form; only an exact mobile duplicate is
blocked. Contact details are unverified. Inactive customers cannot receive new
requests. Customer lists show each customer's latest KYC status and can be
filtered by record status and KYC status and sorted by name, reference or date;
request lists filter by status, priority, assignment, customer and date and sort
by reference, priority, status, due date or creation date.

New requests start in `INITIATED` (or `DRAFT` when saved as a draft). Request
details can be edited only in `DRAFT` or `INITIATED`. Assignment and priority can
change until the request is closed; a request in `PENDING_REVIEW` must keep a
reviewer. Audit events record field names and status/assignment changes, not
customer data or remarks. Pending dashboard counts include `DRAFT`, `INITIATED`,
`AWAITING_DOCUMENTS` and `CORRECTION_REQUIRED`; cancelled requests count only in
the total. Reviewer dashboards and lists include only assigned requests.
Timestamps are stored and displayed in UTC.

All mutation requests require an allowed `Origin`; request and customer updates
also require the version returned by the API to reject stale changes. Bank
data is never selected by a caller-provided bank ID.

| API | Access and operation |
| --- | --- |
| `POST /api/auth/login`, `POST /api/auth/logout`, `GET /api/auth/me` | Existing session authentication. |
| `GET /api/platform/banks` | Platform admin bank list. |
| `GET /api/customers`, `POST /api/customers` | Bank admin list/search/paginate and create. |
| `GET /api/customers/duplicates` | Bank admin potential duplicate lookup. |
| `GET /api/customers/{id}`, `PUT /api/customers/{id}` | Bank admin customer details and update. |
| `GET /api/kyc-requests`, `POST /api/kyc-requests` | Scoped list/search/filter/paginate; admin create. |
| `GET /api/kyc-requests/reviewers` | Bank admin active reviewer list. |
| `GET /api/kyc-requests/{id}`, `GET /api/kyc-requests/{id}/history` | Scoped request details and audit history. |
| `PUT /api/kyc-requests/{id}` | Bank admin request update. |
| `POST /api/kyc-requests/{id}/assign`, `/status`, `/cancel` | Bank admin assignment and controlled transitions. |
| `GET /api/kyc-requests/executives` | Staff: active KYC executives in the bank. |
| `POST /api/kyc-requests/{id}/assign-executive`, `/priority` | Staff: executive assignment and priority. |
| `GET /api/kyc-requests/{id}/applicant` | Bank users (scoped): customer-submitted details. |
| `GET`/`POST /api/kyc-requests/{id}/onboarding-link`, `POST .../revoke` | Staff: link status (never the token), issue (token returned once), revoke. |
| `POST /api/portal/session`, `/session/end` | Customer: exchange a link token for a portal cookie; end it. |
| `GET /api/portal/application`, `PUT .../details`, `POST .../submit` | Customer: view, save details, submit with consent. |
| `GET /api/kyc-requests/{id}/documents`, `POST .../documents/{category}` | Requested documents (scoped); staff upload on the customer's behalf (raw body). |
| `GET /api/documents/{id}` | Document detail with versions and comments. |
| `GET /api/documents/{id}/versions/{vid}/preview?page=n`, `/download` | PNG preview; original file (admin or assigned reviewer). |
| `POST /api/documents/{id}/status`, `/comments`; `DELETE .../versions/{vid}` | Reviewer decision; comment; delete unsubmitted version (staff). |
| `POST /api/portal/documents/{category}`, `GET .../{id}/preview`, `DELETE .../{id}/versions/{vid}` | Customer upload, own preview, remove unsubmitted upload. |
| `GET /api/dashboard/summary`, `GET /api/dashboard/recent-requests` | Role-scoped dashboard counts and filtered recent requests. |
| `GET /api/dashboard/trends?period=daily\|weekly\|monthly` | Role-scoped requests created, approved (`COMPLETED`) and rejected per bucket: 14 days, 12 ISO weeks (Monday start) or 12 months, UTC. Decisions are read from audit events. |
| `GET /api/dashboard/performance` | Role-scoped approval rate and average creation-to-decision turnaround. Both are `null` until a request in scope has been decided. |
| `GET /api/health` | Public process health. |

## Audit

Customer creation and updates, request creation and updates, reviewer
assignment, status changes, and cancellation create audit events in the same
database transaction as the change. Events contain actor and bank IDs, action,
entity type and ID, timestamp, and status/reviewer changes when relevant; they do
not copy remarks, customer details, passwords, cookies, or tokens. Request
history is scoped like the request. Audit logging for login/logout, consent,
document access, processing, decisions, and deletion is not yet implemented.
Tamper detection, retention, operational monitoring, and an audit administration
interface are also outstanding.

## Testing

```powershell
.\.venv\Scripts\python.exe -m pytest backend\tests
Set-Location frontend
npm.cmd run build
npx.cmd playwright install chromium
npm.cmd run test:e2e
```

Backend tests cover authentication, authorization, tenant isolation,
validation, request workflows, audit rollback, dashboard calculations,
configuration, and migrations. Browser tests include the foundation health
checks, mocked-API dashboard tests (values, empty states, errors and retry, reviewer
view, mobile overflow), and a live bank workflow through Vite's proxy against an isolated
synthetic SQLite database; the live server uses port 18765. Set
`DOCUVERIFY_TEST_PYTHON` if the project virtual environment is not at `.venv`.

In CI, an AI testing agent also writes and runs extra tests for each backend change. See
[ai_testing_agent/README.md](ai_testing_agent/README.md).

## Outstanding production requirements

Before using real customer data, implement and assess rate limiting and
credential-stuffing protection, MFA, account recovery and secure user
administration, password and session lifecycle management, monitoring and
the remaining audit coverage, secure storage and backups, retention enforcement, a complete
CSRF and deployment threat review, security headers, dependency locking and
scanning, end-to-end authorization tests, and an appropriate privacy and legal
assessment. SQLite concurrency and backup/recovery also require evaluation.
Face comparison is deferred until both the library and pretrained weights are
verified for the intended commercial use. Never fabricate match results. Use
only synthetic documents and consented test photographs in development.
