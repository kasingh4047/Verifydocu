import secrets
import time

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.dependencies import cookie_name, current_user, get_db, require_origin
from app.models import AuthSession, Bank, User
from app.security import ROLE_PERMISSIONS, Role, hash_password, normalize_username, token_digest, validate_password, verify_password
from app.services.common import audit
from app.services.users import change_availability


router = APIRouter(prefix="/auth", tags=["authentication"])


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=150)
    password: str = Field(min_length=1, max_length=1024)


class UserResponse(BaseModel):
    id: str
    username: str
    role: Role
    bank_id: str | None
    bank_name: str | None = None
    max_upload_mb: int = 10
    must_change_password: bool = False
    is_available: bool = True
    permissions: list[str]


def _login_failed(db: Session, user: User | None, reason: str, outcome: str = "FAILURE") -> None:
    # Unknown usernames are not recorded, to avoid logging mistyped passwords pasted as usernames.
    audit(db, None, "LOGIN_FAILED", "USER", user.id if user else "unknown", actor_type="SYSTEM",
          bank_id=user.bank_id if user else None, outcome=outcome, details={"reason": reason})
    db.commit()


@router.post("/login", dependencies=[Depends(require_origin)], status_code=204)
def login(payload: LoginRequest, request: Request, response: Response, db: Session = Depends(get_db)):
    try:
        username = normalize_username(payload.username)
    except ValueError:
        username = ""
    user = db.scalar(select(User).where(User.username == username))
    client = request.client.host if request.client else "unknown"
    limiter = request.app.state.rate_limiters["login_failures"]
    if limiter.blocked(f"{client}:{username}"):
        _login_failed(db, user, "rate_limited", "DENIED")
        raise HTTPException(status_code=429, detail="Too many failed sign-in attempts; try again later")
    password_bytes = payload.password.encode("utf-8")
    if len(password_bytes) > 1024:
        raise HTTPException(status_code=401, detail="Invalid credentials")
    verified = verify_password(payload.password, user.password_hash if user else None)
    if user is None or not verified or not user.is_active:
        limiter.allow(f"{client}:{username}")  # count the failure
        _login_failed(db, user, "inactive" if user and verified else "invalid_credentials")
        raise HTTPException(status_code=401, detail="Invalid credentials")
    token = secrets.token_urlsafe(32)
    seconds = request.app.state.settings.session_hours * 3600
    now = int(time.time())
    db.execute(delete(AuthSession).where(AuthSession.expires_at <= now))
    old_token = request.cookies.get(cookie_name(request))
    if old_token and len(old_token) <= 256:
        db.execute(delete(AuthSession).where(AuthSession.token_hash == token_digest(old_token)))
    db.add(AuthSession(token_hash=token_digest(token), user_id=user.id, expires_at=now + seconds))
    audit(db, user, "LOGIN_SUCCEEDED", "USER", user.id)
    db.commit()
    response.set_cookie(
        key=cookie_name(request),
        value=token,
        max_age=seconds,
        httponly=True,
        secure=request.app.state.settings.environment == "production",
        samesite="strict",
        path="/",
    )
    response.headers["Cache-Control"] = "no-store"


@router.post("/logout", dependencies=[Depends(require_origin)], status_code=204)
def logout(
    request: Request,
    response: Response,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    token = request.cookies.get(cookie_name(request))
    db.execute(delete(AuthSession).where(AuthSession.token_hash == token_digest(token)))
    audit(db, user, "LOGOUT", "USER", user.id)
    db.commit()
    response.delete_cookie(
        key=cookie_name(request),
        path="/",
        secure=request.app.state.settings.environment == "production",
        httponly=True,
        samesite="strict",
    )
    response.headers["Cache-Control"] = "no-store"


@router.get("/me", response_model=UserResponse)
def me(request: Request, response: Response, user: User = Depends(current_user), db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    return UserResponse(
        id=user.id,
        username=user.username,
        role=Role(user.role),
        bank_id=user.bank_id,
        bank_name=db.scalar(select(Bank.name).where(Bank.id == user.bank_id)) if user.bank_id else None,
        max_upload_mb=request.app.state.settings.max_upload_mb,
        must_change_password=user.must_change_password,
        is_available=user.is_available,
        permissions=sorted(ROLE_PERMISSIONS[Role(user.role)]),
    )


class AvailabilityChange(BaseModel):
    is_available: bool


@router.put("/availability", dependencies=[Depends(require_origin)], status_code=204)
def set_availability(payload: AvailabilityChange, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """A reviewer says whether they can take new requests. Requests they already have stay with them."""
    change_availability(db, user, user, payload.is_available)
    db.commit()


class PasswordChange(BaseModel):
    current_password: str = Field(min_length=1, max_length=1024)
    new_password: str = Field(min_length=1, max_length=1024)


@router.post("/password", dependencies=[Depends(require_origin)], status_code=204)
def change_password(payload: PasswordChange, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not verify_password(payload.current_password, user.password_hash):
        audit(db, user, "PASSWORD_CHANGE_FAILED", "USER", user.id, outcome="FAILURE")
        db.commit()
        raise HTTPException(status_code=422, detail="The current password is incorrect")
    if payload.new_password == payload.current_password:
        raise HTTPException(status_code=422, detail="Choose a password different from the current one")
    try:
        validate_password(payload.new_password)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    user.password_hash = hash_password(payload.new_password)
    user.must_change_password = False
    # Sign out every other session for this account.
    current = request.cookies.get(cookie_name(request))
    db.execute(delete(AuthSession).where(AuthSession.user_id == user.id, AuthSession.token_hash != token_digest(current or "")))
    audit(db, user, "PASSWORD_CHANGED", "USER", user.id)
    db.commit()
