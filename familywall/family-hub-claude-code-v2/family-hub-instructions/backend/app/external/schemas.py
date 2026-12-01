"""Request/response models that exist only for the external API. Responses reuse the internal
models (FamilyDetail, NoteOut, AccountDetail, RequestOut, ...) so both APIs return the same shapes."""

import uuid
from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.bank import AccountOut, RequestOut
from app.schemas.common import CleanStr, PositiveMoney, StrictModel
from app.schemas.family import FamilyDetail
from app.schemas.note import Category, NoteOut, PeriodType
from app.schemas.text import ContentLimit, TitleLimit


class ErrorOut(BaseModel):
    detail: str = Field(description="Human-readable message (Traditional Chinese)")
    code: str = Field(description="Stable machine-readable error code")
    model_config = ConfigDict(json_schema_extra={"examples": [{"detail": "找不到此帳戶", "code": "not_found"}]})


class UserRef(BaseModel):
    id: uuid.UUID
    username: str
    display_name: str


class MeOut(BaseModel):
    user: UserRef
    family: FamilyDetail
    family_role: Literal["admin", "member"] = Field(description="Role in the family")
    bank_role: Literal["banker", "depositor", "none"] | None = Field(
        description="Role in the family bank (null when the family has no bank or the bank module is disabled)"
    )
    auth_mode: Literal["test"] = Field(description="'test': fixed test identity, no authentication (proof of concept)")


class CategoryOut(BaseModel):
    key: Category
    label: str


class NotePage(BaseModel):
    items: list[NoteOut]
    total: int
    limit: int
    offset: int


class NoteCreateIn(StrictModel):
    """Create a note. Only title is required. Notes are PRIVATE unless `shared` is explicitly true."""

    title: Annotated[CleanStr, TitleLimit] = Field(
        min_length=1, description="Required. Max 40 weighted units (ASCII 1, other characters 2)."
    )
    content: Annotated[CleanStr, ContentLimit] = Field(
        default="", description="Optional. Max 200 weighted units (ASCII 1, other characters 2)."
    )
    category: Category | None = Field(default=None, description="Default 'general'. See GET /categories.")
    event_date: date | None = Field(default=None, description="Optional due date (YYYY-MM-DD, Asia/Taipei).")
    recurrence: PeriodType | None = Field(
        default=None,
        description="Optional repeat cycle. If set without event_date, today (Asia/Taipei) becomes the start date.",
    )
    shared: bool = Field(default=False, description="false (default) = private to the caller; true = shared with the family.")

    model_config = ConfigDict(json_schema_extra={"examples": [
        {"title": "繳學費", "content": "記得帶收據", "category": "education", "event_date": "2026-12-15"},
        {"title": "倒垃圾", "recurrence": "weekly", "event_date": "2026-12-02", "shared": True},
    ]})


class BankRequestIn(StrictModel):
    account_id: uuid.UUID | None = Field(
        default=None,
        description="Bank account id. May be omitted when the caller is the depositor of exactly one account in the family.",
    )
    amount: PositiveMoney = Field(description='Decimal string, > 0, at most 2 decimals, e.g. "100.00".')
    memo: CleanStr | None = Field(default=None, max_length=200, description="Optional note")

    model_config = ConfigDict(json_schema_extra={"examples": [{"amount": "500.00", "memo": "壓歲錢"}]})


class AccountList(BaseModel):
    items: list[AccountOut]


class RequestList(BaseModel):
    items: list[RequestOut]


__all__ = [
    "ErrorOut", "MeOut", "CategoryOut", "NotePage", "NoteCreateIn", "BankRequestIn", "AccountList", "RequestList",
]
