import uuid
from datetime import datetime

from pydantic import BaseModel


class NotificationOut(BaseModel):
    id: uuid.UUID
    family_id: uuid.UUID | None
    module: str
    event_type: str
    title: str
    message: str
    resource_type: str | None
    resource_id: str | None
    link: str | None
    created_at: datetime
    read_at: datetime | None


class NotificationPage(BaseModel):
    items: list[NotificationOut]
    has_more: bool
    unread: int


class UnreadOut(BaseModel):
    unread: int
