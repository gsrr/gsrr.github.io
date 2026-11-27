import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger, CheckConstraint, Date, DateTime, ForeignKey, Identity, Index, Numeric, String,
    UniqueConstraint, Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, created_at_col, uuid_pk

TX_TYPES = ("deposit", "withdrawal", "interest", "reversal")


class Bank(Base):
    __tablename__ = "banks"

    id: Mapped[uuid.UUID] = uuid_pk()
    family_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("families.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    banker_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(50), nullable=False)
    created_at: Mapped[datetime] = created_at_col()


class BankAccount(Base):
    __tablename__ = "bank_accounts"
    __table_args__ = (
        CheckConstraint("currency = 'TWD'", name="currency"),
        CheckConstraint("owner_id IS NOT NULL OR depositor_label IS NOT NULL", name="owner_or_label"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    bank_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("banks.id", ondelete="CASCADE"), nullable=False, index=True
    )
    owner_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id"), index=True)
    depositor_label: Mapped[str | None] = mapped_column(String(50))
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="TWD")
    opening_date: Mapped[date] = mapped_column(Date, nullable=False)
    created_by: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = created_at_col()


class BankInterestRate(Base):
    __tablename__ = "bank_interest_rates"
    __table_args__ = (
        CheckConstraint("annual_rate >= 0 AND annual_rate <= 100", name="rate_range"),
        Index("ix_bank_interest_rates_account_date", "account_id", "effective_date", "sequence"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    account_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("bank_accounts.id", ondelete="CASCADE"), nullable=False
    )
    sequence: Mapped[int] = mapped_column(BigInteger, Identity(), nullable=False, unique=True)
    annual_rate: Mapped[Decimal] = mapped_column(Numeric(9, 4), nullable=False)
    effective_date: Mapped[date] = mapped_column(Date, nullable=False)
    created_by: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = created_at_col()


class BankTransaction(Base):
    __tablename__ = "bank_transactions"
    __table_args__ = (
        CheckConstraint("type IN ('deposit', 'withdrawal', 'interest', 'reversal')", name="type"),
        CheckConstraint(
            "(type IN ('deposit', 'interest') AND signed_amount > 0 AND reversal_of IS NULL) OR "
            "(type = 'withdrawal' AND signed_amount < 0 AND reversal_of IS NULL) OR "
            "(type = 'reversal' AND signed_amount <> 0 AND reversal_of IS NOT NULL)",
            name="sign_matches_type",
        ),
        UniqueConstraint("account_id", "idempotency_key", name="uq_bank_transactions_account_idempotency"),
        Index("ix_bank_transactions_account_date_seq", "account_id", "effective_date", "sequence"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    account_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("bank_accounts.id", ondelete="CASCADE"), nullable=False
    )
    sequence: Mapped[int] = mapped_column(BigInteger, Identity(), nullable=False, unique=True)
    type: Mapped[str] = mapped_column(String(12), nullable=False)
    signed_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    effective_date: Mapped[date] = mapped_column(Date, nullable=False)
    memo: Mapped[str | None] = mapped_column(String(200))
    actor_id: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = created_at_col()
    reversal_of: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("bank_transactions.id"), unique=True
    )
    idempotency_key: Mapped[str] = mapped_column(String(64), nullable=False)


REQUEST_KINDS = ("deposit", "withdrawal")
REQUEST_STATUSES = (
    "pending_banker_confirmation", "pending_depositor_confirmation", "completed", "rejected", "cancelled",
)
OPEN_REQUEST_STATUSES = ("pending_banker_confirmation", "pending_depositor_confirmation")


class BankTransactionRequest(Base):
    """A depositor's deposit/withdrawal request (SPEC v0.6 BANK-04/05). Not part of the ledger:
    only completion posts a BankTransaction (linked by ledger_transaction_id, unique)."""

    __tablename__ = "bank_transaction_requests"
    __table_args__ = (
        CheckConstraint(f"kind IN {REQUEST_KINDS}", name="kind"),
        CheckConstraint(f"status IN {REQUEST_STATUSES}", name="status"),
        CheckConstraint("amount > 0", name="amount_positive"),
        CheckConstraint(
            "kind = 'withdrawal' OR status <> 'pending_depositor_confirmation'", name="deposit_has_no_depositor_step"
        ),
        CheckConstraint(
            "(status = 'completed') = (ledger_transaction_id IS NOT NULL)", name="completed_has_ledger_entry"
        ),
        UniqueConstraint("account_id", "idempotency_key", name="uq_bank_transaction_requests_account_idempotency"),
        Index("ix_bank_transaction_requests_account_status", "account_id", "status"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    account_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("bank_accounts.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(12), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    memo: Mapped[str | None] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    requested_by: Mapped[uuid.UUID] = mapped_column(Uuid, ForeignKey("users.id"), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = created_at_col()
    banker_confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    banker_confirmed_by: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id"))
    depositor_confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # completed/rejected/cancelled
    closed_by: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("users.id"))
    reject_reason: Mapped[str | None] = mapped_column(String(200))
    ledger_transaction_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("bank_transactions.id"), unique=True
    )


class BankInterestSettlement(Base):
    """One row per account and settled month: database-level guarantee of a single settlement."""

    __tablename__ = "bank_interest_settlements"
    __table_args__ = (
        UniqueConstraint("account_id", "period_month", name="uq_bank_interest_settlements_account_month"),
        CheckConstraint("amount >= 0", name="amount_non_negative"),
        CheckConstraint("EXTRACT(DAY FROM period_month) = 1", name="period_is_month_start"),
    )

    id: Mapped[uuid.UUID] = uuid_pk()
    account_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("bank_accounts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    period_month: Mapped[date] = mapped_column(Date, nullable=False)  # first day of the settled month
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False)
    transaction_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, ForeignKey("bank_transactions.id"), unique=True)
    posted_date: Mapped[date] = mapped_column(Date, nullable=False)  # effective date of the interest entry
    executed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
