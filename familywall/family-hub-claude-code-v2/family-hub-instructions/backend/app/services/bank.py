"""Family Bank module: virtual bookkeeping ledger.

Rules enforced here (service layer, not only UI):
- Exactly one bank per family; the creating admin becomes the (unchangeable) banker.
- Only the banker writes: accounts, binding, rates, transactions, reversals.
- A depositor reads only accounts bound to them; everybody else sees nothing (404).
- All writes to one account are serialised with SELECT ... FOR UPDATE on the account row.
- Balance is the signed sum of the ledger; every running balance (ordered by effective_date,
  then sequence) must stay >= 0 after the write, including backdated entries and reversals.
- Idempotency key per account protects against duplicate submissions.
"""

import uuid
from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import clock
from app.core.errors import conflict, forbidden, invalid, not_found
from app.models import Bank, BankAccount, BankInterestRate, BankTransaction, Family, User
from app.schemas.bank import AccountCreate, BankCreate, BindIn, RateCreate, ReverseIn, TransactionCreate
from app.schemas.common import money_str, rate_str
from app.repositories import bank as repo
from app.services import family as family_svc

MODULE_KEY = "bank"
ZERO = repo.ZERO
SERIES_POINTS = 60


# ---------------------------------------------------------------- access

def _guard(db: Session, family_id: uuid.UUID, user: User):  # noqa: ANN202
    fam, m = family_svc.require_member(db, family_id, user)
    family_svc.require_module_enabled(db, family_id, MODULE_KEY)
    return fam, m


def _bank_of(db: Session, family_id: uuid.UUID) -> Bank | None:
    return db.scalar(select(Bank).where(Bank.family_id == family_id))


def _require_bank(db: Session, family_id: uuid.UUID, user: User) -> Bank:
    _guard(db, family_id, user)
    bank = _bank_of(db, family_id)
    if not bank:
        raise not_found("這個家庭尚未建立銀行")
    return bank


def _require_banker(bank: Bank, user: User) -> None:
    if bank.banker_id != user.id:
        raise forbidden("只有銀行管理者可以執行此操作")


def _load_account(
    db: Session, bank: Bank, account_id: uuid.UUID, user: User, *, write: bool = False
) -> BankAccount:
    stmt = select(BankAccount).where(BankAccount.id == account_id, BankAccount.bank_id == bank.id)
    is_banker = bank.banker_id == user.id
    if write and is_banker:
        stmt = stmt.with_for_update()
    acc = db.scalar(stmt)
    if acc is None:
        raise not_found("找不到此帳戶")
    if is_banker:
        return acc
    if acc.owner_id == user.id:
        if write:
            raise forbidden("存款人只能查看帳戶，不能修改")
        return acc
    raise not_found("找不到此帳戶")


def _names(db: Session, ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
    if not ids:
        return {}
    return dict(db.execute(select(User.id, User.display_name).where(User.id.in_(ids))).all())


# ---------------------------------------------------------------- ledger math

ledger = repo.ledger
_balances = repo.balances
_current_rates = repo.current_rates


def account_balance(db: Session, account_id: uuid.UUID) -> Decimal:
    return _balances(db, [account_id])[account_id]


def running_balances(amounts: list[Decimal]) -> list[Decimal]:
    out, bal = [], ZERO
    for a in amounts:
        bal += a
        out.append(bal)
    return out


def ledger_stays_nonnegative(entries: list[tuple[date, int | float, Decimal]]) -> bool:
    """entries: (effective_date, order_key, signed_amount). New entries use order_key=inf."""
    ordered = sorted(entries, key=lambda e: (e[0], e[1]))
    return all(b >= 0 for b in running_balances([e[2] for e in ordered]))


# ---------------------------------------------------------------- serializers

def _person(uid: uuid.UUID, names: dict[uuid.UUID, str]) -> dict[str, Any]:
    return {"id": uid, "display_name": names.get(uid, "")}


def _account_out(acc: BankAccount, names: dict[uuid.UUID, str], balance: Decimal, rate: Decimal) -> dict[str, Any]:
    owner = _person(acc.owner_id, names) if acc.owner_id else None
    return {
        "id": acc.id,
        "display_name": owner["display_name"] if owner else (acc.depositor_label or ""),
        "owner": owner,
        "depositor_label": acc.depositor_label,
        "currency": acc.currency,
        "opening_date": acc.opening_date,
        "balance": money_str(balance),
        "annual_rate": rate_str(rate),
        "created_at": acc.created_at,
    }


def _bank_out(db: Session, bank: Bank, user: User) -> dict[str, Any]:
    names = _names(db, {bank.banker_id})
    out: dict[str, Any] = {
        "id": bank.id,
        "name": bank.name,
        "banker": _person(bank.banker_id, names),
        "my_role": _role(db, bank, user),
        "total_balance": None,
        "account_count": None,
        "created_at": bank.created_at,
    }
    if out["my_role"] == "banker":
        ids = list(db.scalars(select(BankAccount.id).where(BankAccount.bank_id == bank.id)))
        out["account_count"] = len(ids)
        out["total_balance"] = money_str(sum(_balances(db, ids).values(), ZERO))
    return out


def _role(db: Session, bank: Bank, user: User) -> str:
    if bank.banker_id == user.id:
        return "banker"
    owns = db.scalar(
        select(func.count()).select_from(BankAccount).where(
            BankAccount.bank_id == bank.id, BankAccount.owner_id == user.id
        )
    )
    return "depositor" if owns else "none"


def _tx_out(
    tx: BankTransaction, balance_after: Decimal, names: dict[uuid.UUID, str], reversed_by: uuid.UUID | None
) -> dict[str, Any]:
    return {
        "id": tx.id,
        "sequence": tx.sequence,
        "type": tx.type,
        "signed_amount": money_str(tx.signed_amount),
        "balance_after": money_str(balance_after),
        "effective_date": tx.effective_date,
        "memo": tx.memo,
        "actor": _person(tx.actor_id, names),
        "created_at": tx.created_at,
        "reversal_of": tx.reversal_of,
        "reversed_by": reversed_by,
    }


def _ledger_view(db: Session, account_id: uuid.UUID) -> list[dict[str, Any]]:
    """Full ledger, chronological, with running balances (computed before any pagination)."""
    txs = ledger(db, account_id)
    names = _names(db, {t.actor_id for t in txs})
    reversed_by = {t.reversal_of: t.id for t in txs if t.reversal_of}
    bals = running_balances([t.signed_amount for t in txs])
    return [_tx_out(t, b, names, reversed_by.get(t.id)) for t, b in zip(txs, bals, strict=True)]


# ---------------------------------------------------------------- bank

def bank_state(db: Session, family_id: uuid.UUID, user: User) -> dict[str, Any]:
    _, m = _guard(db, family_id, user)
    bank = _bank_of(db, family_id)
    if not bank:
        return {"bank": None, "can_create": m.role == "admin"}
    return {"bank": _bank_out(db, bank, user), "can_create": False}


def create_bank(db: Session, family_id: uuid.UUID, user: User, data: BankCreate) -> dict[str, Any]:
    _, m = _guard(db, family_id, user)
    if m.role != "admin":
        raise forbidden("只有家庭管理員可以建立銀行")
    db.execute(select(Family.id).where(Family.id == family_id).with_for_update())
    if _bank_of(db, family_id):
        raise conflict("這個家庭已經有銀行了", "bank_exists")
    bank = Bank(family_id=family_id, banker_id=user.id, name=data.name)
    db.add(bank)
    try:
        db.flush()
    except IntegrityError:
        raise conflict("這個家庭已經有銀行了", "bank_exists") from None
    db.refresh(bank)
    return _bank_out(db, bank, user)


# ---------------------------------------------------------------- accounts

def list_accounts(db: Session, family_id: uuid.UUID, user: User) -> list[dict[str, Any]]:
    bank = _require_bank(db, family_id, user)
    stmt = select(BankAccount).where(BankAccount.bank_id == bank.id)
    if bank.banker_id != user.id:
        stmt = stmt.where(BankAccount.owner_id == user.id)
    accounts = list(db.scalars(stmt.order_by(BankAccount.created_at, BankAccount.id)))
    ids = [a.id for a in accounts]
    names = _names(db, {a.owner_id for a in accounts if a.owner_id})
    bals, rates = _balances(db, ids), _current_rates(db, ids, clock.today())
    return [_account_out(a, names, bals[a.id], rates[a.id]) for a in accounts]


def _require_family_member(db: Session, family_id: uuid.UUID, user_id: uuid.UUID) -> None:
    if not family_svc.get_membership(db, family_id, user_id):
        raise invalid("指定的使用者不是此家庭成員", "not_family_member")


def create_account(db: Session, family_id: uuid.UUID, user: User, data: AccountCreate) -> dict[str, Any]:
    bank = _require_bank(db, family_id, user)
    _require_banker(bank, user)
    # v0.6 BANK-01: the opening date and time are recorded by the system (Asia/Taipei date +
    # created_at timestamp); there is no manual input. New accounts start at zero.
    opening = clock.today()
    if data.owner_id:
        _require_family_member(db, family_id, data.owner_id)
    acc = BankAccount(
        bank_id=bank.id,
        owner_id=data.owner_id,
        depositor_label=data.depositor_label,
        currency="TWD",
        opening_date=opening,
        created_by=user.id,
    )
    db.add(acc)
    db.flush()
    db.add(BankInterestRate(account_id=acc.id, annual_rate=data.annual_rate, effective_date=opening, created_by=user.id))
    db.flush()
    db.refresh(acc)
    return account_detail(db, family_id, acc.id, user)


def account_detail(db: Session, family_id: uuid.UUID, account_id: uuid.UUID, user: User) -> dict[str, Any]:
    bank = _require_bank(db, family_id, user)
    acc = _load_account(db, bank, account_id, user)
    today = clock.today()
    txs = ledger(db, acc.id)
    by_id = {t.id: t for t in txs}
    balance = sum((t.signed_amount for t in txs), ZERO)
    interest = ZERO
    for t in txs:
        if t.type == "interest" or (t.type == "reversal" and by_id[t.reversal_of].type == "interest"):  # type: ignore[index]
            interest += t.signed_amount
    # end-of-day balance for each ledger date (real data only)
    eod: dict[date, Decimal] = {}
    for t, b in zip(txs, running_balances([t.signed_amount for t in txs]), strict=True):
        eod[t.effective_date] = b
    series = [{"date": d, "balance": money_str(b)} for d, b in sorted(eod.items())][-SERIES_POINTS:]
    names = _names(db, {acc.owner_id} if acc.owner_id else set())
    rate = _current_rates(db, [acc.id], today)[acc.id]
    from app.services import bank_interest, bank_requests

    reserved = bank_requests.reserved_amount(db, acc.id)
    is_banker = bank.banker_id == user.id
    auto = bank_interest.auto_enabled()
    settled_end = bank_interest.last_settled_end(db, acc.id)
    return {
        **_account_out(acc, names, balance, rate),
        "cumulative_interest": money_str(interest),
        "can_write": is_banker,
        "rates": _rates(db, acc.id),
        "balance_series": series,
        # v0.6
        "reserved_amount": money_str(reserved),
        "available_balance": money_str(balance - reserved),
        "is_depositor": acc.owner_id == user.id,
        "can_request": acc.owner_id == user.id,
        # direct ledger entries only for unbound accounts (bound accounts use the request workflow)
        "direct_entry_types": (["deposit", "withdrawal"] if acc.owner_id is None else []) + ([] if auto else ["interest"])
        if is_banker else [],
        "auto_interest": auto,
        "settled_through": settled_end,
    }


def bind_account(db: Session, family_id: uuid.UUID, account_id: uuid.UUID, user: User, data: BindIn) -> dict[str, Any]:
    bank = _require_bank(db, family_id, user)
    acc = _load_account(db, bank, account_id, user, write=True)
    if acc.owner_id is not None:
        raise conflict("此帳戶已綁定成員，MVP 不允許重新綁定", "already_bound")
    _require_family_member(db, family_id, data.user_id)
    acc.owner_id = data.user_id
    db.flush()
    return account_detail(db, family_id, acc.id, user)


# ---------------------------------------------------------------- rates

def _rates(db: Session, account_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = repo.rate_history(db, account_id)
    return [
        {"id": r.id, "annual_rate": rate_str(r.annual_rate), "effective_date": r.effective_date, "created_at": r.created_at}
        for r in rows
    ]


def list_rates(db: Session, family_id: uuid.UUID, account_id: uuid.UUID, user: User) -> list[dict[str, Any]]:
    bank = _require_bank(db, family_id, user)
    acc = _load_account(db, bank, account_id, user)
    return _rates(db, acc.id)


def create_rate(db: Session, family_id: uuid.UUID, account_id: uuid.UUID, user: User, data: RateCreate) -> list[dict[str, Any]]:
    bank = _require_bank(db, family_id, user)
    acc = _load_account(db, bank, account_id, user, write=True)
    today = clock.today()
    eff = data.effective_date or today
    if eff > today:
        raise invalid("生效日期不可晚於今天", "future_date")
    # v0.6 (approved): rate changes are not retroactive; history is kept, never overwritten.
    if eff < today:
        raise invalid("利率調整不溯及既往，生效日期只能是今天", "retroactive_rate")
    db.add(BankInterestRate(account_id=acc.id, annual_rate=data.annual_rate, effective_date=eff, created_by=user.id))
    db.flush()
    if acc.owner_id is not None:
        from app.services import notifications

        notifications.notify(
            db, acc.owner_id, family_id=family_id, module="bank", event_type="bank.rate_changed",
            title="年利率調整", message=f"你的帳戶年利率自 {eff:%Y/%m/%d} 起調整為 {rate_str(data.annual_rate)}%",
            resource_type="bank_account", resource_id=acc.id, link=f"/families/{family_id}/bank/accounts/{acc.id}",
        )
        notifications.queue_event(
            db, [acc.owner_id, bank.banker_id],
            {"type": "bank_changed", "family_id": str(family_id), "account_id": str(acc.id)}, family_id,
        )
    return _rates(db, acc.id)


# ---------------------------------------------------------------- transactions

def list_transactions(
    db: Session, family_id: uuid.UUID, account_id: uuid.UUID, user: User, limit: int, offset: int
) -> dict[str, Any]:
    bank = _require_bank(db, family_id, user)
    acc = _load_account(db, bank, account_id, user)
    view = list(reversed(_ledger_view(db, acc.id)))  # newest first
    return {"items": view[offset : offset + limit], "total": len(view), "limit": limit, "offset": offset}


def _find_view(db: Session, account_id: uuid.UUID, tx_id: uuid.UUID) -> dict[str, Any]:
    return next(v for v in _ledger_view(db, account_id) if v["id"] == tx_id)


def create_transaction(
    db: Session, family_id: uuid.UUID, account_id: uuid.UUID, user: User, data: TransactionCreate
) -> tuple[dict[str, Any], bool]:
    """Returns (transaction, created). created=False means an idempotent replay."""
    bank = _require_bank(db, family_id, user)
    acc = _load_account(db, bank, account_id, user, write=True)  # row lock held until commit
    today = clock.today()
    eff = data.effective_date or today
    signed = data.amount if data.type in ("deposit", "interest") else -data.amount

    existing = db.scalar(
        select(BankTransaction).where(
            BankTransaction.account_id == acc.id, BankTransaction.idempotency_key == data.idempotency_key
        )
    )
    if existing:
        same = (
            existing.type == data.type
            and existing.signed_amount == signed
            and (data.effective_date is None or existing.effective_date == data.effective_date)
            and (existing.memo or None) == (data.memo or None)
        )
        if not same:
            raise conflict("此請求識別碼已用於另一筆交易", "idempotency_mismatch")
        return _find_view(db, acc.id, existing.id), False

    if eff > today:
        raise invalid("交易日期不可晚於今天", "future_date")
    if eff < acc.opening_date:
        raise invalid("交易日期不可早於開戶日期", "before_opening")
    from app.services import bank_interest

    # v0.6 (approved): bound accounts move money only through deposit/withdrawal requests;
    # the banker records directly only for unbound accounts.
    if data.type in ("deposit", "withdrawal") and acc.owner_id is not None:
        raise conflict("已綁定存款人的帳戶，存款與提款需由存款人申請並經確認", "use_request_workflow")
    if data.type == "interest" and bank_interest.auto_enabled():
        raise conflict("已啟用每月自動結算利息，不能手動新增利息", "manual_interest_disabled")
    closed = bank_interest.last_settled_end(db, acc.id)
    if closed is not None and eff <= closed:
        raise conflict(f"{closed:%Y-%m} 以前的月份已結算利息，不能再補登", "period_closed")

    txs = ledger(db, acc.id)
    entries = [(t.effective_date, t.sequence, t.signed_amount) for t in txs]
    entries.append((eff, float("inf"), signed))
    if not ledger_stays_nonnegative(entries):
        raise conflict("餘額不足：此交易會使帳戶在某個日期出現負餘額", "insufficient_balance")

    tx = BankTransaction(
        account_id=acc.id,
        type=data.type,
        signed_amount=signed,
        effective_date=eff,
        memo=data.memo or None,
        actor_id=user.id,
        idempotency_key=data.idempotency_key,
    )
    db.add(tx)
    db.flush()
    return _find_view(db, acc.id, tx.id), True


def reverse_transaction(
    db: Session, family_id: uuid.UUID, account_id: uuid.UUID, tx_id: uuid.UUID, user: User, data: ReverseIn
) -> tuple[dict[str, Any], bool]:
    bank = _require_bank(db, family_id, user)
    acc = _load_account(db, bank, account_id, user, write=True)
    orig = db.scalar(
        select(BankTransaction).where(BankTransaction.id == tx_id, BankTransaction.account_id == acc.id)
    )
    if orig is None:
        raise not_found("找不到此交易")
    if orig.type == "reversal":
        raise invalid("沖正紀錄不可再次沖正", "cannot_reverse_reversal")
    key = data.idempotency_key or f"reverse-{orig.id}"
    prior = db.scalar(select(BankTransaction).where(BankTransaction.reversal_of == orig.id))
    if prior:
        if prior.idempotency_key == key:
            return _find_view(db, acc.id, prior.id), False
        raise conflict("此交易已沖正過", "already_reversed")

    from app.services import bank_interest, bank_requests

    # A reversal normally keeps the original date. If that date lies in a month whose interest is
    # already settled, the correction is booked today instead (settled months stay closed).
    closed = bank_interest.last_settled_end(db, acc.id)
    rev_date = orig.effective_date if closed is None or orig.effective_date > closed else clock.today()
    txs = ledger(db, acc.id)
    entries = [(t.effective_date, t.sequence, t.signed_amount) for t in txs]
    entries.append((rev_date, float("inf"), -orig.signed_amount))
    if not ledger_stays_nonnegative(entries):
        raise conflict("無法沖正：沖正後帳戶會在某個日期出現負餘額", "insufficient_balance")
    reserved = bank_requests.reserved_amount(db, acc.id)
    if sum((e[2] for e in entries), ZERO) < reserved:
        raise conflict("無法沖正：沖正後餘額會低於待處理提款的保留金額", "insufficient_available")

    rev = BankTransaction(
        account_id=acc.id,
        type="reversal",
        signed_amount=-orig.signed_amount,
        effective_date=rev_date,
        memo=data.reason,
        actor_id=user.id,
        reversal_of=orig.id,
        idempotency_key=key,
    )
    db.add(rev)
    try:
        db.flush()
    except IntegrityError:
        raise conflict("此交易已沖正過", "already_reversed") from None
    return _find_view(db, acc.id, rev.id), True


# ---------------------------------------------------------------- family hooks

@family_svc.register_removal_guard
def _bank_ties(db: Session, family_id: uuid.UUID, user_id: uuid.UUID) -> str | None:
    bank = _bank_of(db, family_id)
    if not bank:
        return None
    if bank.banker_id == user_id:
        return "此成員是家庭銀行管理者，MVP 不允許移除或離開"
    has_acc = db.scalar(
        select(func.count()).select_from(BankAccount).where(
            BankAccount.bank_id == bank.id, BankAccount.owner_id == user_id
        )
    )
    if has_acc:
        return "此成員在家庭銀行有綁定帳戶，MVP 不允許移除或離開"
    return None


@family_svc.register_summary_provider(MODULE_KEY)
def _summary(db: Session, family_id: uuid.UUID, user: User) -> dict[str, Any]:
    bank = _bank_of(db, family_id)
    if not bank:
        return {"exists": False}
    role = _role(db, bank, user)
    out: dict[str, Any] = {"exists": True, "role": role}
    if role == "banker":
        ids = list(db.scalars(select(BankAccount.id).where(BankAccount.bank_id == bank.id)))
        out["account_count"] = len(ids)
        out["total_balance"] = money_str(sum(_balances(db, ids).values(), ZERO))
    elif role == "depositor":
        ids = list(
            db.scalars(select(BankAccount.id).where(BankAccount.bank_id == bank.id, BankAccount.owner_id == user.id))
        )
        out["account_count"] = len(ids)
        out["total_balance"] = money_str(sum(_balances(db, ids).values(), ZERO))
    return out
