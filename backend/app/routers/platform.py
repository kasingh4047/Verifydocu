from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.dependencies import get_db, require_origin, require_permission
from app.models import User
from app.security import Permission
from app.services import users


router = APIRouter(prefix="/platform", tags=["platform"])
platform_admin = require_permission(Permission.PLATFORM_MANAGE)


class BankResponse(BaseModel):
    id: str
    name: str
    active_users: int = 0


class BankInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=150)


class AdminInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=3, max_length=150)


@router.get("/banks", response_model=list[BankResponse])
def list_banks(response: Response, user: User = Depends(platform_admin), db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    return users.list_banks(db)


@router.post("/banks", response_model=BankResponse, status_code=201, dependencies=[Depends(require_origin)])
def create_bank(payload: BankInput, user: User = Depends(platform_admin), db: Session = Depends(get_db)):
    return users.create_bank(db, user, payload.name)


@router.post("/banks/{bank_id}/admins", status_code=201, dependencies=[Depends(require_origin)])
def create_bank_admin(bank_id: str, payload: AdminInput, response: Response, user: User = Depends(platform_admin), db: Session = Depends(get_db)):
    """Creates the bank's administrator with a one-time temporary password.

    The super admin never gains access to the bank's KYC data.
    """
    response.headers["Cache-Control"] = "no-store"
    return users.create_bank_admin(db, user, bank_id, payload.username)
