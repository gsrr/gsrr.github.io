import threading
from datetime import date

import pytest
from sqlalchemy import update

from app.models import FamilyMember
from tests.conftest import Api, new_key


def B(fid):
    return f"/api/families/{fid}/bank"


def tx(api, fid, aid, type_="deposit", amount="100.00", **kw):
    body = {"type": type_, "amount": amount, "idempotency_key": kw.pop("key", new_key()), **kw}
    return api.post(f"{B(fid)}/accounts/{aid}/transactions", json=body)


@pytest.fixture
def bank_setup(family_pair, api_factory):
    """alice=admin+banker, bob=depositor with an account, carol=plain member."""
    admin, bob, fid = family_pair
    carol = api_factory().register("carol", "Carol")
    carol.join(admin.invite(fid))
    r = admin.post(B(fid), json={"confirm": True})
    assert r.status_code == 201, r.text
    acc = admin.post(f"{B(fid)}/accounts", json={"owner_id": bob.id}).json()
    return admin, bob, carol, fid, acc["id"]


@pytest.fixture
def unbound(bank_setup):
    """v0.6: direct ledger entries are only allowed on unbound accounts (no depositor login).
    The MVP ledger-mechanics tests run on such an account."""
    admin, _, _, fid, _ = bank_setup
    uaid = admin.post(f"{B(fid)}/accounts", json={"depositor_label": "小寶"}).json()["id"]
    return admin, fid, uaid


def fund(depositor, banker, fid, aid, amount="100.00"):
    """Put money on a bound account the v0.6 way: deposit request + banker confirmation."""
    r = depositor.post(f"{B(fid)}/accounts/{aid}/requests", json={"kind": "deposit", "amount": amount, "idempotency_key": new_key()})
    assert r.status_code == 201, r.text
    c = banker.post(f"{B(fid)}/accounts/{aid}/requests/{r.json()['id']}/banker-confirm")
    assert c.status_code == 200 and c.json()["status"] == "completed", c.text
    return c.json()


def test_bank_creation_rules(family_pair):
    admin, member, fid = family_pair
    st = member.get(B(fid)).json()
    assert st == {"bank": None, "can_create": False}
    assert admin.get(B(fid)).json()["can_create"] is True
    assert member.post(B(fid), json={"confirm": True}).status_code == 403
    assert admin.post(B(fid), json={}).status_code == 422  # explicit confirmation required
    r = admin.post(B(fid), json={"confirm": True})
    assert r.status_code == 201 and r.json()["banker"]["id"] == admin.id and r.json()["my_role"] == "banker"
    assert admin.post(B(fid), json={"confirm": True}).status_code == 409


def test_account_creation_and_listing(bank_setup):
    admin, bob, carol, fid, aid = bank_setup
    acc = admin.get(f"{B(fid)}/accounts/{aid}").json()
    assert acc["display_name"] == "Bob" and acc["annual_rate"] == "5" and acc["currency"] == "TWD"
    assert acc["balance"] == "0.00" and acc["can_write"] is True
    r = admin.post(f"{B(fid)}/accounts", json={"depositor_label": "小寶", "annual_rate": "2.5"})
    assert r.status_code == 201 and r.json()["owner"] is None and r.json()["annual_rate"] == "2.5"
    assert admin.post(f"{B(fid)}/accounts", json={}).status_code == 422
    assert admin.post(f"{B(fid)}/accounts", json={"depositor_label": "x", "annual_rate": "101"}).status_code == 422
    assert admin.post(f"{B(fid)}/accounts", json={"depositor_label": "x", "annual_rate": 5}).status_code == 422
    assert admin.post(f"{B(fid)}/accounts", json={"depositor_label": "x", "currency": "USD"}).status_code == 422
    assert admin.post(f"{B(fid)}/accounts", json={"depositor_label": "x", "opening_date": "2999-01-01"}).status_code == 422
    assert len(admin.get(f"{B(fid)}/accounts").json()) == 2
    bank = admin.get(B(fid)).json()["bank"]
    assert bank["account_count"] == 2 and bank["total_balance"] == "0.00"


def test_account_owner_must_be_family_member(bank_setup, api_factory):
    admin, _, _, fid, _ = bank_setup
    eve = api_factory().register("eve")
    r = admin.post(f"{B(fid)}/accounts", json={"owner_id": eve.id})
    assert r.status_code == 422 and r.json()["code"] == "not_family_member"


def test_deposit_withdraw_interest_and_history(unbound, freeze_today):
    admin, fid, aid = unbound
    assert tx(admin, fid, aid, "deposit", "1000.00", memo="壓歲錢").status_code == 201
    assert tx(admin, fid, aid, "withdrawal", "250.50").status_code == 201
    r = tx(admin, fid, aid, "interest", "3.10")
    assert r.status_code == 201 and r.json()["signed_amount"] == "3.10" and r.json()["balance_after"] == "752.60"
    d = admin.get(f"{B(fid)}/accounts/{aid}").json()
    assert d["balance"] == "752.60" and d["cumulative_interest"] == "3.10"
    page = admin.get(f"{B(fid)}/accounts/{aid}/transactions").json()
    assert [t["type"] for t in page["items"]] == ["interest", "withdrawal", "deposit"]
    assert [t["signed_amount"] for t in page["items"]] == ["3.10", "-250.50", "1000.00"]
    assert [t["balance_after"] for t in page["items"]] == ["752.60", "749.50", "1000.00"]
    assert page["items"][2]["memo"] == "壓歲錢" and page["items"][0]["actor"]["display_name"] == "Alice"
    assert d["balance_series"][-1]["balance"] == "752.60"


def test_decimal_accuracy(unbound):
    admin, fid, aid = unbound
    for _ in range(10):
        tx(admin, fid, aid, "deposit", "0.10")
    tx(admin, fid, aid, "deposit", "0.20")
    assert admin.get(f"{B(fid)}/accounts/{aid}").json()["balance"] == "1.20"
    tx(admin, fid, aid, "deposit", "9999999999999999.99")
    assert admin.get(f"{B(fid)}/accounts/{aid}").json()["balance"] == "10000000000000001.19"


@pytest.mark.parametrize("amount", [100, 100.5, "1.234", "-5", "0", "0.00", "abc", "1e3", "", None, "12345678901234567"])
def test_invalid_amounts_rejected(bank_setup, amount):
    admin, _, _, fid, aid = bank_setup
    assert tx(admin, fid, aid, "deposit", amount).status_code == 422


def test_invalid_types_and_dates(bank_setup, freeze_today):
    admin, _, _, fid, aid = bank_setup
    assert tx(admin, fid, aid, "reversal").status_code == 422
    assert tx(admin, fid, aid, "gift").status_code == 422
    assert tx(admin, fid, aid, effective_date="2999-01-01").status_code == 422
    r = tx(admin, fid, aid, effective_date="2000-01-01")
    assert r.status_code == 422 and r.json()["code"] == "before_opening"


def test_overdraft_rejected(unbound):
    admin, fid, aid = unbound
    tx(admin, fid, aid, "deposit", "100.00")
    r = tx(admin, fid, aid, "withdrawal", "100.01")
    assert r.status_code == 409 and r.json()["code"] == "insufficient_balance"
    assert tx(admin, fid, aid, "withdrawal", "100.00").status_code == 201


def test_backdated_overdraft_rejected(family_pair, freeze_today):
    admin, bob, fid = family_pair
    admin.post(B(fid), json={"confirm": True})
    freeze_today(date(2025, 1, 1))  # v0.6: the opening date is the creation day (no manual input)
    aid = admin.post(f"{B(fid)}/accounts", json={"depositor_label": "小寶"}).json()["id"]
    freeze_today(date(2025, 3, 1))
    assert tx(admin, fid, aid, "deposit", "100.00", effective_date="2025-02-01").status_code == 201
    assert tx(admin, fid, aid, "withdrawal", "100.00", effective_date="2025-02-15").status_code == 201
    # a backdated deposit is fine and recomputes running balances
    assert tx(admin, fid, aid, "deposit", "50.00", effective_date="2025-01-15").status_code == 201
    items = admin.get(f"{B(fid)}/accounts/{aid}/transactions").json()["items"]
    assert [(t["effective_date"], t["balance_after"]) for t in items] == [
        ("2025-02-15", "50.00"), ("2025-02-01", "150.00"), ("2025-01-15", "50.00"),
    ]
    # withdrawal of 60 on Jan 20 would make Jan 20 balance -10 even though today's balance is 50
    r = tx(admin, fid, aid, "withdrawal", "60.00", effective_date="2025-01-20")
    assert r.status_code == 409
    # withdrawal of 40 on Jan 20 keeps everything >= 0 ... but leaves 10 at the end
    assert tx(admin, fid, aid, "withdrawal", "40.00", effective_date="2025-01-20").status_code == 201
    # now a later-dated withdrawal of 20 would overdraw today
    assert tx(admin, fid, aid, "withdrawal", "20.00").status_code == 409


def test_idempotent_retry_and_mismatch(unbound):
    admin, fid, aid = unbound
    key = new_key()
    r1 = tx(admin, fid, aid, "deposit", "10.00", key=key)
    r2 = tx(admin, fid, aid, "deposit", "10.00", key=key)
    assert r1.status_code == 201 and r2.status_code == 200 and r1.json()["id"] == r2.json()["id"]
    assert admin.get(f"{B(fid)}/accounts/{aid}").json()["balance"] == "10.00"
    r3 = tx(admin, fid, aid, "deposit", "11.00", key=key)
    assert r3.status_code == 409 and r3.json()["code"] == "idempotency_mismatch"


def test_reversal(unbound):
    admin, fid, aid = unbound
    dep = tx(admin, fid, aid, "deposit", "100.00").json()
    intr = tx(admin, fid, aid, "interest", "5.00").json()
    url = f"{B(fid)}/accounts/{aid}/transactions"
    assert admin.post(f"{url}/{intr['id']}/reverse", json={}).status_code == 422  # reason required
    r = admin.post(f"{url}/{intr['id']}/reverse", json={"reason": "利息算錯"})
    assert r.status_code == 201
    rev = r.json()
    assert rev["type"] == "reversal" and rev["signed_amount"] == "-5.00" and rev["reversal_of"] == intr["id"]
    assert rev["effective_date"] == intr["effective_date"] and rev["memo"] == "利息算錯"
    # retry returns the same reversal; a second distinct reversal is rejected
    assert admin.post(f"{url}/{intr['id']}/reverse", json={"reason": "利息算錯"}).status_code == 200
    r = admin.post(f"{url}/{intr['id']}/reverse", json={"reason": "again", "idempotency_key": new_key()})
    assert r.status_code == 409
    assert admin.post(f"{url}/{rev['id']}/reverse", json={"reason": "x"}).status_code == 422
    d = admin.get(f"{B(fid)}/accounts/{aid}").json()
    assert d["balance"] == "100.00" and d["cumulative_interest"] == "0.00"
    items = admin.get(url).json()["items"]
    assert len(items) == 3  # original and reversal both visible
    assert next(t for t in items if t["id"] == intr["id"])["reversed_by"] == rev["id"]
    # reversing the deposit after spending it would go negative
    tx(admin, fid, aid, "withdrawal", "60.00")
    r = admin.post(f"{url}/{dep['id']}/reverse", json={"reason": "x"})
    assert r.status_code == 409


def test_depositor_read_only(bank_setup):
    admin, bob, _, fid, aid = bank_setup
    t = fund(bob, admin, fid, aid)
    t = {"id": t["ledger_transaction_id"]}
    st = bob.get(B(fid)).json()
    assert st["bank"]["my_role"] == "depositor" and st["bank"]["total_balance"] is None
    assert [a["id"] for a in bob.get(f"{B(fid)}/accounts").json()] == [aid]
    d = bob.get(f"{B(fid)}/accounts/{aid}").json()
    assert d["balance"] == "100.00" and d["can_write"] is False
    assert bob.get(f"{B(fid)}/accounts/{aid}/transactions").status_code == 200
    assert bob.get(f"{B(fid)}/accounts/{aid}/rates").status_code == 200
    # every write is forbidden
    assert tx(bob, fid, aid, "deposit", "1.00").status_code == 403
    assert tx(bob, fid, aid, "withdrawal", "1.00").status_code == 403
    assert bob.post(f"{B(fid)}/accounts/{aid}/rates", json={"annual_rate": "50"}).status_code == 403
    assert bob.post(f"{B(fid)}/accounts/{aid}/bind", json={"user_id": bob.id}).status_code == 403
    assert bob.post(f"{B(fid)}/accounts/{aid}/transactions/{t['id']}/reverse", json={"reason": "x"}).status_code == 403
    assert bob.post(f"{B(fid)}/accounts", json={"depositor_label": "x"}).status_code == 403
    assert admin.get(f"{B(fid)}/accounts/{aid}").json()["balance"] == "100.00"


def test_other_depositors_and_members_see_nothing(bank_setup, db):
    admin, bob, carol, fid, aid = bank_setup
    carol_acc = admin.post(f"{B(fid)}/accounts", json={"owner_id": carol.id}).json()["id"]
    unbound = admin.post(f"{B(fid)}/accounts", json={"depositor_label": "小寶"}).json()["id"]
    tx(admin, fid, carol_acc, "deposit", "999.00")
    # bob cannot see carol's or the unbound account
    assert [a["id"] for a in bob.get(f"{B(fid)}/accounts").json()] == [aid]
    for other in (carol_acc, unbound):
        assert bob.get(f"{B(fid)}/accounts/{other}").status_code == 404
        assert bob.get(f"{B(fid)}/accounts/{other}/transactions").status_code == 404
        assert bob.get(f"{B(fid)}/accounts/{other}/rates").status_code == 404
        assert tx(bob, fid, other).status_code == 404
    mods = {m["key"]: m for m in bob.get(f"/api/families/{fid}/modules").json()}
    assert mods["bank"]["summary"] == {"exists": True, "role": "depositor", "account_count": 1, "total_balance": "0.00"}

    # a member without an account sees no account data
    dave = Api().register("dave")
    dave.join(admin.invite(fid))
    assert dave.get(f"{B(fid)}/accounts").json() == []
    assert dave.get(B(fid)).json()["bank"]["my_role"] == "none"
    mods = {m["key"]: m for m in dave.get(f"/api/families/{fid}/modules").json()}
    assert mods["bank"]["summary"] == {"exists": True, "role": "none"}

    # a second family admin does NOT gain bank access
    db.execute(update(FamilyMember).where(FamilyMember.user_id == dave.id).values(role="admin"))
    db.commit()
    assert dave.get(f"{B(fid)}/accounts").json() == []
    assert dave.get(f"{B(fid)}/accounts/{carol_acc}").status_code == 404
    assert tx(dave, fid, carol_acc).status_code == 404


def test_cross_family_bank_idor(bank_setup, api_factory):
    admin, _, _, fid, aid = bank_setup
    eve = api_factory().register("eve")
    efid = eve.create_family()["id"]
    eve.post(B(efid), json={"confirm": True})
    assert eve.get(f"{B(efid)}/accounts/{aid}").status_code == 404
    assert tx(eve, efid, aid).status_code == 404
    assert eve.get(f"{B(fid)}/accounts/{aid}").status_code == 404
    # banker of family 1 uses own account id under another family where they are banker
    f2 = admin.create_family("第二個家")["id"]
    admin.post(B(f2), json={"confirm": True})
    assert admin.get(f"{B(f2)}/accounts/{aid}").status_code == 404
    assert tx(admin, f2, aid).status_code == 404


def test_bind_unbound_account(bank_setup, api_factory):
    admin, bob, carol, fid, aid = bank_setup
    acc = admin.post(f"{B(fid)}/accounts", json={"depositor_label": "小寶"}).json()
    tx(admin, fid, acc["id"], "deposit", "30.00")
    assert carol.get(f"{B(fid)}/accounts/{acc['id']}").status_code == 404
    r = admin.post(f"{B(fid)}/accounts/{acc['id']}/bind", json={"user_id": carol.id})
    assert r.status_code == 200 and r.json()["owner"]["id"] == carol.id and r.json()["id"] == acc["id"]
    # history preserved and now visible to carol
    assert carol.get(f"{B(fid)}/accounts/{acc['id']}").json()["balance"] == "30.00"
    assert admin.post(f"{B(fid)}/accounts/{acc['id']}/bind", json={"user_id": bob.id}).status_code == 409
    assert admin.post(f"{B(fid)}/accounts/{aid}/bind", json={"user_id": carol.id}).status_code == 409
    eve = api_factory().register("eve")
    acc2 = admin.post(f"{B(fid)}/accounts", json={"depositor_label": "x"}).json()["id"]
    assert admin.post(f"{B(fid)}/accounts/{acc2}/bind", json={"user_id": eve.id}).status_code == 422


def test_rate_history(bank_setup, freeze_today):
    admin, bob, _, fid, _ = bank_setup
    freeze_today(date(2025, 1, 1))
    aid = admin.post(f"{B(fid)}/accounts", json={"owner_id": bob.id, "annual_rate": "1"}).json()["id"]
    url = f"{B(fid)}/accounts/{aid}/rates"
    freeze_today(date(2025, 3, 1))
    assert admin.post(url, json={"annual_rate": "2.25"}).status_code == 201  # effective today
    assert admin.post(url, json={"annual_rate": "3", "effective_date": "2025-06-01"}).status_code == 422
    # v0.6 (approved): not retroactive
    r = admin.post(url, json={"annual_rate": "3", "effective_date": "2025-02-01"})
    assert r.status_code == 422 and r.json()["code"] == "retroactive_rate"
    assert admin.post(url, json={"annual_rate": "-1"}).status_code == 422
    assert admin.post(url, json={"annual_rate": "1.23456"}).status_code == 422
    rates = admin.get(url).json()
    assert [(r["annual_rate"], r["effective_date"]) for r in rates] == [("2.25", "2025-03-01"), ("1", "2025-01-01")]
    assert admin.get(f"{B(fid)}/accounts/{aid}").json()["annual_rate"] == "2.25"


def test_pagination_keeps_running_balances(unbound):
    admin, fid, aid = unbound
    for _ in range(5):
        tx(admin, fid, aid, "deposit", "10.00")
    p = admin.get(f"{B(fid)}/accounts/{aid}/transactions", params={"limit": 2, "offset": 2}).json()
    assert p["total"] == 5 and [t["balance_after"] for t in p["items"]] == ["30.00", "20.00"]


def test_bank_module_disabled(bank_setup):
    admin, bob, _, fid, aid = bank_setup
    fund(bob, admin, fid, aid, "10.00")
    admin.patch(f"/api/families/{fid}/modules", json={"key": "bank", "enabled": False})
    for who in (admin, bob):
        assert who.get(B(fid)).status_code == 403
        assert who.get(f"{B(fid)}/accounts/{aid}").status_code == 403
    assert tx(admin, fid, aid).status_code == 403
    admin.patch(f"/api/families/{fid}/modules", json={"key": "bank", "enabled": True})
    assert admin.get(f"{B(fid)}/accounts/{aid}").json()["balance"] == "10.00"


def test_concurrent_withdrawals_never_overdraw(unbound):
    admin, fid, aid = unbound
    tx(admin, fid, aid, "deposit", "100.00")
    results: list[int] = []
    lock = threading.Lock()

    def worker():
        c = Api.__new__(Api)
        from fastapi.testclient import TestClient
        from app.main import app

        c.c = TestClient(app)
        c.c.cookies.update(admin.c.cookies)
        c.csrf = admin.csrf
        r = tx(c, fid, aid, "withdrawal", "30.00")
        with lock:
            results.append(r.status_code)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results) == [201, 201, 201, 409, 409, 409, 409, 409]
    assert admin.get(f"{B(fid)}/accounts/{aid}").json()["balance"] == "10.00"


def test_concurrent_duplicate_submissions(unbound):
    admin, fid, aid = unbound
    key = new_key()
    codes: list[int] = []

    def worker():
        from fastapi.testclient import TestClient
        from app.main import app

        c = Api.__new__(Api)
        c.c = TestClient(app)
        c.c.cookies.update(admin.c.cookies)
        c.csrf = admin.csrf
        codes.append(tx(c, fid, aid, "deposit", "5.00", key=key).status_code)

    threads = [threading.Thread(target=worker) for _ in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(codes) == [200] * 5 + [201]
    assert admin.get(f"{B(fid)}/accounts/{aid}").json()["balance"] == "5.00"
