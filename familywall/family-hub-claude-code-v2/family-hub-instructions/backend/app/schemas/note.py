import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from app.schemas.common import CleanStr, StrictModel
from app.schemas.text import ContentLimit, TitleLimit

Category = Literal[
    "general", "family", "education", "work", "finance", "health", "travel", "transport",
    "shopping", "birthday", "food", "music", "sport", "pet", "repair", "idea",
]
PeriodType = Literal["daily", "weekly", "biweekly", "monthly", "quarterly", "yearly"]


class NoteCreate(StrictModel):
    """Create dialog has ONLY title and content; everything else uses defaults."""

    title: Annotated[CleanStr, TitleLimit] = Field(min_length=1)
    content: Annotated[CleanStr, ContentLimit] = ""


class NotePatch(StrictModel):
    # Text limits apply only to fields that are sent: metadata-only patches never re-validate
    # (and never truncate) notes saved before the weighted limits existed.
    title: Annotated[CleanStr, TitleLimit] | None = Field(default=None, min_length=1)
    content: Annotated[CleanStr, ContentLimit] | None = None
    category: Category | None = None
    shared: bool | None = None
    event_date: date | None = None
    period_enabled: bool | None = None
    period_type: PeriodType | None = None


class NoteOwner(BaseModel):
    id: uuid.UUID
    display_name: str


class NotePermissions(BaseModel):
    can_edit: bool


class NoteOut(BaseModel):
    id: uuid.UUID
    title: str
    content: str
    category: str
    shared: bool
    event_date: date | None  # stored anchor
    effective_date: date | None
    days_until: int | None
    period_enabled: bool
    period_type: str | None
    owner: NoteOwner
    permissions: NotePermissions
    created_at: datetime
    updated_at: datetime
