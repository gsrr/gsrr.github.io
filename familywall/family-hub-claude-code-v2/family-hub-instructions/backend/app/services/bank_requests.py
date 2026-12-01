"""Deposit and withdrawal requests (SPEC v0.6 BANK-04/05; reservation/cancel/reject rules approved).

State machine (explicit; anything else is rejected with 409 invalid_transition):

    deposit:    pending_banker_confirmation --banker confirms received--> completed (+ledger deposit)
    withdrawal: pending_banker_confirmation --banker confirms delivered--> pending_depositor_confirmation
                pending_depositor_confirmation --depositor confirms received--> completed (+ledger withdrawal)
    both:       pending_banker_confirmation --depositor cancels--> cancelled
                pending_banker_confirmation --banker rejects (reason)--> rejected
    After the banker confirmed a withdrawal delivery it can no longer be cancelled or rejected
    (disputes are handled outside the app in this release).

Money rules:
- pending requests are not ledger entries: no balance change, no interest
- a withdrawal reserves its amount from submission until it completes, is cancelled or rejected:
      available = balance - sum(open withdrawal requests)
  submission requires amount <= available (checked under the account row lock, so concurrent requests
  can never reserve more than the balance)
- completion posts exactly one ledger entry dated today (idempotency key "request-<id>", unique per
  account, plus a unique ledger_transaction_id): repeated or concurrent confirmations cannot post twice
- only the account's bound depositor submits, cancels and confirms receipt; only the banker confirms
  and rejects. A banker who is also the depositor of an account performs both roles step by step.
- unbound accounts have no depositor and no requests (the banker records their entries directly)
"""

import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import clock
from app.core.errors import AppError, conflict, forbidden, invalid, not_found
from app.models import Bank, BankAccount, BankTransaction, BankTransactionRequest, User
from app.models.bank import OPEN_REQUEST_STATUSES
from app.schemas.common import money_str
from app.services import bank as bank_svc
from app.services import notifications

PENDING_BANKER = "pending_banker_confirmation"
PENDING_DEPOSITOR = "pending_depositor_confirmation"
KIND_LABEL = {"deposit": "存款", "withdrawal": "提款"}


def invalid_transition(msg: str = "此申請目前的狀態不能執行這個操作") -> AppError:
    return AppError(409, "invalid_transition", msg)


# ---------------------------------------------------------------- helpers

def reserved_amount(db: Session, account_id: uuid.UUID) -> Decimal:
    return db.scalar(
        select(func.coalesce(func.sum(BankTransactionRequest.amount), 0)).where(
            BankTransactionRequest.account_id == account_id,
            BankTransactionRequest.kind == "withdrawal",
            BankTransactionRequest.status.in_(OPEN_REQUEST_STATUSES),
        )
    ) or Decimal("0")


def _lock_account(db: Session, bank: Bank, account_id: uuid.UUID, user: User) -> BankAccount:
    """Visibility check (banker or bound depositor, 404 otherwise), then row lock."""
    bank_svc._load_account(db, bank, account_id, user)  # noqa: SLF001 - shared access rules
    acc = db.scalar(select(BankAccount).where(BankAccount.id == account_id).with_for_update())
    assert acc is not None
    return acc


def _lock_request(db: Session, acc: BankAccount, request_id: uuid.UUID) -> BankTransactionRequest:
    req = db.scalar(
        select(BankTransactionRequest)
        .where(BankTransactionRequest.id == request_id, BankTransactionRequest.account_id == acc.id)
        .with_for_update()
    )
    if req is None:
        raise not_found("找不到此申請")
    return req


def _link(bank: Bank, acc: BankAccount, req: BankTransactionRequest) -> str:
    return f"/families/{bank.family_id}/bank/accounts/{acc.id}?request={req.id}"


def _notify(db: Session, bank: Bank, acc: BankAccount, req: BankTransactionRequest, recipient: uuid.UUID,
            event: str, title: str, message: str) -> None:
    notifications.notify(
        db, recipient, family_id=bank.family_id, module="bank", event_type=event, title=title, message=message,
        resource_type="bank_request", resource_id=req.id, link=_link(bank, acc, req),
    )


def _changed(db: Session, bank: Bank, acc: BankAccount) -> None:
    """Non-persistent hint for every party of the account (all their tabs refresh)."""
    users = [bank.banker_id] + ([acc.owner_id] if acc.owner_id else [])
    notifications.queue_event(
        db, users, {"type": "bank_changed", "family_id": str(bank.family_id), "account_id": str(acc.id)}, bank.family_id
    )


def _who(db: Session, uid: uuid.UUID) -> str:
    return db.scalar(select(User.display_name).where(User.id == uid)) or ""


def request_out(req: BankTransactionRequest, names: dict[uuid.UUID, str], acc: BankAccount, bank: Bank, user: User) -> dict[str, Any]:
    is_banker = bank.banker_id == user.id
    is_depositor = acc.owner_id == user.id
    pending_b, pending_d = req.status == PENDING_BANKER, req.status == PENDING_DEPOSITOR
    return {
        "id": req.id,
        "account_id": req.account_id,
        "account_name": names.get(acc.owner_id, "") if acc.owner_id else (acc.depositor_label or ""),
        "kind": req.kind,
        "amount": money_str(req.amount),
        "memo": req.memo,
        "status": req.status,
        "requested_by": {"id": req.requested_by, "display_name": names.get(req.requested_by, "")},
        "created_at": req.created_at,
        "banker_confirmed_at": req.banker_confirmed_at,
        "depositor_confirmed_at": req.depositor_confirmed_at,
        "closed_at": req.closed_at,
        "reject_reason": req.reject_reason,
        "ledger_transaction_id": req.ledger_transaction_id,
        "actions": {
            "banker_confirm": is_banker and pending_b,
            "reject": is_banker and pending_b,
            "cancel": is_depositor and pending_b,
            "depositor_confirm": is_depositor and pending_d,
        },
    }


def _out(db: Session, req: BankTransactionRequest, acc: BankAccount, bank: Bank, user: User) -> dict[str, Any]:
    names = bank_svc._names(db, {req.requested_by} | ({acc.owner_id} if acc.owner_id else set()))  # noqa: SLF001
    return request_out(req, names, acc, bank, user)


# ---------------------------------------------------------------- read

def list_requests(
    db: Session, family_id: uuid.UUID, user: User, account_id: uuid.UUID | None = None, open_only: bool = True, limit: int = 50
) -> list[dict[str, Any]]:
    bank = bank_svc._require_bank(db, family_id, user)  # noqa: SLF001
    stmt = select(BankTransactionRequest, BankAccount).join(BankAccount, BankAccount.id == BankTransactionRequest.account_id).where(
        BankAccount.bank_id == bank.id
    )
    if bank.banker_id != user.id:
        stmt = stmt.where(BankAccount.owner_id == user.id)
    if account_id is not None:
        bank_svc._load_account(db, bank, account_id, user)  # noqa: SLF001 - 404 for invisible accounts
        stmt = stmt.where(BankTransactionRequest.account_id == account_id)
    if open_only:
        stmt = stmt.where(BankTransactionRequest.status.in_(OPEN_REQUEST_STATUSES))
    rows = db.execute(stmt.order_by(BankTransactionRequest.created_at.desc(), BankTransactionRequest.id).limit(limit)).all()
    ids = {r.requested_by for r, _ in rows} | {a.owner_id for _, a in rows if a.owner_id}
    names = bank_svc._names(db, ids)  # noqa: SLF001
    return [request_out(r, names, a, bank, user) for r, a in rows]


# ---------------------------------------------------------------- create

def create_request(
    db: Session, family_id: uuid.UUID, account_id: uuid.UUID, user: User,
    kind: str, amount: Decimal, memo: str | None, idempotency_key: str,
) -> tuple[dict[str, Any], bool]:
    bank = bank_svc._require_bank(db, family_id, user)  # noqa: SLF001
    acc = _lock_account(db, bank, account_id, user)
    if acc.owner_id != user.id:
        raise forbidden("只有此帳戶的存款人可以提出存款或提款申請")
    existing = db.scalar(select(BankTransactionRequest).where(
        BankTransactionRequest.account_id == acc.id, BankTransactionRequest.idempotency_key == idempotency_key
    ))
    if existing is not None:
        if (existing.kind, existing.amount, existing.memo or None) != (kind, amount, memo or None):
            raise conflict("此請求識別碼已用於另一筆申請", "idempotency_mismatch")
        return _out(db, existing, acc, bank, user), False
    if kind == "withdrawal":
        available = bank_svc.account_balance(db, acc.id) - reserved_amount(db, acc.id)
        if amount > available:
            raise conflict(f"可用餘額不足（可用 NT$ {money_str(max(available, Decimal(0)))}）", "insufficient_available")
    req = BankTransactionRequest(
        account_id=acc.id, kind=kind, amount=amount, memo=memo or None, status=PENDING_BANKER,
        requested_by=user.id, idempotency_key=idempotency_key, created_at=clock.utcnow(),
    )
    db.add(req)
    db.flush()
    _notify(db, bank, acc, req, bank.banker_id, f"bank.{kind}_requested", f"新{KIND_LABEL[kind]}申請",
            f"{_who(db, user.id)} 申請{KIND_LABEL[kind]} NT$ {amount:,.2f}，請確認")
    _changed(db, bank, acc)
    return _out(db, req, acc, bank, user), True


# ---------------------------------------------------------------- transitions

def _post_ledger(db: Session, acc: BankAccount, req: BankTransactionRequest, actor: uuid.UUID) -> BankTransaction:
    signed = req.amount if req.kind == "deposit" else -req.amount
    today = clock.today()
    if req.kind == "withdrawal":
        entries = [(t.effective_date, t.sequence, t.signed_amount) for t in bank_svc.ledger(db, acc.id)]
        entries.append((today, float("inf"), signed))
        if not bank_svc.ledger_stays_nonnegative(entries):
            raise conflict("餘額不足，無法完成提款", "insufficient_balance")
    tx = BankTransaction(
        account_id=acc.id, type=req.kind, signed_amount=signed, effective_date=today,
        memo=req.memo, actor_id=actor, idempotency_key=f"request-{req.id}",
    )
    db.add(tx)
    db.flush()
    return tx


def banker_confirm(db: Session, family_id: uuid.UUID, account_id: uuid.UUID, request_id: uuid.UUID, user: User) -> dict[str, Any]:
    """Deposit: money received -> completed. Withdrawal: money delivered -> awaiting depositor."""
    bank = bank_svc._require_bank(db, family_id, user)  # noqa: SLF001
    acc = _lock_account(db, bank, account_id, user)
    if bank.banker_id != user.id:
        raise forbidden("只有銀行管理者可以確認")
    req = _lock_request(db, acc, request_id)
    now = clock.utcnow()
    if req.status != PENDING_BANKER:
        already = req.banker_confirmed_at is not None and req.status in (PENDING_DEPOSITOR, "completed")
        if already:  # duplicate confirmation: no second effect
            return _out(db, req, acc, bank, user)
        raise invalid_transition()
    req.banker_confirmed_at, req.banker_confirmed_by = now, user.id
    if req.kind == "deposit":
        tx = _post_ledger(db, acc, req, user.id)
        req.status, req.ledger_transaction_id, req.closed_at, req.closed_by = "completed", tx.id, now, user.id
        db.flush()
        if acc.owner_id:
            _notify(db, bank, acc, req, acc.owner_id, "bank.deposit_completed", "存款已入帳",
                    f"存款 NT$ {req.amount:,.2f} 已由銀行管理者確認收到並入帳")
    else:
        req.status = PENDING_DEPOSITOR
        db.flush()
        if acc.owner_id:
            _notify(db, bank, acc, req, acc.owner_id, "bank.withdrawal_delivered", "提款已交付，請確認收到",
                    f"銀行管理者已交付提款 NT$ {req.amount:,.2f}，收到後請按「確認收到款項」")
    _changed(db, bank, acc)
    return _out(db, req, acc, bank, user)


def depositor_confirm(db: Session, family_id: uuid.UUID, account_id: uuid.UUID, request_id: uuid.UUID, user: User) -> dict[str, Any]:
    """Withdrawal only: the depositor confirms the money was received -> ledger withdrawal posted."""
    bank = bank_svc._require_bank(db, family_id, user)  # noqa: SLF001
    acc = _lock_account(db, bank, account_id, user)
    if acc.owner_id != user.id:
        raise forbidden("只有此帳戶的存款人可以確認收到款項")
    req = _lock_request(db, acc, request_id)
    if req.kind != "withdrawal":
        raise invalid_transition("存款不需要存款人確認")
    if req.status == "completed":
        return _out(db, req, acc, bank, user)  # duplicate confirmation: no second deduction
    if req.status != PENDING_DEPOSITOR:
        raise invalid_transition("銀行管理者尚未確認交付款項")
    now = clock.utcnow()
    tx = _post_ledger(db, acc, req, user.id)
    req.depositor_confirmed_at = now
    req.status, req.ledger_transaction_id, req.closed_at, req.closed_by = "completed", tx.id, now, user.id
    db.flush()
    _notify(db, bank, acc, req, bank.banker_id, "bank.withdrawal_completed", "提款完成",
            f"{_who(db, user.id)} 已確認收到提款 NT$ {req.amount:,.2f}，已完成扣款")
    _changed(db, bank, acc)
    return _out(db, req, acc, bank, user)


def cancel(db: Session, family_id: uuid.UUID, account_id: uuid.UUID, request_id: uuid.UUID, user: User) -> dict[str, Any]:
    bank = bank_svc._require_bank(db, family_id, user)  # noqa: SLF001
    acc = _lock_account(db, bank, account_id, user)
    if acc.owner_id != user.id:
        raise forbidden("只有提出申請的存款人可以取消")
    req = _lock_request(db, acc, request_id)
    if req.status == "cancelled":
        return _out(db, req, acc, bank, user)
    if req.status != PENDING_BANKER:
        raise invalid_transition("銀行管理者確認後就不能取消")
    req.status, req.closed_at, req.closed_by = "cancelled", clock.utcnow(), user.id
    db.flush()
    _notify(db, bank, acc, req, bank.banker_id, "bank.request_cancelled", f"{KIND_LABEL[req.kind]}申請已取消",
            f"{_who(db, user.id)} 取消了 NT$ {req.amount:,.2f} 的{KIND_LABEL[req.kind]}申請")
    _changed(db, bank, acc)
    return _out(db, req, acc, bank, user)


def reject(db: Session, family_id: uuid.UUID, account_id: uuid.UUID, request_id: uuid.UUID, user: User, reason: str) -> dict[str, Any]:
    bank = bank_svc._require_bank(db, family_id, user)  # noqa: SLF001
    acc = _lock_account(db, bank, account_id, user)
    if bank.banker_id != user.id:
        raise forbidden("只有銀行管理者可以拒絕申請")
    req = _lock_request(db, acc, request_id)
    if req.status == "rejected":
        return _out(db, req, acc, bank, user)
    if req.status != PENDING_BANKER:
        raise invalid_transition("已確認的申請不能拒絕")
    req.status, req.closed_at, req.closed_by, req.reject_reason = "rejected", clock.utcnow(), user.id, reason
    db.flush()
    if acc.owner_id:
        _notify(db, bank, acc, req, acc.owner_id, "bank.request_rejected", f"{KIND_LABEL[req.kind]}申請遭拒絕",
                f"NT$ {req.amount:,.2f} 的{KIND_LABEL[req.kind]}申請被拒絕：{reason}")
    _changed(db, bank, acc)
    return _out(db, req, acc, bank, user)


# ---------------------------------------------------------------- family hook

def has_open_requests(db: Session, account_id: uuid.UUID) -> bool:
    return bool(db.scalar(select(func.count()).select_from(BankTransactionRequest).where(
        BankTransactionRequest.account_id == account_id, BankTransactionRequest.status.in_(OPEN_REQUEST_STATUSES)
    )))


def account_of_request(db: Session, family_id: uuid.UUID, request_id: uuid.UUID) -> uuid.UUID:
    """Account id of a request that belongs to this family's bank (404 otherwise).
    Authorization is NOT decided here: the transition functions re-check the caller's role."""
    from app.models import Bank

    acc_id = db.scalar(
        select(BankTransactionRequest.account_id)
        .join(BankAccount, BankAccount.id == BankTransactionRequest.account_id)
        .join(Bank, Bank.id == BankAccount.bank_id)
        .where(BankTransactionRequest.id == request_id, Bank.family_id == family_id)
    )
    if acc_id is None:
        raise not_found("找不到此申請")
    return acc_id
