import sys
import time
import warnings
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import models
from app import cli
from app.database import Base, create_database_engine
from app.main import create_app
from app.models import AuthSession, Bank, User
from app.security import Permission, Role, can_access_request, hash_password, token_digest, verify_password


ORIGIN = "http://localhost:5173"
PASSWORD = "synthetic-password-for-tests"


@pytest.fixture
def security_app(monkeypatch, tmp_path):
    monkeypatch.setenv("DOCUVERIFY_DATABASE_URL", f"sqlite:///{(tmp_path / 'security.db').as_posix()}")
    monkeypatch.setenv("DOCUVERIFY_ALLOWED_ORIGINS", ORIGIN)
    monkeypatch.setenv("DOCUVERIFY_ENVIRONMENT", "development")
    monkeypatch.setenv("DOCUVERIFY_STORAGE_DIR", str(tmp_path / "storage"))
    monkeypatch.setenv("DOCUVERIFY_VERIFICATION_WORKER", "off")
    engine = create_database_engine()
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add_all([Bank(id="bank-a", name="Bank A"), Bank(id="bank-b", name="Bank B")])
        password_hash = hash_password(PASSWORD)
        db.add_all([
            User(id="super", username="super", password_hash=password_hash, role=Role.SUPER_ADMIN, is_active=True),
            User(id="admin", username="admin", password_hash=password_hash, role=Role.BANK_ADMIN, bank_id="bank-a", is_active=True),
            User(id="reviewer", username="reviewer", password_hash=password_hash, role=Role.BANK_REVIEWER, bank_id="bank-a", is_active=True),
            User(id="customer", username="customer", password_hash=password_hash, role=Role.CUSTOMER, is_active=True),
            User(id="disabled", username="disabled", password_hash=password_hash, role=Role.CUSTOMER, is_active=False),
        ])
        db.commit()
    engine.dispose()
    with TestClient(create_app()) as client:
        yield client


def login(client, username="customer", password=PASSWORD, origin=ORIGIN):
    return client.post("/api/auth/login", json={"username": username, "password": password}, headers={"Origin": origin})


def test_password_hashes_are_salted_and_verified():
    first = hash_password(PASSWORD)
    second = hash_password(PASSWORD)
    assert first != second
    assert PASSWORD not in first
    assert verify_password(PASSWORD, first)
    assert not verify_password("incorrect", first)
    assert not verify_password(PASSWORD, "invalid")
    with pytest.raises(ValueError):
        hash_password("short")


def test_login_cookie_session_and_logout(security_app):
    client = security_app
    assert client.get("/api/auth/me").status_code == 401
    response = login(client)
    assert response.status_code == 204
    cookie = response.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=strict" in cookie and "Max-Age=28800" in cookie
    token = client.cookies.get("docuverify_session")
    with Session(client.app.state.engine) as db:
        session = db.scalar(select(AuthSession))
        assert session.token_hash == token_digest(token)
        assert token not in session.token_hash
    me = client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json()["role"] == "CUSTOMER"
    assert me.headers["cache-control"] == "no-store"
    assert client.post("/api/auth/logout", headers={"Origin": ORIGIN}).status_code == 204
    client.cookies.set("docuverify_session", token)
    assert client.get("/api/auth/me").status_code == 401


@pytest.mark.parametrize("username,password", [
    ("customer", "wrong-password"),
    ("missing", PASSWORD),
    ("disabled", PASSWORD),
])
def test_invalid_credentials_are_rejected(security_app, username, password):
    response = login(security_app, username, password)
    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid credentials"}
    assert "set-cookie" not in response.headers


def test_csrf_origin_is_required_for_login_and_logout(security_app):
    client = security_app
    payload = {"username": "customer", "password": PASSWORD}
    assert client.post("/api/auth/login", json=payload).status_code == 403
    assert login(client, origin="http://attacker.example").status_code == 403
    assert login(client).status_code == 204
    assert client.post("/api/auth/logout", headers={"Origin": "http://attacker.example"}).status_code == 403
    assert client.get("/api/auth/me").status_code == 200


def test_invalid_login_validation_does_not_echo_password(security_app):
    password = "sensitive" * 150
    response = login(security_app, password=password)
    assert response.status_code == 422
    assert response.json() == {"detail": "Invalid login request"}
    assert password not in response.text


def test_login_rotates_existing_session(security_app):
    client = security_app
    assert login(client).status_code == 204
    first = client.cookies.get("docuverify_session")
    assert login(client, "super").status_code == 204
    second = client.cookies.get("docuverify_session")
    assert first != second
    with Session(client.app.state.engine) as db:
        assert db.get(AuthSession, token_digest(first)) is None
        assert db.get(AuthSession, token_digest(second)) is not None


def test_production_session_cookie_is_secure(monkeypatch, tmp_path):
    monkeypatch.setenv("DOCUVERIFY_DATABASE_URL", f"sqlite:///{(tmp_path / 'production.db').as_posix()}")
    monkeypatch.setenv("DOCUVERIFY_ALLOWED_ORIGINS", "https://example.test")
    monkeypatch.setenv("DOCUVERIFY_ENVIRONMENT", "production")
    monkeypatch.setenv("DOCUVERIFY_STORAGE_DIR", str(tmp_path / "storage"))
    monkeypatch.setenv("DOCUVERIFY_STORAGE_KEY", "A" * 43 + "=")
    engine = create_database_engine()
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(User(username="customer", password_hash=hash_password(PASSWORD), role=Role.CUSTOMER, is_active=True))
        db.commit()
    engine.dispose()
    with TestClient(create_app(), base_url="https://example.test") as client:
        response = login(client, origin="https://example.test")
        assert response.status_code == 204
        assert "__Host-docuverify_session=" in response.headers["set-cookie"]
        assert "Secure" in response.headers["set-cookie"]
        assert client.get("/api/auth/me").status_code == 200


def test_expired_and_disabled_sessions_are_rejected(security_app):
    client = security_app
    assert login(client).status_code == 204
    with Session(client.app.state.engine) as db:
        session = db.scalar(select(AuthSession))
        session.expires_at = int(time.time()) - 1
        db.commit()
    assert client.get("/api/auth/me").status_code == 401
    assert login(client).status_code == 204
    with Session(client.app.state.engine) as db:
        user = db.get(User, "customer")
        user.is_active = False
        db.commit()
    assert client.get("/api/auth/me").status_code == 401


@pytest.mark.parametrize("username,expected", [
    ("super", 200), ("admin", 403), ("reviewer", 403), ("customer", 403),
])
def test_platform_route_requires_super_admin(security_app, username, expected):
    client = security_app
    assert client.get("/api/platform/banks").status_code == 401
    assert login(client, username).status_code == 204
    response = client.get("/api/platform/banks")
    assert response.status_code == expected
    if expected == 200:
        assert [bank["id"] for bank in response.json()] == ["bank-a", "bank-b"]


@pytest.mark.parametrize("role,user_id,user_bank,permission,bank,customer,allowed", [
    (Role.SUPER_ADMIN, "super", None, Permission.REQUEST_VIEW, "bank-a", "customer", False),
    (Role.BANK_ADMIN, "admin", "bank-a", Permission.REQUEST_VIEW, "bank-a", "customer", True),
    (Role.BANK_ADMIN, "admin", "bank-a", Permission.REQUEST_VIEW, "bank-b", "customer", False),
    (Role.BANK_ADMIN, "admin", "bank-a", Permission.DECIDE, "bank-a", "customer", False),
    (Role.BANK_REVIEWER, "reviewer", "bank-a", Permission.DECIDE, "bank-a", "customer", True),
    (Role.BANK_REVIEWER, "reviewer", "bank-a", Permission.DECIDE, "bank-b", "customer", False),
    (Role.CUSTOMER, "customer", None, Permission.REQUEST_VIEW, "bank-a", "customer", True),
    (Role.CUSTOMER, "customer", None, Permission.REQUEST_VIEW, "bank-a", "other", False),
    (Role.CUSTOMER, "customer", None, Permission.DECIDE, "bank-a", "customer", False),
])
def test_request_policy_enforces_role_tenant_and_owner(role, user_id, user_bank, permission, bank, customer, allowed):
    user = SimpleNamespace(role=role, id=user_id, bank_id=user_bank)
    assigned = user_id if role == Role.BANK_REVIEWER else None
    assert can_access_request(user, permission, bank, customer, assigned) is allowed
    if role == Role.BANK_REVIEWER:
        assert not can_access_request(user, permission, bank, customer, "another-reviewer")


def test_cli_provisions_bank_and_account(security_app, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["docuverify", "create-bank", "--name", "New Bank"])
    cli.main()
    bank_id = capsys.readouterr().out.strip().split()[-1]
    monkeypatch.setattr(sys, "argv", [
        "docuverify", "create-user", "--username", "New.Admin", "--role", "BANK_ADMIN", "--bank-id", bank_id,
    ])
    monkeypatch.setattr(cli.getpass, "getpass", lambda _: PASSWORD)
    cli.main()
    assert login(security_app, "new.admin").status_code == 204


def test_cli_refuses_insecure_password_prompt(security_app, monkeypatch):
    monkeypatch.setattr(sys, "argv", [
        "docuverify", "create-user", "--username", "new.user", "--role", "CUSTOMER",
    ])

    def insecure_prompt(_):
        warnings.warn("Password input may be echoed", cli.getpass.GetPassWarning)
        return PASSWORD

    monkeypatch.setattr(cli.getpass, "getpass", insecure_prompt)
    with pytest.raises(SystemExit, match="secure interactive terminal"):
        cli.main()
    with Session(security_app.app.state.engine) as db:
        assert db.scalar(select(User).where(User.username == "new.user")) is None
