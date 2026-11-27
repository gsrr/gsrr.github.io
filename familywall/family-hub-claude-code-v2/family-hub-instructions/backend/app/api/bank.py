import uuid

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.core.db import get_db
from app.models import User
from app.schemas.bank import (
    AccountCreate, AccountDetail, AccountOut, BankCreate, BankOut, BankState, BindIn, RateCreate,
    RateOut, RejectIn, RequestCreate, RequestOut, ReverseIn, TransactionCreate, TransactionOut, TransactionPage,
)
from app.services import bank as svc
from app.services import bank_requests as req_svc

router = APIRouter(prefix="/families/{family_id}/bank", tags=["bank"])


@router.get("", response_model=BankState)
def get_bank(family_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return svc.bank_state(db, family_id, user)


@router.post("", response_model=BankOut, status_code=status.HTTP_201_CREATED)
def create_bank(family_id: uuid.UUID, data: BankCreate, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Family admin only. The caller becomes the banker permanently (MVP). Requires `confirm: true`."""
    return svc.create_bank(db, family_id, user, data)


@router.get("/accounts", response_model=list[AccountOut])
def list_accounts(family_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)):
    return svc.list_accounts(db, family_id, user)


@router.post("/accounts", response_model=AccountDetail, status_code=status.HTTP_201_CREATED)
def create_account(
    family_id: uuid.UUID, data: AccountCreate, user: User = Depends(current_user), db: Session = Depends(get_db)
):
    return svc.create_account(db, family_id, user, data)


@router.get("/accounts/{account_id}", response_model=AccountDetail)
def get_account(
    family_id: uuid.UUID, account_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)
):
    return svc.account_detail(db, family_id, account_id, user)


@router.post("/accounts/{account_id}/bind", response_model=AccountDetail)
def bind_account(
    family_id: uuid.UUID, account_id: uuid.UUID, data: BindIn,
    user: User = Depends(current_user), db: Session = Depends(get_db),
):
    return svc.bind_account(db, family_id, account_id, user, data)


@router.get("/accounts/{account_id}/rates", response_model=list[RateOut])
def list_rates(
    family_id: uuid.UUID, account_id: uuid.UUID, user: User = Depends(current_user), db: Session = Depends(get_db)
):
    return svc.list_rates(db, family_id, account_id, user)


@router.post("/accounts/{account_id}/rates", response_model=list[RateOut], status_code=status.HTTP_201_CREATED)
def create_rate(
    family_id: uuid.UUID, account_id: uuid.UUID, data: RateCreate,
    user: User = Depends(current_user), db: Session = Depends(get_db),
):
    return svc.create_rate(db, family_id, account_id, user, data)


@router.get("/accounts/{account_id}/transactions", response_model=TransactionPage)
def list_transactions(
    family_id: uuid.UUID, account_id: uuid.UUID,
    limit: int = Query(default=50, ge=1, le=200), offset: int = Query(default=0, ge=0),
    user: User = Depends(current_user), db: Session = Depends(get_db),
):
    """Newest first. Running balances are computed over the full ledger before pagination."""
    return svc.list_transactions(db, family_id, account_id, user, limit, offset)


@router.post("/accounts/{account_id}/transactions", response_model=TransactionOut, status_code=status.HTTP_201_CREATED)
def create_transaction(
    family_id: uuid.UUID, account_id: uuid.UUID, data: TransactionCreate, response: Response,
    user: User = Depends(current_user), db: Session = Depends(get_db),
):
    """Example body: `{"type": "deposit", "amount": "100.00", "idempotency_key": "<uuid>"}`.
    A retry with the same idempotency_key returns the original transaction with status 200."""
    tx, created = svc.create_transaction(db, family_id, account_id, user, data)
    if not created:
        response.status_code = status.HTTP_200_OK
    return tx


@router.post(
    "/accounts/{account_id}/transactions/{tx_id}/reverse",
    response_model=TransactionOut, status_code=status.HTTP_201_CREATED,
)
def reverse_transaction(
    family_id: uuid.UUID, account_id: uuid.UUID, tx_id: uuid.UUID, data: ReverseIn, response: Response,
    user: User = Depends(current_user), db: Session = Depends(get_db),
):
    tx, created = svc.reverse_transaction(db, family_id, account_id, tx_id, user, data)
    if not created:
        response.status_code = status.HTTP_200_OK
    return tx


# ---------------------------------------------------------------- v0.6 deposit / withdrawal requests

@router.get("/requests", response_model=list[RequestOut])
def list_requests(
    family_id: uuid.UUID, status_filter: str = Query(default="open", alias="status", pattern="^(open|all)$"),
    user: User = Depends(current_user), db: Session = Depends(get_db),
):
    """Banker: requests of every account. Depositor: requests of their own accounts."""
    return req_svc.list_requests(db, family_id, user, open_only=status_filter == "open")


@router.get("/accounts/{account_id}/requests", response_model=list[RequestOut])
def list_account_requests(
    family_id: uuid.UUID, account_id: uuid.UUID,
    status_filter: str = Query(default="all", alias="status", pattern="^(open|all)$"),
    user: User = Depends(current_user), db: Session = Depends(get_db),
):
    return req_svc.list_requests(db, family_id, user, account_id=account_id, open_only=status_filter == "open")


@router.post("/accounts/{account_id}/requests", response_model=RequestOut, status_code=status.HTTP_201_CREATED)
def create_request(
    family_id: uuid.UUID, account_id: uuid.UUID, data: RequestCreate, response: Response,
    user: User = Depends(current_user), db: Session = Depends(get_db),
):
    """Depositor of the account only. Nothing is booked until the request completes.
    A retry with the same idempotency_key returns the original request with status 200."""
    out, created = req_svc.create_request(db, family_id, account_id, user, data.kind, data.amount, data.memo, data.idempotency_key)
    if not created:
        response.status_code = status.HTTP_200_OK
    return out


@router.post("/accounts/{account_id}/requests/{request_id}/banker-confirm", response_model=RequestOut)
def banker_confirm(family_id: uuid.UUID, account_id: uuid.UUID, request_id: uuid.UUID,
                   user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Banker: deposit money received (posts the deposit) / withdrawal money delivered."""
    return req_svc.banker_confirm(db, family_id, account_id, request_id, user)


@router.post("/accounts/{account_id}/requests/{request_id}/depositor-confirm", response_model=RequestOut)
def depositor_confirm(family_id: uuid.UUID, account_id: uuid.UUID, request_id: uuid.UUID,
                      user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Depositor: withdrawal money received (posts the withdrawal)."""
    return req_svc.depositor_confirm(db, family_id, account_id, request_id, user)


@router.post("/accounts/{account_id}/requests/{request_id}/cancel", response_model=RequestOut)
def cancel_request(family_id: uuid.UUID, account_id: uuid.UUID, request_id: uuid.UUID,
                   user: User = Depends(current_user), db: Session = Depends(get_db)):
    return req_svc.cancel(db, family_id, account_id, request_id, user)


@router.post("/accounts/{account_id}/requests/{request_id}/reject", response_model=RequestOut)
def reject_request(family_id: uuid.UUID, account_id: uuid.UUID, request_id: uuid.UUID, data: RejectIn,
                   user: User = Depends(current_user), db: Session = Depends(get_db)):
    return req_svc.reject(db, family_id, account_id, request_id, user, data.reason)
