"""Backward compatibility: data written by the MVP schema (revision 0001) survives the enhancement
migrations unchanged, and old accounts and oversized notes keep working.

Runs only against the separate test database (conftest refuses anything else)."""

import os
import uuid

from alembic import command
from alembic.config import Config
from sqlalchemy import text

from app.core.db import get_engine
from app.core.security import hash_password


def _cfg() -> Config:
    here = os.path.dirname(__file__)
    cfg = Config(os.path.join(here, "..", "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(here, "..", "alembic"))
    return cfg


def test_mvp_data_survives_upgrade(api_factory):
    cfg = _cfg()
    command.downgrade(cfg, "0001")  # MVP schema (the enhancement tables do not exist)
    uid, fid, nid = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    long_title, long_content = "舊標題" * 30, "很長的內容" * 500  # 180 / 5000 units: legal in the MVP
    try:
        with get_engine().begin() as c:
            assert c.execute(text("SELECT to_regclass('registration_flows')")).scalar() is None
            c.execute(text("INSERT INTO users (id, username, password_hash, display_name) VALUES (:i, 'mvp_user', :h, 'MVP 使用者')"),
                      {"i": uid, "h": hash_password("old-password-1")})
            c.execute(text("INSERT INTO families (id, name, created_by) VALUES (:f, 'MVP 家', :u)"), {"f": fid, "u": uid})
            c.execute(text("INSERT INTO family_members (family_id, user_id, role) VALUES (:f, :u, 'admin')"), {"f": fid, "u": uid})
            c.execute(
                text("INSERT INTO notes (id, family_id, owner_id, title, content, category, shared, period_enabled) "
                     "VALUES (:n, :f, :u, :t, :c, 'general', false, false)"),
                {"n": nid, "f": fid, "u": uid, "t": long_title, "c": long_content},
            )
    finally:
        command.upgrade(cfg, "head")

    with get_engine().connect() as c:
        row = c.execute(text("SELECT username, email, email_verified_at FROM users WHERE id = :i"), {"i": uid}).one()
        assert row == ("mvp_user", None, None)
        assert c.execute(text("SELECT title, content FROM notes WHERE id = :n"), {"n": nid}).one() == (long_title, long_content)

    # the old account logs in, sees its family (with the new location module) and its untruncated note
    a = api_factory()
    assert a.post("/api/auth/login", json={"username": "mvp_user", "password": "old-password-1"}).status_code == 200
    mods = {m["key"]: m["enabled"] for m in a.get(f"/api/families/{fid}/modules").json()}
    assert mods == {"notes": True, "bank": True, "location": True}
    note = a.get(f"/api/families/{fid}/notes/{nid}").json()
    assert (note["title"], note["content"]) == (long_title, long_content)
    # metadata edits work; editing the oversized text requires shortening it
    assert a.patch(f"/api/families/{fid}/notes/{nid}", json={"category": "family"}).status_code == 200
    assert a.patch(f"/api/families/{fid}/notes/{nid}", json={"title": long_title}).status_code == 422
    # location sharing is off for existing members
    assert a.get(f"/api/families/{fid}/locations").json()["my_sharing"] is False


def test_existing_bank_data_survives_v06_upgrade(api_factory):
    """Like the running deployment: a bound account with a deposit booked directly under the MVP rules."""
    cfg = _cfg()
    command.downgrade(cfg, "0004")  # v0.5 schema: no request/settlement/notification tables
    uid, fid, bid, aid, tid = (uuid.uuid4() for _ in range(5))
    try:
        with get_engine().begin() as c:
            assert c.execute(text("SELECT to_regclass('bank_transaction_requests')")).scalar() is None
            c.execute(text("INSERT INTO users (id, username, password_hash, display_name) VALUES (:i, 'banker05', :h, '舊行員')"),
                      {"i": uid, "h": hash_password("old-password-1")})
            c.execute(text("INSERT INTO families (id, name, created_by) VALUES (:f, '舊家', :u)"), {"f": fid, "u": uid})
            c.execute(text("INSERT INTO family_members (family_id, user_id, role) VALUES (:f, :u, 'admin')"), {"f": fid, "u": uid})
            c.execute(text("INSERT INTO banks (id, family_id, banker_id, name) VALUES (:b, :f, :u, '家庭銀行')"), {"b": bid, "f": fid, "u": uid})
            c.execute(text("INSERT INTO bank_accounts (id, bank_id, owner_id, currency, opening_date, created_by) "
                           "VALUES (:a, :b, :u, 'TWD', '2026-11-20', :u)"), {"a": aid, "b": bid, "u": uid})
            c.execute(text("INSERT INTO bank_interest_rates (id, account_id, annual_rate, effective_date, created_by) "
                           "VALUES (:r, :a, 5, '2026-11-20', :u)"), {"r": uuid.uuid4(), "a": aid, "u": uid})
            c.execute(text("INSERT INTO bank_transactions (id, account_id, type, signed_amount, effective_date, actor_id, idempotency_key) "
                           "VALUES (:t, :a, 'deposit', 1234.56, '2026-11-21', :u, 'mvp-direct-1')"), {"t": tid, "a": aid, "u": uid})
    finally:
        command.upgrade(cfg, "head")

    a = api_factory()
    assert a.post("/api/auth/login", json={"username": "banker05", "password": "old-password-1"}).status_code == 200
    d = a.get(f"/api/families/{fid}/bank/accounts/{aid}").json()
    assert (d["opening_date"], d["balance"], d["reserved_amount"], d["available_balance"]) == ("2026-11-20", "1234.56", "0.00", "1234.56")
    assert d["settled_through"] is None and d["auto_interest"] is False
    items = a.get(f"/api/families/{fid}/bank/accounts/{aid}/transactions").json()["items"]
    assert [(t["id"], t["signed_amount"]) for t in items] == [(str(tid), "1234.56")]  # history untouched
    assert a.get(f"/api/families/{fid}/bank/requests").json() == []
    assert a.get("/api/notifications").json()["items"] == []
