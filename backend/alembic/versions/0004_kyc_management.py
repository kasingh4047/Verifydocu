"""KYC management: new workflow statuses, roles, references, priority, onboarding links.

SQLite cannot alter CHECK constraints or nullability in place, so the affected
tables are rebuilt with the documented create-copy-drop-rename procedure while
foreign-key enforcement is off (see alembic/env.py, which re-checks integrity).

Status mapping (upgrade):
    CREATED -> INITIATED, AWAITING_CUSTOMER -> AWAITING_DOCUMENTS,
    IN_PROGRESS -> VERIFICATION_IN_PROGRESS, UNDER_REVIEW -> PENDING_REVIEW,
    COMPLETED -> APPROVED. DRAFT, REJECTED and CANCELLED are unchanged.
Audit history status values are mapped the same way so the timeline stays consistent.
"""

import secrets

from alembic import op
import sqlalchemy as sa

revision = "0004_kyc_management"
down_revision = "0003_bank_kyc"
branch_labels = None
depends_on = None

ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
OLD_STATUSES = ("DRAFT", "CREATED", "AWAITING_CUSTOMER", "IN_PROGRESS", "UNDER_REVIEW", "COMPLETED", "REJECTED", "CANCELLED")
NEW_STATUSES = (
    "DRAFT", "INITIATED", "AWAITING_DOCUMENTS", "DOCUMENTS_SUBMITTED", "VERIFICATION_IN_PROGRESS",
    "PENDING_REVIEW", "CORRECTION_REQUIRED", "APPROVED", "REJECTED", "CANCELLED",
)
UPGRADE_MAP = {
    "CREATED": "INITIATED", "AWAITING_CUSTOMER": "AWAITING_DOCUMENTS", "IN_PROGRESS": "VERIFICATION_IN_PROGRESS",
    "UNDER_REVIEW": "PENDING_REVIEW", "COMPLETED": "APPROVED",
}
DOWNGRADE_MAP = {
    "INITIATED": "CREATED", "AWAITING_DOCUMENTS": "AWAITING_CUSTOMER", "DOCUMENTS_SUBMITTED": "IN_PROGRESS",
    "VERIFICATION_IN_PROGRESS": "IN_PROGRESS", "PENDING_REVIEW": "UNDER_REVIEW",
    "CORRECTION_REQUIRED": "AWAITING_CUSTOMER", "APPROVED": "COMPLETED",
}
OLD_ROLES = ("SUPER_ADMIN", "BANK_ADMIN", "BANK_REVIEWER", "CUSTOMER")
BANK_ROLES = ("BANK_ADMIN", "KYC_EXECUTIVE", "BANK_REVIEWER", "AUDITOR")


def sql_in(values) -> str:
    return ", ".join(f"'{value}'" for value in values)


def case_map(column: str, mapping: dict[str, str]) -> str:
    whens = " ".join(f"WHEN '{old}' THEN '{new}'" for old, new in mapping.items())
    return f"CASE {column} {whens} ELSE {column} END"


def code(length: int) -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(length))


def swap(table: str) -> None:
    op.drop_table(table)
    op.rename_table(f"{table}_new", table)


# --- table definitions -------------------------------------------------------

def users_table(name: str, roles, bank_roles, unscoped):
    return op.create_table(
        name,
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("username", sa.String(150), nullable=False, unique=True),
        sa.Column("password_hash", sa.String(256), nullable=False),
        sa.Column("role", sa.String(20), nullable=False),
        sa.Column("bank_id", sa.String(36), sa.ForeignKey("banks.id"), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.CheckConstraint(f"role IN ({sql_in(roles)})", name="ck_users_role"),
        sa.CheckConstraint(
            f"(role IN ({sql_in(bank_roles)}) AND bank_id IS NOT NULL) OR (role IN ({sql_in(unscoped)}) AND bank_id IS NULL)",
            name="ck_users_role_bank",
        ),
    )


def customers_table(name: str, with_reference: bool):
    columns = [sa.Column("id", sa.String(36), primary_key=True)]
    if with_reference:
        columns.append(sa.Column("reference", sa.String(16), nullable=False, unique=True))
    columns += [
        sa.Column("bank_id", sa.String(36), sa.ForeignKey("banks.id"), nullable=False),
        sa.Column("full_name", sa.String(150), nullable=False),
        sa.Column("normalized_name", sa.String(150), nullable=False),
        sa.Column("email", sa.String(254), nullable=True),
        sa.Column("mobile", sa.String(13), nullable=False),
        sa.Column("date_of_birth", sa.Date(), nullable=True),
        sa.Column("address", sa.String(500), nullable=True),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.UniqueConstraint("bank_id", "mobile", name="uq_customers_bank_mobile"),
        sa.UniqueConstraint("id", "bank_id", name="uq_customers_id_bank"),
        sa.CheckConstraint("status IN ('ACTIVE', 'INACTIVE')", name="ck_customers_status"),
    ]
    return op.create_table(name, *columns)


def requests_table_new():
    return op.create_table(
        "kyc_requests_new",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("reference", sa.String(20), nullable=False, unique=True),
        sa.Column("bank_id", sa.String(36), sa.ForeignKey("banks.id"), nullable=False),
        sa.Column("customer_id", sa.String(36), nullable=False),
        sa.Column("created_by", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("assigned_reviewer_id", sa.String(36), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("assigned_executive_id", sa.String(36), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("priority", sa.String(10), nullable=False),
        sa.Column("due_date", sa.Date(), nullable=True),
        sa.Column("required_documents", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("status_reason", sa.String(1000), nullable=True),
        sa.Column("remarks", sa.String(1000), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["customer_id", "bank_id"], ["customers.id", "customers.bank_id"]),
        sa.CheckConstraint(f"status IN ({sql_in(NEW_STATUSES)})", name="ck_kyc_requests_status"),
        sa.CheckConstraint("priority IN ('LOW', 'NORMAL', 'HIGH', 'URGENT')", name="ck_kyc_requests_priority"),
    )


def requests_table_old():
    return op.create_table(
        "kyc_requests_new",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("bank_id", sa.String(36), sa.ForeignKey("banks.id"), nullable=False),
        sa.Column("customer_id", sa.String(36), nullable=False),
        sa.Column("created_by", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("assigned_reviewer_id", sa.String(36), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("due_date", sa.Date(), nullable=True),
        sa.Column("required_documents", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("remarks", sa.String(1000), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["customer_id", "bank_id"], ["customers.id", "customers.bank_id"]),
        sa.CheckConstraint(f"status IN ({sql_in(OLD_STATUSES)})", name="ck_kyc_requests_status"),
    )


def audit_table(name: str, new: bool):
    columns = [
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("actor_id", sa.String(36), sa.ForeignKey("users.id"), nullable=new),
    ]
    if new:
        columns.append(sa.Column("actor_type", sa.String(10), nullable=False))
    columns += [
        sa.Column("bank_id", sa.String(36), sa.ForeignKey("banks.id"), nullable=False),
        sa.Column("action", sa.String(40), nullable=False),
        sa.Column("entity_type", sa.String(20), nullable=False),
        sa.Column("entity_id", sa.String(36), nullable=False),
        sa.Column("from_status", sa.String(30 if new else 20), nullable=True),
        sa.Column("to_status", sa.String(30 if new else 20), nullable=True),
        sa.Column("from_reviewer_id", sa.String(36), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("to_reviewer_id", sa.String(36), sa.ForeignKey("users.id"), nullable=True),
    ]
    if new:
        columns.append(sa.Column("details", sa.JSON(), nullable=True))
    columns.append(sa.Column("created_at", sa.DateTime(), nullable=False))
    if new:
        columns += [
            sa.CheckConstraint("actor_type IN ('USER', 'CUSTOMER', 'SYSTEM')", name="ck_audit_events_actor_type"),
            sa.CheckConstraint("actor_type <> 'USER' OR actor_id IS NOT NULL", name="ck_audit_events_user_actor"),
        ]
    return op.create_table(name, *columns)


# --- upgrade -----------------------------------------------------------------

def upgrade() -> None:
    connection = op.get_bind()

    users_table("users_new", BANK_ROLES + ("SUPER_ADMIN", "CUSTOMER"), BANK_ROLES, ("SUPER_ADMIN", "CUSTOMER"))
    op.execute("INSERT INTO users_new (id, username, password_hash, role, bank_id, is_active) "
               "SELECT id, username, password_hash, role, bank_id, is_active FROM users")
    swap("users")
    op.create_index("ix_users_bank_id", "users", ["bank_id"])

    customers_table("customers_new", with_reference=True)
    rows = connection.exec_driver_sql("SELECT id FROM customers").fetchall()
    references = {}
    for (customer_id,) in rows:
        reference = f"CUS-{code(8)}"
        while reference in references.values():
            reference = f"CUS-{code(8)}"
        references[customer_id] = reference
    op.execute(
        "INSERT INTO customers_new (id, reference, bank_id, full_name, normalized_name, email, mobile, date_of_birth, "
        "address, status, created_at, updated_at, version) "
        "SELECT id, 'pending-' || id, bank_id, full_name, normalized_name, email, mobile, date_of_birth, address, status, "
        "created_at, updated_at, version FROM customers"
    )
    for customer_id, reference in references.items():
        connection.execute(sa.text("UPDATE customers_new SET reference = :reference WHERE id = :id"), {"reference": reference, "id": customer_id})
    swap("customers")
    op.create_index("ix_customers_bank_id", "customers", ["bank_id"])
    op.create_index("ix_customers_bank_created", "customers", ["bank_id", "created_at"])

    requests_table_new()
    op.execute(
        "INSERT INTO kyc_requests_new (id, reference, bank_id, customer_id, created_by, assigned_reviewer_id, "
        "assigned_executive_id, priority, due_date, required_documents, status, status_reason, remarks, "
        "created_at, updated_at, version) "
        f"SELECT id, 'pending-' || id, bank_id, customer_id, created_by, assigned_reviewer_id, NULL, 'NORMAL', due_date, "
        f"required_documents, {case_map('status', UPGRADE_MAP)}, NULL, remarks, created_at, updated_at, version FROM kyc_requests"
    )
    used = set()
    for request_id, created_at in connection.exec_driver_sql("SELECT id, created_at FROM kyc_requests_new").fetchall():
        stamp = str(created_at)[2:10].replace("-", "")
        reference = f"KYC-{stamp}-{code(6)}"
        while reference in used:
            reference = f"KYC-{stamp}-{code(6)}"
        used.add(reference)
        connection.execute(sa.text("UPDATE kyc_requests_new SET reference = :reference WHERE id = :id"), {"reference": reference, "id": request_id})
    swap("kyc_requests")
    for name, columns in REQUEST_INDEXES:
        op.create_index(name, "kyc_requests", columns)

    audit_table("audit_events_new", new=True)
    op.execute(
        "INSERT INTO audit_events_new (id, actor_id, actor_type, bank_id, action, entity_type, entity_id, from_status, "
        "to_status, from_reviewer_id, to_reviewer_id, details, created_at) "
        f"SELECT id, actor_id, 'USER', bank_id, action, entity_type, entity_id, {case_map('from_status', UPGRADE_MAP)}, "
        f"{case_map('to_status', UPGRADE_MAP)}, from_reviewer_id, to_reviewer_id, NULL, created_at FROM audit_events"
    )
    swap("audit_events")
    op.create_index("ix_audit_events_bank_id", "audit_events", ["bank_id"])
    op.create_index("ix_audit_events_entity_id", "audit_events", ["entity_id"])
    op.create_index("ix_audit_events_bank_created", "audit_events", ["bank_id", "created_at"])

    op.create_table(
        "onboarding_tokens",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("bank_id", sa.String(36), sa.ForeignKey("banks.id"), nullable=False),
        sa.Column("request_id", sa.String(36), sa.ForeignKey("kyc_requests.id", ondelete="CASCADE"), nullable=False),
        sa.Column("created_by", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("revoked_at", sa.DateTime(), nullable=True),
        sa.Column("last_used_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_onboarding_tokens_bank_id", "onboarding_tokens", ["bank_id"])
    op.create_index("ix_onboarding_tokens_request", "onboarding_tokens", ["request_id", "created_at"])
    op.create_table(
        "applicant_submissions",
        sa.Column("request_id", sa.String(36), sa.ForeignKey("kyc_requests.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("bank_id", sa.String(36), sa.ForeignKey("banks.id"), nullable=False),
        sa.Column("full_name", sa.String(150), nullable=False),
        sa.Column("date_of_birth", sa.Date(), nullable=False),
        sa.Column("email", sa.String(254), nullable=True),
        sa.Column("address", sa.String(500), nullable=False),
        sa.Column("consent_version", sa.String(40), nullable=True),
        sa.Column("consented_at", sa.DateTime(), nullable=True),
        sa.Column("submitted_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
    )
    op.create_index("ix_applicant_submissions_bank_id", "applicant_submissions", ["bank_id"])


REQUEST_INDEXES = (
    ("ix_kyc_requests_bank_id", ["bank_id"]),
    ("ix_kyc_requests_bank_status", ["bank_id", "status"]),
    ("ix_kyc_requests_bank_created", ["bank_id", "created_at"]),
    ("ix_kyc_requests_customer", ["bank_id", "customer_id"]),
    ("ix_kyc_requests_reviewer", ["assigned_reviewer_id"]),
    ("ix_kyc_requests_executive", ["assigned_executive_id"]),
)


# --- downgrade ---------------------------------------------------------------

def downgrade() -> None:
    connection = op.get_bind()
    blockers = {
        "users with KYC_EXECUTIVE or AUDITOR roles": "SELECT count(*) FROM users WHERE role IN ('KYC_EXECUTIVE', 'AUDITOR')",
        "customer or system audit events": "SELECT count(*) FROM audit_events WHERE actor_id IS NULL",
    }
    found = [label for label, query in blockers.items() if connection.exec_driver_sql(query).scalar()]
    if found:
        # Refuse rather than silently delete accounts or audit history.
        raise RuntimeError("Cannot downgrade 0004_kyc_management while these exist: " + ", ".join(found))

    op.drop_index("ix_applicant_submissions_bank_id", table_name="applicant_submissions")
    op.drop_table("applicant_submissions")
    op.drop_index("ix_onboarding_tokens_request", table_name="onboarding_tokens")
    op.drop_index("ix_onboarding_tokens_bank_id", table_name="onboarding_tokens")
    op.drop_table("onboarding_tokens")

    audit_table("audit_events_new", new=False)
    op.execute(
        "INSERT INTO audit_events_new (id, actor_id, bank_id, action, entity_type, entity_id, from_status, to_status, "
        "from_reviewer_id, to_reviewer_id, created_at) "
        f"SELECT id, actor_id, bank_id, action, entity_type, entity_id, {case_map('from_status', DOWNGRADE_MAP)}, "
        f"{case_map('to_status', DOWNGRADE_MAP)}, from_reviewer_id, to_reviewer_id, created_at FROM audit_events"
    )
    swap("audit_events")
    op.create_index("ix_audit_events_bank_id", "audit_events", ["bank_id"])
    op.create_index("ix_audit_events_entity_id", "audit_events", ["entity_id"])

    requests_table_old()
    op.execute(
        "INSERT INTO kyc_requests_new (id, bank_id, customer_id, created_by, assigned_reviewer_id, due_date, "
        "required_documents, status, remarks, created_at, updated_at, version) "
        f"SELECT id, bank_id, customer_id, created_by, assigned_reviewer_id, due_date, required_documents, "
        f"{case_map('status', DOWNGRADE_MAP)}, remarks, created_at, updated_at, version FROM kyc_requests"
    )
    swap("kyc_requests")
    op.create_index("ix_kyc_requests_bank_id", "kyc_requests", ["bank_id"])

    customers_table("customers_new", with_reference=False)
    op.execute(
        "INSERT INTO customers_new (id, bank_id, full_name, normalized_name, email, mobile, date_of_birth, address, "
        "status, created_at, updated_at, version) SELECT id, bank_id, full_name, normalized_name, email, mobile, "
        "date_of_birth, address, status, created_at, updated_at, version FROM customers"
    )
    swap("customers")
    op.create_index("ix_customers_bank_id", "customers", ["bank_id"])

    users_table("users_new", OLD_ROLES, ("BANK_ADMIN", "BANK_REVIEWER"), ("SUPER_ADMIN", "CUSTOMER"))
    op.execute("INSERT INTO users_new (id, username, password_hash, role, bank_id, is_active) "
               "SELECT id, username, password_hash, role, bank_id, is_active FROM users")
    swap("users")
