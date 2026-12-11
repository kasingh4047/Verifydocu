from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.dependencies import bank_staff, get_db, require_origin
from app.models import User
from app.schemas import CustomerInput, CustomerOut, CustomerPage, CustomerStatus, CustomerUpdate, RequestStatus, SortOrder
from app.services import customers, rekyc


router = APIRouter(prefix="/customers", tags=["customers"])


@router.get("", response_model=CustomerPage)
def list_customers(
    search: str = Query(default="", max_length=150),
    status: CustomerStatus | None = None,
    kyc_status: RequestStatus | Literal["NONE"] | None = None,
    sort: Literal["created_at", "full_name", "reference"] = "created_at",
    order: SortOrder = SortOrder.DESC,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=10, ge=1, le=50),
    user: User = Depends(bank_staff),
    db: Session = Depends(get_db),
):
    return customers.list_customers(db, user, search.strip(), page, page_size, status, kyc_status, sort, order)


@router.get("/duplicates", response_model=list[CustomerOut])
def duplicates(
    full_name: str = Query(default="", max_length=150),
    email: str | None = Query(default=None, max_length=254),
    exclude_id: str | None = Query(default=None, max_length=36),
    user: User = Depends(bank_staff),
    db: Session = Depends(get_db),
):
    return customers.potential_duplicates(db, user, full_name, email, exclude_id)


@router.post("", response_model=CustomerOut, status_code=201, dependencies=[Depends(require_origin)])
def create_customer(payload: CustomerInput, user: User = Depends(bank_staff), db: Session = Depends(get_db)):
    return customers.create_customer(db, user, payload)


@router.get("/{customer_id}", response_model=CustomerOut)
def get_customer(customer_id: str, user: User = Depends(bank_staff), db: Session = Depends(get_db)):
    return rekyc.detail(db, user, customer_id)


@router.put("/{customer_id}", response_model=CustomerOut, dependencies=[Depends(require_origin)])
def update_customer(customer_id: str, payload: CustomerUpdate, user: User = Depends(bank_staff), db: Session = Depends(get_db)):
    customers.update_customer(db, user, customer_id, payload)
    return rekyc.detail(db, user, customer_id)
