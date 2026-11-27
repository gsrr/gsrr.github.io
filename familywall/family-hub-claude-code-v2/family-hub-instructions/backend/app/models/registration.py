"""Pending registrations and their verification state (Enhancement Phase 3).

Nothing here is an account: a `users` row is created only when every enabled security module
has issued a grant for the flow and the grants are consumed atomically.
"""

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, created_at_col, uuid_pk

GRANT_KINDS = ("canvas_game", "email_verification")
CHALLENGE_STATUSES = ("active", "passed", "failed")


class RegistrationFlow(Base):
    __tablename__ = "registration_flows"
    __table_args__ = (Index("ix_registration_flows_expires_at", "expires_at"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    username: Mapped[str] = mapped_column(String(32), nullable=False)
    display_name: Mapped[str] = mapped_column(String(50), nullable=False)
    # Argon2id hash; cleared when the flow completes. The plaintext password is never stored.
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    email: Mapped[str | None] = mapped_column(String(254))
    games_passed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    challenges_issued: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    email_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = created_at_col()
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RegistrationChallenge(Base):
    __tablename__ = "registration_challenges"
    __table_args__ = (CheckConstraint(f"status IN {CHALLENGE_STATUSES}", name="status"),)

    id: Mapped[uuid.UUID] = uuid_pk()  # uuid4: 122 random bits, and bound to the flow
    flow_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("registration_flows.id", ondelete="CASCADE"), nullable=False, index=True
    )
    game: Mapped[str] = mapped_column(String(32), nullable=False)
    params: Mapped[dict] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="active")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False)
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RegistrationGrant(Base):
    """Short-lived, single-use proof that one security module passed for one flow."""

    __tablename__ = "registration_grants"
    __table_args__ = (CheckConstraint(f"kind IN {GRANT_KINDS}", name="kind"),)

    id: Mapped[uuid.UUID] = uuid_pk()
    flow_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("registration_flows.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    created_at: Mapped[datetime] = created_at_col()
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class EmailVerification(Base):
    __tablename__ = "email_verifications"

    id: Mapped[uuid.UUID] = uuid_pk()
    flow_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("registration_flows.id", ondelete="CASCADE"), nullable=False, index=True
    )
    email: Mapped[str] = mapped_column(String(254), nullable=False)
    # HMAC(SESSION_SECRET, flow id + email + code): bound to the flow and the address
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    invalidated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
