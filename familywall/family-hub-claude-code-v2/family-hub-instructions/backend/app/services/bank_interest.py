"""Automatic monthly interest settlement (SPEC v0.6 BANK-02/03, rules approved 2026-11-27).

Calculation (per account, per calendar month M):
    for every day d of M on/after the opening date (Asia/Taipei business dates):
        daily = end-of-day ledger balance(d) × annual rate applicable on d / 100 / days in d's year
    monthly = round_half_up(sum(daily), 0.01)   # Decimal throughout, rounded once at the end
- end-of-day balance = sum of ledger entries with effective_date <= d (completed transactions only;
  pending requests and withdrawal reservations do not count)
- applicable rate = latest rate record with effective_date <= d (ties: newest record); rates are not
  applied retroactively (new rates can only take effect today or later)
- 365 days in normal years, 366 in leap years

Posting:
- one `interest` ledger entry dated the 1st of M+1 (also when posted late after downtime), so the
  interest is principal from the 1st onwards (compounding stays correct)
- zero interest: no ledger entry, but the settlement row is still recorded
- database guarantees: unique (account, period_month) settlement row; unique ledger idempotency key
  "interest-YYYY-MM"; account row lock (SELECT ... FOR UPDATE) for every settlement
- each account-month is its own transaction: a failure leaves earlier months settled and is retried
  on the next run; missed months are settled oldest first

Activation (approved): no historical recalculation. Disabled by default; when enabled, the first
settled month is BANK_INTEREST_FIRST_MONTH (the first full month after activation). Manual interest
entries are no longer accepted while automatic settlement is enabled, and dates in settled months
can no longer be booked.
"""

import calendar
import logging
import uuid
from collections.abc import Callable
from datetime import date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import clock
from app.core.config import get_settings
from app.models import Bank, BankAccount, BankInterestRate, BankInterestSettlement, BankTransaction

log = logging.getLogger(__name__)
CENT = Decimal("0.01")
ZERO = Decimal("0")


class InterestConfigError(RuntimeError):
    pass


# ---------------------------------------------------------------- dates

def month_start(d: date) -> date:
    return d.replace(day=1)


def next_month(m: date) -> date:
    return date(m.year + (m.month == 12), m.month % 12 + 1, 1)


def month_end(m: date) -> date:
    return m.replace(day=calendar.monthrange(m.year, m.month)[1])


def days_in_year(year: int) -> int:
    return 366 if calendar.isleap(year) else 365


def parse_month(s: str) -> date:
    try:
        y, m = s.strip().split("-")
        return date(int(y), int(m), 1)
    except (ValueError, AttributeError):
        raise InterestConfigError(f"BANK_INTEREST_FIRST_MONTH must be YYYY-MM, got {s!r}") from None


def first_auto_month() -> date | None:
    """None while automatic settlement is disabled. Raises on an invalid activation config."""
    s = get_settings()
    if not s.bank_interest_auto_enabled:
        return None
    if not s.bank_interest_first_month:
        raise InterestConfigError("BANK_INTEREST_FIRST_MONTH is required when BANK_INTEREST_AUTO_ENABLED=true")
    return parse_month(s.bank_interest_first_month)


def validate_config() -> None:
    first_auto_month()
    s = get_settings()
    try:
        time.fromisoformat(s.bank_interest_run_after)
    except ValueError:
        raise InterestConfigError("BANK_INTEREST_RUN_AFTER must be HH:MM") from None


def auto_enabled() -> bool:
    return first_auto_month() is not None


# ---------------------------------------------------------------- pure calculation

def monthly_interest(
    entries: list[tuple[date, Decimal]],
    rates: list[tuple[date, int, Decimal]],
    start: date,
    end: date,
) -> Decimal:
    """entries: (effective_date, signed_amount); rates: (effective_date, sequence, annual % rate).
    Interest for days start..end inclusive, rounded half-up to cents once at the end."""
    if end < start:
        return ZERO
    entries = sorted(entries, key=lambda e: e[0])
    rates = sorted(rates, key=lambda r: (r[0], r[1]))
    balance, ei = ZERO, 0
    rate, ri = ZERO, 0
    total = ZERO
    d = start
    while d <= end:
        while ei < len(entries) and entries[ei][0] <= d:
            balance += entries[ei][1]
            ei += 1
        while ri < len(rates) and rates[ri][0] <= d:
            rate = rates[ri][2]
            ri += 1
        total += balance * rate / Decimal(100) / Decimal(days_in_year(d.year))
        d += timedelta(days=1)
    return total.quantize(CENT, rounding=ROUND_HALF_UP)


# ---------------------------------------------------------------- settlement state

def last_settled_end(db: Session, account_id: uuid.UUID) -> date | None:
    """Last day of the newest settled month for the account (bookings on/before it are closed)."""
    m = db.scalar(select(func.max(BankInterestSettlement.period_month)).where(BankInterestSettlement.account_id == account_id))
    return month_end(m) if m else None


def due_months(account: BankAccount, settled: set[date], first: date, today: date, now_local: datetime) -> list[date]:
    """Months to settle for this account, oldest first. Month M is due from the 1st of M+1 at
    BANK_INTEREST_RUN_AFTER (local time)."""
    run_after = time.fromisoformat(get_settings().bank_interest_run_after)
    m = max(first, month_start(account.opening_date))
    out = []
    while True:
        post = next_month(m)
        if post > today or (post == today and now_local.time() < run_after):
            break
        if m not in settled:
            out.append(m)
        m = post
    return out


def settle_account_month(db: Session, account_id: uuid.UUID, period: date, *, executed_at: datetime) -> BankInterestSettlement | None:
    """Settle one account-month inside the caller's transaction. Idempotent: returns None when the
    month is already settled (by this or a concurrent run)."""
    from app.services import notifications

    acc = db.scalar(select(BankAccount).where(BankAccount.id == account_id).with_for_update())
    if acc is None:
        return None
    if db.scalar(select(BankInterestSettlement.id).where(
        BankInterestSettlement.account_id == account_id, BankInterestSettlement.period_month == period
    )):
        return None
    start, end = max(period, acc.opening_date), month_end(period)
    entries = [(t.effective_date, t.signed_amount) for t in db.scalars(
        select(BankTransaction).where(BankTransaction.account_id == account_id, BankTransaction.effective_date <= end)
    )]
    rates = [(r.effective_date, r.sequence, r.annual_rate) for r in db.scalars(
        select(BankInterestRate).where(BankInterestRate.account_id == account_id)
    )]
    amount = monthly_interest(entries, rates, start, end)
    posted = next_month(period)
    bank = db.get(Bank, acc.bank_id)
    assert bank is not None
    tx = None
    if amount > 0:
        tx = BankTransaction(
            account_id=acc.id, type="interest", signed_amount=amount, effective_date=posted,
            memo=f"{period.year} 年 {period.month} 月利息（自動結算）", actor_id=bank.banker_id,
            idempotency_key=f"interest-{period:%Y-%m}",
        )
        db.add(tx)
        db.flush()
    row = BankInterestSettlement(
        account_id=acc.id, period_month=period, amount=amount, transaction_id=tx.id if tx else None,
        posted_date=posted, executed_at=executed_at,
    )
    db.add(row)
    db.flush()
    if tx is not None and acc.owner_id is not None:
        notifications.notify(
            db, acc.owner_id, family_id=bank.family_id, module="bank", event_type="bank.interest_posted",
            title="每月利息入帳",
            message=f"{period.year} 年 {period.month} 月利息 NT$ {amount:,.2f} 已入帳",
            resource_type="bank_account", resource_id=acc.id,
            link=f"/families/{bank.family_id}/bank/accounts/{acc.id}",
        )
        notifications.queue_event(db, [acc.owner_id, bank.banker_id], _bank_event(bank, acc), bank.family_id)
    return row


def _bank_event(bank: Bank, acc: BankAccount) -> dict[str, str]:
    return {"type": "bank_changed", "family_id": str(bank.family_id), "account_id": str(acc.id)}


def settle_due(session_factory: Callable[[], Session], now: datetime | None = None) -> int:
    """Settle every due account-month (oldest first). Safe to run concurrently and repeatedly.
    Returns the number of settlements recorded by this call."""
    first = first_auto_month()
    if first is None:
        return 0
    now = now or clock.utcnow()
    now_local = now.astimezone(clock.local_tz())
    today = now_local.date()
    done = 0
    with session_factory() as db:
        accounts = list(db.scalars(select(BankAccount).order_by(BankAccount.created_at, BankAccount.id)))
        settled: dict[uuid.UUID, set[date]] = {}
        for acc_id, m in db.execute(select(BankInterestSettlement.account_id, BankInterestSettlement.period_month)):
            settled.setdefault(acc_id, set()).add(m)
    for acc in accounts:
        for period in due_months(acc, settled.get(acc.id, set()), first, today, now_local):
            try:
                with session_factory() as db, db.begin():
                    if settle_account_month(db, acc.id, period, executed_at=now) is not None:
                        done += 1
            except Exception:  # noqa: BLE001 - keep going; the month is retried on the next run
                log.exception("interest settlement failed for one account-month; will retry")
                break  # never settle a later month before an earlier one
    return done
