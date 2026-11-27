import uuid
from datetime import date, datetime

from sqlalchemy import Boolean, CheckConstraint, Date, ForeignKey, Index, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, created_at_col, updated_at_col, uuid_pk

CATEGORIES = (
    "general", "family", "education", "work", "finance", "health", "travel", "transport",
    "shopping", "birthday", "food", "music", "sport", "pet", "repair", "idea",
)
PERIOD_TYPES = ("daily", "weekly", "biweekly", "monthly", "quarterly", "yearly")


def _in(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in values)


class Note(Base):
    __tablename__ = "notes"
    __table_args__ = (
        CheckConstraint(f"category IN ({_in(CATEGORIES)})", name="category"),
        CheckConstraint(f"period_type IS NULL OR period_type IN ({_in(PERIOD_TYPES)})", name="period_type"),
        CheckConstraint(
            "(period_enabled = false AND period_type IS NULL) OR "
            "(period_enabled = true AND period_type IS NOT NULL AND event_date IS NOT NULL)",
            name="period_consistency",
        ),
        CheckConstraint("char_length(title) BETWEEN 1 AND 200", name="title_length"),
        CheckConstraint("char_length(content) <= 20000", name="content_length"),
        Index("ix_notes_family_owner", "family_id", "owner_id"),
        Index("ix_notes_family_shared", "family_id", "shared"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    family_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("families.id", ondelete="CASCADE"), nullable=False
    )
    owner_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id"), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False, default="")
    category: Mapped[str] = mapped_column(String(20), nullable=False, default="general")
    event_date: Mapped[date | None] = mapped_column(Date)
    shared: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    period_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    period_type: Mapped[str | None] = mapped_column(String(10))
    created_at: Mapped[datetime] = created_at_col()
    updated_at: Mapped[datetime] = updated_at_col()
