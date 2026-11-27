import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from app.schemas.common import CleanStr, PositiveMoney, RatePercent, StrictModel


class BankCreate(StrictModel):
    name: CleanStr = Field(default="家庭銀行", min_length=1, max_length=50)
    confirm: Literal[True]


class PersonRef(BaseModel):
    id: uuid.UUID
    display_name: str


class BankOut(BaseModel):
    id: uuid.UUID
    name: str
    banker: PersonRef
    my_role: Literal["banker", "depositor", "none"]
    total_balance: str | None = None  # banker only
    account_count: int | None = None  # banker only
    created_at: datetime


class BankState(BaseModel):
    bank: BankOut | None
    can_create: bool


class AccountCreate(StrictModel):
    owner_id: uuid.UUID | None = None
    depositor_label: CleanStr | None = Field(default=None, min_length=1, max_length=50)
    annual_rate: RatePercent = Decimal("5")  # proposed default 5 %
    # v0.6 BANK-01: no opening_date input; the backend records it (sending one is a 422).

    @model_validator(mode="after")
    def _owner_or_label(self) -> "AccountCreate":
        if self.owner_id is None and not self.depositor_label:
            raise ValueError("請選擇家庭成員或輸入存款人名稱")
        if self.owner_id is not None and self.depositor_label:
            raise ValueError("請只選擇家庭成員或輸入名稱其中之一")
        return self


class BindIn(StrictModel):
    user_id: uuid.UUID


class AccountOut(BaseModel):
    id: uuid.UUID
    display_name: str
    owner: PersonRef | None
    depositor_label: str | None
    currency: str
    opening_date: date
    balance: str
    annual_rate: str
    created_at: datetime


class BalancePoint(BaseModel):
    date: date
    balance: str


class RateOut(BaseModel):
    id: uuid.UUID
    annual_rate: str
    effective_date: date
    created_at: datetime


class AccountDetail(AccountOut):
    cumulative_interest: str
    can_write: bool
    rates: list[RateOut]
    balance_series: list[BalancePoint]
    reserved_amount: str
    available_balance: str
    is_depositor: bool
    can_request: bool
    direct_entry_types: list[str]
    auto_interest: bool
    settled_through: date | None


class RateCreate(StrictModel):
    annual_rate: RatePercent
    effective_date: date | None = None


class TransactionCreate(StrictModel):
    type: Literal["deposit", "withdrawal", "interest"] = "deposit"
    amount: PositiveMoney
    effective_date: date | None = None
    memo: CleanStr | None = Field(default=None, max_length=200)
    idempotency_key: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_\-]+$")


class ReverseIn(StrictModel):
    reason: CleanStr = Field(min_length=1, max_length=200)
    idempotency_key: str | None = Field(default=None, min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_\-]+$")


class TransactionOut(BaseModel):
    id: uuid.UUID
    sequence: int
    type: str
    signed_amount: str
    balance_after: str
    effective_date: date
    memo: str | None
    actor: PersonRef
    created_at: datetime
    reversal_of: uuid.UUID | None
    reversed_by: uuid.UUID | None


class TransactionPage(BaseModel):
    items: list[TransactionOut]
    total: int
    limit: int
    offset: int


# ---------------------------------------------------------------- v0.6 requests

class RequestCreate(StrictModel):
    kind: Literal["deposit", "withdrawal"]
    amount: PositiveMoney
    memo: CleanStr | None = Field(default=None, max_length=200)
    idempotency_key: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_\-]+$")


class RejectIn(StrictModel):
    reason: CleanStr = Field(min_length=1, max_length=200)


class RequestActions(BaseModel):
    banker_confirm: bool
    reject: bool
    cancel: bool
    depositor_confirm: bool


class RequestOut(BaseModel):
    id: uuid.UUID
    account_id: uuid.UUID
    account_name: str
    kind: str
    amount: str
    memo: str | None
    status: str
    requested_by: PersonRef
    created_at: datetime
    banker_confirmed_at: datetime | None
    depositor_confirmed_at: datetime | None
    closed_at: datetime | None
    reject_reason: str | None
    ledger_transaction_id: uuid.UUID | None
    actions: RequestActions
