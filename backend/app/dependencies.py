import time
from collections.abc import Iterator

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AuthSession, OnboardingToken, User
from app.security import BANK_ROLES, Permission, ROLE_PERMISSIONS, Role, STAFF_ROLES, token_digest


def get_db(request: Request) -> Iterator[Session]:
    with Session(request.app.state.engine) as db:
        yield db


def cookie_name(request: Request) -> str:
    if request.app.state.settings.environment == "production":
        return "__Host-docuverify_session"
    return "docuverify_session"


def require_origin(request: Request) -> None:
    origin = request.headers.get("origin")
    if origin not in request.app.state.settings.allowed_origins:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid origin")


# The only endpoints available until a temporary password has been changed.
PASSWORD_CHANGE_PATHS = frozenset({"/api/auth/me", "/api/auth/password", "/api/auth/logout"})


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    token = request.cookies.get(cookie_name(request))
    if not token or len(token) > 256:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")
    user = db.scalar(
        select(User)
        .join(AuthSession, AuthSession.user_id == User.id)
        .where(
            AuthSession.token_hash == token_digest(token),
            AuthSession.expires_at > int(time.time()),
            User.is_active.is_(True),
        )
    )
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")
    if user.must_change_password and request.url.path not in PASSWORD_CHANGE_PATHS:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Password change required")
    return user


def require_permission(permission: Permission):
    def authorize(user: User = Depends(current_user)) -> User:
        if permission not in ROLE_PERMISSIONS[Role(user.role)]:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
        return user

    return authorize


def require_roles(*roles: Role):
    def authorize(user: User = Depends(current_user)) -> User:
        if Role(user.role) not in roles or not user.bank_id:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
        return user

    return authorize


# Common bank-scoped role groups.
bank_member = require_roles(*BANK_ROLES)
bank_staff = require_roles(*STAFF_ROLES)


def portal_cookie_name(request: Request) -> str:
    if request.app.state.settings.environment == "production":
        return "__Host-docuverify_portal"
    return "docuverify_portal"


def portal_token(request: Request, db: Session = Depends(get_db)) -> OnboardingToken:
    """Authenticate a customer portal call from its onboarding-link cookie.

    The portal cookie never authenticates bank APIs, and bank session cookies never
    authenticate the portal.
    """
    from app.services.onboarding import resolve_token

    token = resolve_token(db, request.cookies.get(portal_cookie_name(request)))
    if token is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="This onboarding link is invalid or has expired")
    return token


def rate_limit(name: str):
    def check(request: Request) -> None:
        limiter = request.app.state.rate_limiters[name]
        client = request.client.host if request.client else "unknown"
        if not limiter.allow(client):
            raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail="Too many attempts; try again later")

    return check
