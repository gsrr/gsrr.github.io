"""AI cost-control foundation (Enhancement Phase 4). No LLM is called anywhere in this release."""

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Boolean, CheckConstraint, Date, DateTime, ForeignKey, Index, Integer, Numeric, String, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, created_at_col, updated_at_col, uuid_pk

MONEY = Numeric(14, 4)  # TWD, fixed precision
AI_REQUEST_STATUSES = ("reserved", "succeeded", "failed", "unknown_usage", "reconciled")


class SystemFeatureFlag(Base):
    """Runtime switches that operators can flip without a redeploy (e.g. `ai_kill_switch`)."""

    __tablename__ = "system_feature_flags"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    updated_at: Mapped[datetime] = updated_at_col()


class AIEntitlement(Base):
    """AI access is granted explicitly per user; it is never implied by registration or a family."""

    __tablename__ = "ai_entitlements"

    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    daily_limit: Mapped[int | None] = mapped_column(Integer)  # overrides AI_USER_DAILY_LIMIT when set
    created_at: Mapped[datetime] = created_at_col()


class AIBudgetWindow(Base):
    __tablename__ = "ai_budget_windows"
    __table_args__ = (
        UniqueConstraint("scope", "period_start"),
        CheckConstraint("scope IN ('day', 'month')", name="scope"),
        CheckConstraint("reserved_twd >= 0 AND spent_twd >= 0 AND limit_twd >= 0", name="non_negative"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    scope: Mapped[str] = mapped_column(String(8), nullable=False)
    period_start: Mapped[date] = mapped_column(Date, nullable=False)  # Asia/Taipei business date
    limit_twd: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    reserved_twd: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"))
    spent_twd: Mapped[Decimal] = mapped_column(MONEY, nullable=False, default=Decimal("0"))


class AIRequest(Base):
    """One provider attempt: reservation, then settlement. Never stores prompt or output text."""

    __tablename__ = "ai_requests"
    __table_args__ = (
        UniqueConstraint("user_id", "idempotency_key", "attempt"),
        CheckConstraint(f"status IN {AI_REQUEST_STATUSES}", name="status"),
        CheckConstraint("reserved_twd >= 0", name="reserved_non_negative"),
        Index("ix_ai_requests_user_created", "user_id", "created_at"),
        Index("ix_ai_requests_family_created", "family_id", "created_at"),
        Index("ix_ai_requests_status", "status"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    family_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("families.id", ondelete="SET NULL"))
    feature: Mapped[str] = mapped_column(String(32), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(64), nullable=False)
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    reserved_twd: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    actual_twd: Mapped[Decimal | None] = mapped_column(MONEY)
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    error_code: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    settled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
