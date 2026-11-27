"""v0.6 BANK-01/04/05: automatic opening date, deposit and withdrawal request workflows,
withdrawal reservation, cancel/reject (approved rules), authorization and concurrency."""

import threading
from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.main import app
from app.models import BankTransaction, BankTransactionRequest, Notification
from tests.conftest import Api, new_key


def B(fid):
    return f"/api/families/{fid}/bank"


@pytest.fixture
def bank(family_pair, api_factory):
    """alice = admin + banker, bob = depositor of account `aid`, carol = member without account."""
    alice, bob, fid = family_pair
    carol = api_factory().register("carol", "Carol")
    carol.join(alice.invite(fid))
    assert alice.post(B(fid), json={"confirm": True}).status_code == 201
    aid = alice.post(f"{B(fid)}/accounts", json={"owner_id": bob.id}).json()["id"]
    return alice, bob, carol, fid, aid


def R(fid, aid, rid=None, action=None):
    u = f"{B(fid)}/accounts/{aid}/requests"
    return u + (f"/{rid}" if rid else "") + (f"/{action}" if action else "")


def submit(api, fid, aid, kind="deposit", amount="100.00", key=None, memo=None):
    body = {"kind": kind, "amount": amount, "idempotency_key": key or new_key()}
    if memo:
        body["memo"] = memo
    return api.post(R(fid, aid), json=body)


def detail(api, fid, aid):
    return api.get(f"{B(fid)}/accounts/{aid}").json()


def deposit(bob, alice, fid, aid, amount="100.00"):
    rid = submit(bob, fid, aid, "deposit", amount).json()["id"]
    assert alice.post(R(fid, aid, rid, "banker-confirm")).json()["status"] == "completed"


# ---------------------------------------------------------------- BANK-01 opening date

def test_opening_date_is_recorded_by_the_system(bank, freeze_today):
    alice, bob, _, fid, _ = bank
    freeze_today(date(2026, 11, 27))
    r = alice.post(f"{B(fid)}/accounts", json={"depositor_label": "小寶"})
    assert r.status_code == 201 and r.json()["opening_date"] == "2026-11-27" and r.json()["created_at"]
    assert r.json()["balance"] == "0.00"  # new accounts start at zero
    # a manual date is no longer accepted
    assert alice.post(f"{B(fid)}/accounts", json={"depositor_label": "x", "opening_date": "2026-01-01"}).status_code == 422


# ---------------------------------------------------------------- deposit workflow

def test_deposit_workflow(bank, db):
    alice, bob, _, fid, aid = bank
    r = submit(bob, fid, aid, "deposit", "500.00", memo="壓歲錢")
    assert r.status_code == 201
    req = r.json()
    assert req["status"] == "pending_banker_confirmation" and req["actions"]["cancel"] is True
    # pending: not part of the ledger
    assert detail(bob, fid, aid)["balance"] == "0.00"
    assert alice.get(f"{B(fid)}/accounts/{aid}/transactions").json()["total"] == 0
    assert alice.get(f"{B(fid)}/requests").json()[0]["actions"]["banker_confirm"] is True
    # depositor cannot confirm their own deposit
    assert bob.post(R(fid, aid, req["id"], "banker-confirm")).status_code == 403
    assert bob.post(R(fid, aid, req["id"], "depositor-confirm")).status_code == 409
    done = alice.post(R(fid, aid, req["id"], "banker-confirm"))
    assert done.status_code == 200 and done.json()["status"] == "completed"
    d = detail(bob, fid, aid)
    assert d["balance"] == "500.00" and d["available_balance"] == "500.00"
    tx = alice.get(f"{B(fid)}/accounts/{aid}/transactions").json()["items"][0]
    assert (tx["type"], tx["signed_amount"], tx["memo"], tx["id"]) == ("deposit", "500.00", "壓歲錢", done.json()["ledger_transaction_id"])
    # duplicate confirmation: same result, no second ledger entry
    again = alice.post(R(fid, aid, req["id"], "banker-confirm"))
    assert again.status_code == 200 and again.json()["ledger_transaction_id"] == done.json()["ledger_transaction_id"]
    assert len(db.scalars(select(BankTransaction)).all()) == 1
    # a completed request cannot be cancelled or rejected
    assert bob.post(R(fid, aid, req["id"], "cancel")).status_code == 409
    assert alice.post(R(fid, aid, req["id"], "reject"), json={"reason": "x"}).status_code == 409


# ---------------------------------------------------------------- withdrawal workflow

def test_withdrawal_workflow_needs_both_confirmations(bank, db):
    alice, bob, _, fid, aid = bank
    deposit(bob, alice, fid, aid, "10000.00")
    req = submit(bob, fid, aid, "withdrawal", "8000.00").json()
    d = detail(bob, fid, aid)
    assert (d["balance"], d["reserved_amount"], d["available_balance"]) == ("10000.00", "8000.00", "2000.00")
    # the depositor cannot skip the banker
    assert bob.post(R(fid, aid, req["id"], "depositor-confirm")).json()["code"] == "invalid_transition"
    delivered = alice.post(R(fid, aid, req["id"], "banker-confirm")).json()
    assert delivered["status"] == "pending_depositor_confirmation" and delivered["actions"]["depositor_confirm"] is False
    # banker confirmation alone deducts nothing
    assert detail(alice, fid, aid)["balance"] == "10000.00"
    # only the depositor completes it; the banker cannot
    assert alice.post(R(fid, aid, req["id"], "depositor-confirm")).status_code == 403
    # after delivery: no cancel, no reject (approved rule)
    assert bob.post(R(fid, aid, req["id"], "cancel")).status_code == 409
    assert alice.post(R(fid, aid, req["id"], "reject"), json={"reason": "x"}).status_code == 409
    done = bob.post(R(fid, aid, req["id"], "depositor-confirm"))
    assert done.status_code == 200 and done.json()["status"] == "completed"
    d = detail(bob, fid, aid)
    assert (d["balance"], d["reserved_amount"], d["available_balance"]) == ("2000.00", "0.00", "2000.00")
    # duplicate final confirmation: no second deduction
    assert bob.post(R(fid, aid, req["id"], "depositor-confirm")).status_code == 200
    assert alice.post(R(fid, aid, req["id"], "banker-confirm")).status_code == 200
    assert detail(bob, fid, aid)["balance"] == "2000.00"
    assert len([t for t in db.scalars(select(BankTransaction)) if t.type == "withdrawal"]) == 1


def test_reservation_blocks_over_commitment(bank):
    alice, bob, _, fid, aid = bank
    deposit(bob, alice, fid, aid, "10000.00")
    assert submit(bob, fid, aid, "withdrawal", "8000.00").status_code == 201
    r = submit(bob, fid, aid, "withdrawal", "2000.01")
    assert r.status_code == 409 and r.json()["code"] == "insufficient_available"
    assert submit(bob, fid, aid, "withdrawal", "2000.00").status_code == 201
    assert detail(bob, fid, aid)["available_balance"] == "0.00"
    # pending deposits do not raise the available balance
    submit(bob, fid, aid, "deposit", "500.00")
    assert submit(bob, fid, aid, "withdrawal", "1.00").status_code == 409


def test_cancel_and_reject_release_the_reservation(bank, db):
    alice, bob, _, fid, aid = bank
    deposit(bob, alice, fid, aid, "1000.00")
    w1 = submit(bob, fid, aid, "withdrawal", "600.00").json()
    w2 = submit(bob, fid, aid, "withdrawal", "400.00").json()
    assert detail(bob, fid, aid)["available_balance"] == "0.00"
    # only the depositor cancels, only the banker rejects (with a reason)
    assert alice.post(R(fid, aid, w1["id"], "cancel")).status_code == 403
    assert bob.post(R(fid, aid, w2["id"], "reject"), json={"reason": "x"}).status_code == 403
    assert alice.post(R(fid, aid, w2["id"], "reject"), json={}).status_code == 422
    c = bob.post(R(fid, aid, w1["id"], "cancel"))
    assert c.status_code == 200 and c.json()["status"] == "cancelled"
    rj = alice.post(R(fid, aid, w2["id"], "reject"), json={"reason": "本月不提款"})
    assert rj.json()["status"] == "rejected" and rj.json()["reject_reason"] == "本月不提款"
    d = detail(bob, fid, aid)
    assert (d["balance"], d["reserved_amount"], d["available_balance"]) == ("1000.00", "0.00", "1000.00")
    # closed requests cannot be confirmed afterwards
    assert alice.post(R(fid, aid, w1["id"], "banker-confirm")).json()["code"] == "invalid_transition"
    assert alice.post(R(fid, aid, w2["id"], "banker-confirm")).json()["code"] == "invalid_transition"
    # repeated cancel/reject are harmless
    assert bob.post(R(fid, aid, w1["id"], "cancel")).status_code == 200
    assert len(db.scalars(select(BankTransaction)).all()) == 1  # only the deposit


def test_idempotent_submission(bank):
    alice, bob, _, fid, aid = bank
    key = new_key()
    r1, r2 = submit(bob, fid, aid, "deposit", "5.00", key=key), submit(bob, fid, aid, "deposit", "5.00", key=key)
    assert (r1.status_code, r2.status_code) == (201, 200) and r1.json()["id"] == r2.json()["id"]
    assert submit(bob, fid, aid, "deposit", "6.00", key=key).json()["code"] == "idempotency_mismatch"


@pytest.mark.parametrize("amount", ["0", "-1", "1.234", 5, "abc"])
def test_invalid_amounts(bank, amount):
    _, bob, _, fid, aid = bank
    assert submit(bob, fid, aid, "deposit", amount).status_code == 422


def test_client_cannot_set_state_or_balance(bank):
    alice, bob, _, fid, aid = bank
    body = {"kind": "deposit", "amount": "1.00", "idempotency_key": new_key(), "status": "completed"}
    assert bob.post(R(fid, aid), json=body).status_code == 422
    # bound accounts: no direct ledger writes, not even by the banker
    r = alice.post(f"{B(fid)}/accounts/{aid}/transactions", json={"type": "deposit", "amount": "1.00", "idempotency_key": new_key()})
    assert r.status_code == 409 and r.json()["code"] == "use_request_workflow"
    assert bob.post(f"{B(fid)}/accounts/{aid}/transactions", json={"type": "deposit", "amount": "1.00", "idempotency_key": new_key()}).status_code == 403
    # there is no endpoint to edit a request or a ledger entry
    assert bob.patch(R(fid, aid, new_key()), json={"status": "completed"}).status_code in (404, 405)


def test_unbound_account_banker_records_directly(bank):
    alice, bob, _, fid, _ = bank
    uaid = alice.post(f"{B(fid)}/accounts", json={"depositor_label": "小寶"}).json()["id"]
    assert detail(alice, fid, uaid)["direct_entry_types"] == ["deposit", "withdrawal", "interest"]
    r = alice.post(f"{B(fid)}/accounts/{uaid}/transactions", json={"type": "deposit", "amount": "30.00", "idempotency_key": new_key()})
    assert r.status_code == 201
    # nobody can submit requests for an unbound account
    assert submit(alice, fid, uaid).status_code == 403
    assert submit(bob, fid, uaid).status_code == 404
    # after binding, the account switches to the request workflow
    alice.post(f"{B(fid)}/accounts/{uaid}/bind", json={"user_id": bob.id})
    assert detail(alice, fid, uaid)["direct_entry_types"] == ["interest"]
    assert submit(bob, fid, uaid, "withdrawal", "30.00").status_code == 201


def test_banker_who_is_also_depositor_does_both_steps(family_pair):
    alice, _, fid = family_pair
    alice.post(B(fid), json={"confirm": True})
    own = alice.post(f"{B(fid)}/accounts", json={"owner_id": alice.id}).json()["id"]
    dep = submit(alice, fid, own, "deposit", "100.00").json()
    assert dep["actions"] == {"banker_confirm": True, "reject": True, "cancel": True, "depositor_confirm": False}
    assert alice.post(R(fid, own, dep["id"], "banker-confirm")).json()["status"] == "completed"
    w = submit(alice, fid, own, "withdrawal", "40.00").json()
    step1 = alice.post(R(fid, own, w["id"], "banker-confirm")).json()
    assert step1["status"] == "pending_depositor_confirmation"  # not skipped
    assert detail(alice, fid, own)["balance"] == "100.00"
    assert alice.post(R(fid, own, w["id"], "depositor-confirm")).json()["status"] == "completed"
    assert detail(alice, fid, own)["balance"] == "60.00"


# ---------------------------------------------------------------- authorization

def test_authorization_and_isolation(bank, api_factory):
    alice, bob, carol, fid, aid = bank
    rid = submit(bob, fid, aid).json()["id"]
    # other members (also a second admin) see and do nothing
    for who in (carol,):
        assert submit(who, fid, aid).status_code == 404
        assert who.get(R(fid, aid)).status_code == 404
        assert who.post(R(fid, aid, rid, "banker-confirm")).status_code == 404
        assert who.post(R(fid, aid, rid, "cancel")).status_code == 404
        assert who.get(f"{B(fid)}/requests").json() == []
    # another family
    eve = api_factory().register("eve")
    efid = eve.create_family()["id"]
    eve.post(B(efid), json={"confirm": True})
    assert eve.get(R(fid, aid)).status_code == 404
    assert eve.post(R(efid, aid, rid, "banker-confirm")).status_code == 404
    assert eve.post(R(fid, aid, rid, "banker-confirm")).status_code == 404
    # depositor sees only own requests
    assert [r["id"] for r in bob.get(f"{B(fid)}/requests").json()] == [rid]


def test_reversal_cannot_undercut_reserved_withdrawals(bank):
    alice, bob, _, fid, aid = bank
    deposit(bob, alice, fid, aid, "100.00")
    tx_id = alice.get(f"{B(fid)}/accounts/{aid}/transactions").json()["items"][0]["id"]
    submit(bob, fid, aid, "withdrawal", "80.00")
    r = alice.post(f"{B(fid)}/accounts/{aid}/transactions/{tx_id}/reverse", json={"reason": "錯誤"})
    assert r.status_code == 409 and r.json()["code"] == "insufficient_available"


# ---------------------------------------------------------------- concurrency

def _clone(api: Api) -> Api:
    c = Api.__new__(Api)
    c.c = TestClient(app)
    c.c.cookies.update(api.c.cookies)
    c.csrf = api.csrf
    return c


def _parallel(n, fn):
    out, lock = [], threading.Lock()

    def run(i):
        r = fn(i)
        with lock:
            out.append(r.status_code)

    ts = [threading.Thread(target=run, args=(i,)) for i in range(n)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    return sorted(out)


def test_concurrent_withdrawal_requests_never_over_reserve(bank):
    alice, bob, _, fid, aid = bank
    deposit(bob, alice, fid, aid, "100.00")
    codes = _parallel(8, lambda i: submit(_clone(bob), fid, aid, "withdrawal", "30.00"))
    assert codes == [201] * 3 + [409] * 5
    assert detail(bob, fid, aid)["available_balance"] == "10.00"


def test_concurrent_confirmations_post_once(bank, db):
    alice, bob, _, fid, aid = bank
    rid = submit(bob, fid, aid, "deposit", "50.00").json()["id"]
    codes = _parallel(6, lambda i: _clone(alice).post(R(fid, aid, rid, "banker-confirm")))
    assert codes == [200] * 6
    assert detail(alice, fid, aid)["balance"] == "50.00"
    deposit(bob, alice, fid, aid, "50.00")
    w = submit(bob, fid, aid, "withdrawal", "70.00").json()["id"]
    alice.post(R(fid, aid, w, "banker-confirm"))
    codes = _parallel(6, lambda i: _clone(bob).post(R(fid, aid, w, "depositor-confirm")))
    assert codes == [200] * 6
    assert detail(bob, fid, aid)["balance"] == "30.00"
    assert len(db.scalars(select(BankTransaction)).all()) == 3


def test_concurrent_cancel_and_confirm(bank, db):
    """A cancel racing a banker confirmation: exactly one wins, never both."""
    alice, bob, _, fid, aid = bank
    deposit(bob, alice, fid, aid, "100.00")
    for _ in range(5):
        rid = submit(bob, fid, aid, "withdrawal", "10.00").json()["id"]
        results = {}

        def a():
            results["confirm"] = _clone(alice).post(R(fid, aid, rid, "banker-confirm")).status_code

        def b():
            results["cancel"] = _clone(bob).post(R(fid, aid, rid, "cancel")).status_code

        ts = [threading.Thread(target=a), threading.Thread(target=b)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        assert sorted(results.values()) == [200, 409]
        db.expire_all()
        req = db.get(BankTransactionRequest, __import__("uuid").UUID(rid))
        assert req.status in ("cancelled", "pending_depositor_confirmation")


# ---------------------------------------------------------------- notifications produced by the workflow

def test_workflow_notifications_go_to_the_right_party(bank, db):
    alice, bob, carol, fid, aid = bank
    deposit(bob, alice, fid, aid, "100.00")
    w = submit(bob, fid, aid, "withdrawal", "40.00").json()["id"]
    alice.post(R(fid, aid, w, "banker-confirm"))
    bob.post(R(fid, aid, w, "depositor-confirm"))
    r = submit(bob, fid, aid, "deposit", "1.00").json()["id"]
    alice.post(R(fid, aid, r, "reject"), json={"reason": "金額錯誤"})
    c = submit(bob, fid, aid, "deposit", "2.00").json()["id"]
    bob.post(R(fid, aid, c, "cancel"))

    def events(api):
        return [n["event_type"] for n in reversed(api.get("/api/notifications", params={"limit": 50}).json()["items"])]

    assert events(alice) == [
        "bank.deposit_requested", "bank.withdrawal_requested", "bank.withdrawal_completed",
        "bank.deposit_requested", "bank.deposit_requested", "bank.request_cancelled",
    ]
    assert events(bob) == ["bank.deposit_completed", "bank.withdrawal_delivered", "bank.request_rejected"]
    assert events(carol) == []
    n = bob.get("/api/notifications").json()["items"][0]
    assert n["link"] == f"/families/{fid}/bank/accounts/{aid}?request={r}" and n["resource_type"] == "bank_request"


def test_failed_operation_creates_no_notification(bank, db):
    alice, bob, _, fid, aid = bank
    r = submit(bob, fid, aid, "withdrawal", "1.00")  # balance 0 -> rejected
    assert r.status_code == 409
    assert db.scalars(select(Notification)).all() == []
