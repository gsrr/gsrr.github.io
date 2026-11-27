"""v0.6 BANK-02/03: daily-balance interest and automatic monthly settlement (approved rules).
Time is controlled (frozen business dates / explicit `now`); the server clock is never changed."""

import threading
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.models import BankInterestSettlement, BankTransaction, Notification
from app.services import bank_interest as bi
from app.services.bank_interest import monthly_interest
from tests.conftest import new_key

TPE = ZoneInfo("Asia/Taipei")
D = Decimal


def B(fid):
    return f"/api/families/{fid}/bank"


def at(y, m, d, hh=0, mm=10):
    return datetime(y, m, d, hh, mm, tzinfo=TPE)


# ---------------------------------------------------------------- pure calculation

def test_spec_example_november():
    entries = [(date(2025, 11, 1), D("10000")), (date(2025, 11, 11), D("5000")), (date(2025, 11, 21), D("-3000"))]
    rates = [(date(2025, 11, 1), 1, D("5"))]
    assert monthly_interest(entries, rates, date(2025, 11, 1), date(2025, 11, 30)) == D("50.68")


def test_constant_balance_and_day_count():
    e = [(date(2025, 1, 1), D("10000"))]
    r = [(date(2025, 1, 1), 1, D("5"))]
    assert monthly_interest(e, r, date(2025, 1, 1), date(2025, 1, 31)) == D("42.47")  # 10000*.05*31/365 = 42.4657


def test_leap_year_uses_366():
    e = [(date(2024, 1, 1), D("10000"))]
    r = [(date(2024, 1, 1), 1, D("5"))]
    assert monthly_interest(e, r, date(2024, 2, 1), date(2024, 2, 29)) == D("39.62")  # 29/366
    e = [(date(2025, 1, 1), D("10000"))]
    assert monthly_interest(e, [(date(2025, 1, 1), 1, D("5"))], date(2025, 2, 1), date(2025, 2, 28)) == D("38.36")


def test_year_boundary_denominators():
    e = [(date(2024, 12, 1), D("36600"))]
    r = [(date(2024, 12, 1), 1, D("10"))]
    assert monthly_interest(e, r, date(2024, 12, 1), date(2024, 12, 31)) == D("310.00")  # 36600*.1*31/366
    e = [(date(2025, 1, 1), D("36500"))]
    assert monthly_interest(e, [(date(2025, 1, 1), 1, D("10"))], date(2025, 1, 1), date(2025, 1, 31)) == D("310.00")


def test_rate_change_applies_from_its_effective_day():
    e = [(date(2025, 4, 1), D("36500"))]
    r = [(date(2025, 4, 1), 1, D("1")), (date(2025, 4, 11), 2, D("3")), (date(2025, 4, 11), 3, D("2"))]  # newest wins
    # 10 days at 1 % + 20 days at 2 %: 36500*(0.01*10 + 0.02*20)/365 = 50.00
    assert monthly_interest(e, r, date(2025, 4, 1), date(2025, 4, 30)) == D("50.00")


def test_mid_month_opening_zero_and_rounding():
    e = [(date(2025, 6, 16), D("36500"))]
    r = [(date(2025, 6, 16), 1, D("1"))]
    assert monthly_interest(e, r, date(2025, 6, 16), date(2025, 6, 30)) == D("15.00")  # 15 days
    assert monthly_interest([], r, date(2025, 6, 1), date(2025, 6, 30)) == D("0.00")
    # rounded once at the end, half up: 0.005 -> 0.01
    e = [(date(2025, 1, 1), D("1.825"))]
    assert monthly_interest(e, [(date(2025, 1, 1), 1, D("100"))], date(2025, 1, 1), date(2025, 1, 1)) == D("0.01")
    # summing unrounded daily values (31 × 0.004 = 0.124 -> 0.12, not 31 × 0.00 = 0)
    e = [(date(2025, 1, 1), D("1.46"))]
    assert monthly_interest(e, [(date(2025, 1, 1), 1, D("100"))], date(2025, 1, 1), date(2025, 1, 31)) == D("0.12")


def test_withdrawal_and_backdated_entries_use_end_of_day_balance():
    # deposit and full withdrawal on the same day: end-of-day balance 0 -> no interest that day
    e = [(date(2025, 3, 1), D("36500")), (date(2025, 3, 1), D("-36500"))]
    assert monthly_interest(e, [(date(2025, 3, 1), 1, D("10"))], date(2025, 3, 1), date(2025, 3, 31)) == D("0.00")


# ---------------------------------------------------------------- settlement engine

@pytest.fixture
def auto(monkeypatch):
    def enable(first="2025-11", run_after="00:05"):
        s = get_settings()
        monkeypatch.setattr(s, "bank_interest_auto_enabled", True)
        monkeypatch.setattr(s, "bank_interest_first_month", first)
        monkeypatch.setattr(s, "bank_interest_run_after", run_after)

    return enable


@pytest.fixture
def acct(family_pair, freeze_today):
    """Unbound account opened 2025-11-01 at 5 %, with the spec example's November entries."""
    alice, bob, fid = family_pair
    alice.post(B(fid), json={"confirm": True})
    freeze_today(date(2025, 11, 1))
    aid = alice.post(f"{B(fid)}/accounts", json={"depositor_label": "小寶", "annual_rate": "5"}).json()["id"]
    freeze_today(date(2025, 11, 30))
    for d, typ, amt in (("2025-11-01", "deposit", "10000"), ("2025-11-11", "deposit", "5000"), ("2025-11-21", "withdrawal", "3000")):
        r = alice.post(f"{B(fid)}/accounts/{aid}/transactions",
                       json={"type": typ, "amount": amt, "effective_date": d, "idempotency_key": new_key()})
        assert r.status_code == 201, r.text
    return alice, bob, fid, aid


def run(now):
    return bi.settle_due(get_sessionmaker(), now=now)


def interest_rows(db, aid=None):
    db.expire_all()
    q = select(BankTransaction).where(BankTransaction.type == "interest")
    return [(t.effective_date, t.signed_amount) for t in db.scalars(q.order_by(BankTransaction.effective_date))]


def test_disabled_by_default_and_activation_config(acct, monkeypatch):
    assert get_settings().bank_interest_auto_enabled is False
    assert run(at(2025, 12, 1)) == 0
    s = get_settings()
    monkeypatch.setattr(s, "bank_interest_auto_enabled", True)
    monkeypatch.setattr(s, "bank_interest_first_month", "")
    with pytest.raises(bi.InterestConfigError):
        bi.validate_config()
    monkeypatch.setattr(s, "bank_interest_first_month", "2025/11")
    with pytest.raises(bi.InterestConfigError):
        bi.validate_config()


def test_spec_example_posted_on_december_first(acct, auto, db, freeze_today):
    alice, _, fid, aid = acct
    auto()
    assert run(at(2025, 12, 1, 0, 1)) == 0  # before 00:05
    assert run(at(2025, 12, 1, 0, 6)) == 1
    assert interest_rows(db) == [(date(2025, 12, 1), D("50.68"))]
    freeze_today(date(2025, 12, 1))
    d = alice.get(f"{B(fid)}/accounts/{aid}").json()
    assert d["balance"] == "12050.68" and d["settled_through"] == "2025-11-30" and d["auto_interest"] is True
    tx = alice.get(f"{B(fid)}/accounts/{aid}/transactions").json()["items"][0]
    assert tx["type"] == "interest" and tx["memo"] == "2025 年 11 月利息（自動結算）"
    # repeated runs (and restarts) settle nothing twice
    assert run(at(2025, 12, 1, 9)) == 0 and run(at(2025, 12, 20)) == 0
    assert len(interest_rows(db)) == 1


def test_concurrent_runs_settle_once(acct, auto, db):
    auto()
    results = []
    ts = [threading.Thread(target=lambda: results.append(run(at(2025, 12, 2)))) for _ in range(5)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sum(results) == 1 and len(interest_rows(db)) == 1
    assert len(db.scalars(select(BankInterestSettlement)).all()) == 1


def test_downtime_recovery_settles_missed_months_in_order_with_compounding(acct, auto, db):
    auto()
    assert run(at(2026, 3, 5)) == 4  # Nov, Dec, Jan, Feb
    rows = interest_rows(db)
    assert [r[0] for r in rows] == [date(2025, 12, 1), date(2026, 1, 1), date(2026, 2, 1), date(2026, 3, 1)]
    # each month uses the balance including the previous month's interest (dated the 1st)
    bal = D("12000")
    expected = []
    for start, end, posted in (
        (date(2025, 11, 1), date(2025, 11, 30), None),
        (date(2025, 12, 1), date(2025, 12, 31), None),
        (date(2026, 1, 1), date(2026, 1, 31), None),
        (date(2026, 2, 1), date(2026, 2, 28), None),
    ):
        if start.month == 11:
            amt = D("50.68")
        else:
            amt = monthly_interest([(start, bal)], [(start, 1, D("5"))], start, end)
        expected.append(amt)
        bal += amt
    assert [r[1] for r in rows] == expected


def test_first_month_and_no_historical_recalculation(family_pair, auto, db, freeze_today):
    alice, _, fid = family_pair
    alice.post(B(fid), json={"confirm": True})
    freeze_today(date(2025, 9, 1))
    aid = alice.post(f"{B(fid)}/accounts", json={"depositor_label": "老帳戶"}).json()["id"]
    alice.post(f"{B(fid)}/accounts/{aid}/transactions", json={"type": "deposit", "amount": "1000", "idempotency_key": new_key()})
    # a manual interest entry from before activation stays untouched
    freeze_today(date(2025, 10, 1))
    alice.post(f"{B(fid)}/accounts/{aid}/transactions", json={"type": "interest", "amount": "4.11", "idempotency_key": new_key()})
    auto(first="2025-12")
    assert run(at(2026, 1, 1)) == 1  # only December; Sep-Nov are not recalculated
    db.expire_all()
    assert [s.period_month for s in db.scalars(select(BankInterestSettlement))] == [date(2025, 12, 1)]
    assert interest_rows(db)[0] == (date(2025, 10, 1), D("4.11"))


def test_zero_interest_is_recorded_without_a_transaction(family_pair, auto, db, freeze_today):
    alice, _, fid = family_pair
    alice.post(B(fid), json={"confirm": True})
    freeze_today(date(2025, 11, 1))
    alice.post(f"{B(fid)}/accounts", json={"depositor_label": "空帳戶"})
    auto()
    assert run(at(2025, 12, 1)) == 1
    db.expire_all()
    (s,) = db.scalars(select(BankInterestSettlement)).all()
    assert s.amount == D("0.00") and s.transaction_id is None and interest_rows(db) == []


def test_closed_period_rules_after_settlement(acct, auto, freeze_today):
    alice, _, fid, aid = acct
    auto()
    run(at(2025, 12, 1))
    freeze_today(date(2025, 12, 10))
    url = f"{B(fid)}/accounts/{aid}/transactions"
    r = alice.post(url, json={"type": "deposit", "amount": "1", "effective_date": "2025-11-30", "idempotency_key": new_key()})
    assert r.status_code == 409 and r.json()["code"] == "period_closed"
    assert alice.post(url, json={"type": "deposit", "amount": "1", "effective_date": "2025-12-01", "idempotency_key": new_key()}).status_code == 201
    # manual interest is no longer available while automatic settlement is on
    r = alice.post(url, json={"type": "interest", "amount": "1", "idempotency_key": new_key()})
    assert r.status_code == 409 and r.json()["code"] == "manual_interest_disabled"
    # reversing a November entry is booked today, not inside the closed month
    nov = next(t for t in alice.get(url, params={"limit": 50}).json()["items"] if t["effective_date"] == "2025-11-11")
    rev = alice.post(f"{url}/{nov['id']}/reverse", json={"reason": "更正"})
    assert rev.status_code == 201 and rev.json()["effective_date"] == "2025-12-10"


def test_pending_requests_do_not_earn_interest(family_pair, auto, db, freeze_today):
    alice, bob, fid = family_pair
    alice.post(B(fid), json={"confirm": True})
    freeze_today(date(2025, 11, 1))
    aid = alice.post(f"{B(fid)}/accounts", json={"owner_id": bob.id}).json()["id"]
    # a deposit request that is never confirmed in November
    bob.post(f"{B(fid)}/accounts/{aid}/requests", json={"kind": "deposit", "amount": "10000", "idempotency_key": new_key()})
    auto()
    run(at(2025, 12, 1))
    assert interest_rows(db) == []


def test_pending_withdrawal_reservation_does_not_reduce_interest(family_pair, auto, db, freeze_today):
    alice, bob, fid = family_pair
    alice.post(B(fid), json={"confirm": True})
    freeze_today(date(2025, 11, 1))
    aid = alice.post(f"{B(fid)}/accounts", json={"owner_id": bob.id, "annual_rate": "5"}).json()["id"]
    rid = bob.post(f"{B(fid)}/accounts/{aid}/requests", json={"kind": "deposit", "amount": "10000", "idempotency_key": new_key()}).json()["id"]
    alice.post(f"{B(fid)}/accounts/{aid}/requests/{rid}/banker-confirm")
    bob.post(f"{B(fid)}/accounts/{aid}/requests", json={"kind": "withdrawal", "amount": "9000", "idempotency_key": new_key()})
    auto()
    run(at(2025, 12, 1))
    assert interest_rows(db) == [(date(2025, 12, 1), monthly_interest([(date(2025, 11, 1), D("10000"))], [(date(2025, 11, 1), 1, D("5"))], date(2025, 11, 1), date(2025, 11, 30)))]
    # the depositor is notified
    db.expire_all()
    assert [n.event_type for n in db.scalars(select(Notification).where(Notification.recipient_id == __import__("uuid").UUID(bob.id)))][-1] == "bank.interest_posted"


def test_partial_failure_is_retried_and_months_stay_in_order(acct, auto, db, monkeypatch):
    auto()
    real = bi.settle_account_month
    calls = {"n": 0}

    def flaky(db_, account_id, period, **kw):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("simulated crash")
        return real(db_, account_id, period, **kw)

    monkeypatch.setattr(bi, "settle_account_month", flaky)
    assert run(at(2026, 1, 2)) == 0  # Nov failed -> December is NOT settled before it
    assert interest_rows(db) == []
    assert run(at(2026, 1, 2)) == 2  # next run recovers both, oldest first
    assert [r[0] for r in interest_rows(db)] == [date(2025, 12, 1), date(2026, 1, 1)]


def test_rate_change_notifies_depositor_and_is_not_retroactive(family_pair, freeze_today, db):
    alice, bob, fid = family_pair
    alice.post(B(fid), json={"confirm": True})
    freeze_today(date(2025, 11, 1))
    aid = alice.post(f"{B(fid)}/accounts", json={"owner_id": bob.id}).json()["id"]
    freeze_today(date(2025, 11, 15))
    url = f"{B(fid)}/accounts/{aid}/rates"
    assert alice.post(url, json={"annual_rate": "3", "effective_date": "2025-11-01"}).json()["code"] == "retroactive_rate"
    assert alice.post(url, json={"annual_rate": "3"}).status_code == 201
    rates = alice.get(url).json()
    assert [(r["annual_rate"], r["effective_date"]) for r in rates] == [("3", "2025-11-15"), ("5", "2025-11-01")]
    n = bob.get("/api/notifications").json()["items"][0]
    assert n["event_type"] == "bank.rate_changed" and "3%" in n["message"]
