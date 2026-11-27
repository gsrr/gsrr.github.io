import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.schemas.common import CleanStr, StrictModel


class FamilyCreate(StrictModel):
    name: CleanStr = Field(min_length=1, max_length=50)


class FamilyPatch(StrictModel):
    name: CleanStr = Field(min_length=1, max_length=50)


class JoinIn(StrictModel):
    token: str = Field(min_length=10, max_length=200)


class MemberOut(BaseModel):
    user_id: uuid.UUID
    display_name: str
    role: Literal["admin", "member"]
    joined_at: datetime


class FamilySummary(BaseModel):
    id: uuid.UUID
    name: str
    my_role: Literal["admin", "member"]
    member_count: int
    members: list[MemberOut]


class FamilyDetail(FamilySummary):
    created_at: datetime


class InvitationOut(BaseModel):
    id: uuid.UUID
    created_at: datetime
    expires_at: datetime
    created_by_name: str


class InvitationCreated(InvitationOut):
    token: str


class ModuleOut(BaseModel):
    key: str
    name: str
    enabled: bool
    summary: dict[str, Any] | None = None


class ModulePatch(StrictModel):
    key: str = Field(min_length=1, max_length=32)
    enabled: bool
