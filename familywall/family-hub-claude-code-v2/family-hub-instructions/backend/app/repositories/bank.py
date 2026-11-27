"""Read-side queries for the bank ledger (no authorization here; callers must check)."""

import uuid
from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import BankInterestRate, BankTransaction

ZERO = Decimal("0.00")


def ledger(db: Session, account_id: uuid.UUID) -> list[BankTransaction]:
    """Chronological ledger: effective_date, then monotonically increasing sequence."""
    return list(
        db.scalars(
            select(BankTransaction)
            .where(BankTransaction.account_id == account_id)
            .order_by(BankTransaction.effective_date, BankTransaction.sequence)
        )
    )


def balances(db: Session, account_ids: list[uuid.UUID]) -> dict[uuid.UUID, Decimal]:
    if not account_ids:
        return {}
    rows = db.execute(
        select(BankTransaction.account_id, func.coalesce(func.sum(BankTransaction.signed_amount), 0))
        .where(BankTransaction.account_id.in_(account_ids))
        .group_by(BankTransaction.account_id)
    ).all()
    out = {aid: ZERO for aid in account_ids}
    out.update({aid: Decimal(total) for aid, total in rows})
    return out


def current_rates(db: Session, account_ids: list[uuid.UUID], today: date) -> dict[uuid.UUID, Decimal]:
    """Latest rate with effective_date <= today per account (PostgreSQL DISTINCT ON)."""
    if not account_ids:
        return {}
    rows = db.scalars(
        select(BankInterestRate)
        .where(BankInterestRate.account_id.in_(account_ids), BankInterestRate.effective_date <= today)
        .distinct(BankInterestRate.account_id)
        .order_by(
            BankInterestRate.account_id,
            BankInterestRate.effective_date.desc(),
            BankInterestRate.sequence.desc(),
        )
    ).all()
    out = {aid: Decimal("0") for aid in account_ids}
    out.update({r.account_id: r.annual_rate for r in rows})
    return out


def rate_history(db: Session, account_id: uuid.UUID) -> list[BankInterestRate]:
    return list(
        db.scalars(
            select(BankInterestRate)
            .where(BankInterestRate.account_id == account_id)
            .order_by(BankInterestRate.effective_date.desc(), BankInterestRate.sequence.desc())
        )
    )
