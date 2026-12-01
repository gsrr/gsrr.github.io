"""External RESTful API v1 (proof of concept): thin adapters over the existing service layer.

Every operation calls the same service functions as the website, with the caller identity from
`current_caller`. The services enforce membership, roles, ownership, private notes, family isolation,
row locks, the request state machine, reservations and duplicate-posting protection. Only GET and
POST exist: no update or delete operations.
"""

import re
import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, Path, Query, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.errors import AppError, invalid
from app.external.context import Caller, current_caller
from app.external.schemas import (
    AccountList, BankRequestIn, CategoryOut, ErrorOut, MeOut, NoteCreateIn, NotePage, RequestList,
)
from app.models import Bank, BankAccount
from app.models.note import CATEGORIES
from app.schemas.bank import AccountDetail, RequestOut, TransactionPage
from app.schemas.family import FamilyDetail, MemberOut
from app.schemas.note import Category, NoteCreate, NoteOut, NotePatch
from app.schemas.notification import NotificationPage, UnreadOut
from app.services import bank as bank_svc
from app.services import bank_requests as req_svc
from app.services import family as family_svc
from app.services import notes as notes_svc
from app.services import notifications as notif_svc

router = APIRouter()

CATEGORY_LABELS = {
    "general": "一般", "family": "家庭", "education": "教育", "work": "工作", "finance": "財務", "health": "健康",
    "travel": "旅遊", "transport": "交通", "shopping": "購物", "birthday": "生日", "food": "飲食", "music": "音樂",
    "sport": "運動", "pet": "寵物", "repair": "維修", "idea": "點子",
}
IDEMPOTENCY_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


def _err(status_code: int, desc: str) -> dict[str, Any]:
    return {"model": ErrorOut, "description": desc}


ERRORS: dict[int | str, dict[str, Any]] = {
    404: _err(404, "Resource not found or not visible to the caller (code `not_found`)"),
    422: _err(422, "Validation failed (code `validation_error` or a specific code)"),
    503: _err(503, "External API disabled (`external_api_disabled`) or test identity not configured (`external_api_not_configured`)"),
}
WRITE_ERRORS = {
    **ERRORS,
    403: _err(403, "The caller's role does not allow this operation (code `forbidden`)"),
    409: _err(409, "State or balance conflict, e.g. `insufficient_available`, `invalid_transition`, `idempotency_mismatch`"),
}


# ---------------------------------------------------------------- me / family

@router.get("/me", response_model=MeOut, operation_id="getMe", tags=["family"], responses=ERRORS,
            summary="Who am I (caller identity, family and roles)")
def get_me(caller: Caller = Depends(current_caller), db: Session = Depends(get_db)) -> dict[str, Any]:
    bank_role = None
    try:
        state = bank_svc.bank_state(db, caller.family_id, caller.user)
        bank_role = state["bank"]["my_role"] if state["bank"] else None
    except AppError:
        bank_role = None  # bank module disabled
    u = caller.user
    return {
        "user": {"id": u.id, "username": u.username, "display_name": u.display_name},
        "family": family_svc.get_family(db, caller.family_id, u),
        "family_role": caller.role,
        "bank_role": bank_role,
        "auth_mode": "test",
    }


@router.get("/family", response_model=FamilyDetail, operation_id="getFamily", tags=["family"], responses=ERRORS,
            summary="The caller's family")
def get_family(caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return family_svc.get_family(db, caller.family_id, caller.user)


@router.get("/family/members", response_model=list[MemberOut], operation_id="listFamilyMembers", tags=["family"],
            responses=ERRORS, summary="Members of the caller's family")
def list_members(caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return family_svc.list_members(db, caller.family_id, caller.user)


# ---------------------------------------------------------------- notes

@router.get("/notes", response_model=NotePage, operation_id="listNotes", tags=["notes"], responses=ERRORS,
            summary="List notes visible to the caller",
            description="The caller's own notes (private and shared) plus notes other members shared. "
            "Sorted: upcoming by date, then undated, then expired.")
def list_notes(
    q: str | None = Query(default=None, max_length=100, description="Search in title and content"),
    category: Category | None = Query(default=None),
    share: Literal["all", "private", "shared"] = Query(default="all"),
    task_type: Literal["all", "periodic", "once"] = Query(default="all"),
    include_expired: bool = Query(default=True),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    caller: Caller = Depends(current_caller),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    items = notes_svc.list_notes(
        db, caller.family_id, caller.user, q=q, share=share, category=category, task_type=task_type,
        include_expired=include_expired,
    )
    return {"items": items[offset : offset + limit], "total": len(items), "limit": limit, "offset": offset}


@router.get("/notes/{note_id}", response_model=NoteOut, operation_id="getNote", tags=["notes"], responses=ERRORS,
            summary="One note (own, or shared by another member)")
def get_note(note_id: uuid.UUID, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return notes_svc.get_note(db, caller.family_id, note_id, caller.user)


@router.get("/categories", response_model=list[CategoryOut], operation_id="listCategories", tags=["notes"],
            responses={503: ERRORS[503]}, summary="Note categories (keys and Chinese labels)")
def list_categories(_: Caller = Depends(current_caller)) -> list[dict[str, str]]:
    return [{"key": c, "label": CATEGORY_LABELS[c]} for c in CATEGORIES]


@router.post("/notes", response_model=NoteOut, status_code=status.HTTP_201_CREATED, operation_id="createNote",
             tags=["notes"], responses=WRITE_ERRORS, summary="Create a note (private unless shared=true)")
def create_note(data: NoteCreateIn, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    fields: dict[str, Any] = {}
    if data.category is not None:
        fields["category"] = data.category
    if data.shared:
        fields["shared"] = True
    if data.event_date is not None:
        fields["event_date"] = data.event_date
    if data.recurrence is not None:
        fields["period_enabled"] = True
        fields["period_type"] = data.recurrence
    details = NotePatch(**fields) if fields else None
    return notes_svc.create_note(
        db, caller.family_id, caller.user, NoteCreate(title=data.title, content=data.content), details
    )


# ---------------------------------------------------------------- bank

@router.get("/bank/accounts", response_model=AccountList, operation_id="listBankAccounts", tags=["bank"],
            responses=ERRORS, summary="Bank accounts visible to the caller",
            description="Banker: every account of the family bank. Depositor: only own accounts.")
def list_accounts(caller: Caller = Depends(current_caller), db: Session = Depends(get_db)) -> dict[str, Any]:
    return {"items": bank_svc.list_accounts(db, caller.family_id, caller.user)}


@router.get("/bank/accounts/{account_id}", response_model=AccountDetail, operation_id="getBankAccount",
            tags=["bank"], responses=ERRORS, summary="Account detail incl. balance, available balance and rate")
def get_account(account_id: uuid.UUID, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return bank_svc.account_detail(db, caller.family_id, account_id, caller.user)


@router.get("/bank/accounts/{account_id}/transactions", response_model=TransactionPage,
            operation_id="listBankTransactions", tags=["bank"], responses=ERRORS,
            summary="Completed ledger transactions of an account (newest first)")
def list_transactions(
    account_id: uuid.UUID,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    caller: Caller = Depends(current_caller),
    db: Session = Depends(get_db),
):
    return bank_svc.list_transactions(db, caller.family_id, account_id, caller.user, limit, offset)


@router.get("/bank/requests", response_model=RequestList, operation_id="listBankRequests", tags=["bank"],
            responses=ERRORS, summary="Deposit/withdrawal requests",
            description="Banker: requests of every account. Depositor: requests of own accounts. "
            "`actions` tells which transitions the caller may perform.")
def list_requests(
    status_filter: Literal["open", "all"] = Query(default="open", alias="status"),
    account_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
    caller: Caller = Depends(current_caller),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    items = req_svc.list_requests(
        db, caller.family_id, caller.user, account_id=account_id, open_only=status_filter == "open", limit=limit
    )
    return {"items": items}


def _own_account(db: Session, caller: Caller, account_id: uuid.UUID | None) -> uuid.UUID:
    if account_id is not None:
        return account_id
    owned = list(db.scalars(
        select(BankAccount.id).join(Bank, Bank.id == BankAccount.bank_id)
        .where(Bank.family_id == caller.family_id, BankAccount.owner_id == caller.user.id)
    ))
    if len(owned) != 1:
        raise invalid("請指定 account_id（呼叫者不是剛好一個帳戶的存款人）", "account_id_required")
    return owned[0]


def _idempotency_key(value: str | None) -> str:
    if value is None:
        return uuid.uuid4().hex  # no retry protection without a client key (documented)
    if not IDEMPOTENCY_RE.match(value):
        raise invalid("Idempotency-Key 必須是 8–64 個英數字、_ 或 -", "invalid_idempotency_key")
    return value


IDEMPOTENCY_HEADER = Header(
    default=None, alias="Idempotency-Key",
    description="Strongly recommended. Reuse the SAME key when retrying the same request: the original "
    "request is returned (200) instead of creating a second one. A different body with the same key → 409.",
)


def _create_request(kind: str, data: BankRequestIn, key: str | None, caller: Caller, db: Session, response: Response):
    aid = _own_account(db, caller, data.account_id)
    out, created = req_svc.create_request(
        db, caller.family_id, aid, caller.user, kind, data.amount, data.memo, _idempotency_key(key)
    )
    if not created:
        response.status_code = status.HTTP_200_OK
    return out


@router.post("/bank/deposits", response_model=RequestOut, status_code=status.HTTP_201_CREATED,
             operation_id="requestDeposit", tags=["bank"], responses=WRITE_ERRORS,
             summary="Depositor: request a deposit (not booked until the banker confirms receipt)")
def request_deposit(data: BankRequestIn, response: Response, idempotency_key: str | None = IDEMPOTENCY_HEADER,
                    caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return _create_request("deposit", data, idempotency_key, caller, db, response)


@router.post("/bank/withdrawals", response_model=RequestOut, status_code=status.HTTP_201_CREATED,
             operation_id="requestWithdrawal", tags=["bank"], responses=WRITE_ERRORS,
             summary="Depositor: request a withdrawal (amount reserved; deducted only after the depositor acknowledges receipt)")
def request_withdrawal(data: BankRequestIn, response: Response, idempotency_key: str | None = IDEMPOTENCY_HEADER,
                       caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    return _create_request("withdrawal", data, idempotency_key, caller, db, response)


REQUEST_ID = Path(description="Request id from GET /bank/requests")


@router.post("/bank/requests/{request_id}/confirm", response_model=RequestOut, operation_id="confirmBankRequest",
             tags=["bank"], responses=WRITE_ERRORS,
             summary="Banker: confirm money received (deposit → booked) or money delivered (withdrawal → awaits depositor)",
             description="Repeating a confirmation returns the current state and never books twice.")
def confirm(request_id: uuid.UUID = REQUEST_ID, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    aid = req_svc.account_of_request(db, caller.family_id, request_id)
    return req_svc.banker_confirm(db, caller.family_id, aid, request_id, caller.user)


@router.post("/bank/requests/{request_id}/acknowledge", response_model=RequestOut,
             operation_id="acknowledgeBankRequest", tags=["bank"], responses=WRITE_ERRORS,
             summary="Depositor: acknowledge a delivered withdrawal (→ deducted)",
             description="Only after the banker confirmed delivery. Repeating returns the current state.")
def acknowledge(request_id: uuid.UUID = REQUEST_ID, caller: Caller = Depends(current_caller), db: Session = Depends(get_db)):
    aid = req_svc.account_of_request(db, caller.family_id, request_id)
    return req_svc.depositor_confirm(db, caller.family_id, aid, request_id, caller.user)


# ---------------------------------------------------------------- notifications

@router.get("/notifications", response_model=NotificationPage, operation_id="listNotifications",
            tags=["notifications"], responses=ERRORS,
            summary="The caller's notifications for this family (newest first, read-only)")
def list_notifications(
    limit: int = Query(default=30, ge=1, le=100),
    unread_only: bool = Query(default=False),
    before: uuid.UUID | None = Query(default=None, description="Id of the last item already received (cursor)"),
    caller: Caller = Depends(current_caller),
    db: Session = Depends(get_db),
):
    return notif_svc.list_for(db, caller.user, limit=limit, unread_only=unread_only, before=before, family_id=caller.family_id)


@router.get("/notifications/unread-count", response_model=UnreadOut, operation_id="getUnreadNotificationCount",
            tags=["notifications"], responses=ERRORS, summary="Number of unread notifications for this family")
def unread(caller: Caller = Depends(current_caller), db: Session = Depends(get_db)) -> dict[str, int]:
    return {"unread": notif_svc.unread_count(db, caller.user, caller.family_id)}
