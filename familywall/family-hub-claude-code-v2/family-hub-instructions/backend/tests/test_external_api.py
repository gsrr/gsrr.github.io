"""v0.7 PoC: External RESTful API under /api/v1 (fixed test identity, existing service-layer rules)."""

import threading
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.config import get_settings
from app.external.context import ExternalConfigError, validate_external_config
from app.main import app
from app.models import BankTransaction

V1 = "/api/v1"


@pytest.fixture
def world(api_factory):
    """alice = admin + banker, bob = member + depositor (account), carol = member without account.
    A second family (eve) exists for isolation checks."""
    alice = api_factory().register("alice", "Alice")
    bob = api_factory().register("bob", "Bob")
    carol = api_factory().register("carol", "Carol")
    fid = alice.create_family("陳家")["id"]
    bob.join(alice.invite(fid))
    carol.join(alice.invite(fid))
    assert alice.post(f"/api/families/{fid}/bank", json={"confirm": True}).status_code == 201
    aid = alice.post(f"/api/families/{fid}/bank/accounts", json={"owner_id": bob.id}).json()["id"]
    eve = api_factory().register("eve", "Eve")
    efid = eve.create_family("別家")["id"]
    eve.post(f"/api/families/{efid}/bank", json={"confirm": True})
    eaid = eve.post(f"/api/families/{efid}/bank/accounts", json={"owner_id": eve.id}).json()["id"]
    return {"alice": alice, "bob": bob, "carol": carol, "eve": eve, "fid": fid, "aid": aid, "efid": efid, "eaid": eaid}


@pytest.fixture
def ext(monkeypatch):
    """Enable the external API in test mode; `ext.as_(user_api, family_id)` switches the identity.
    The client has NO cookies: website sessions are never used by /api/v1."""
    s = get_settings()
    monkeypatch.setattr(s, "external_api_enabled", True)
    monkeypatch.setattr(s, "external_api_test_mode", True)
    monkeypatch.setattr(s, "external_api_test_user_id", "")
    monkeypatch.setattr(s, "external_api_test_family_id", "")
    client = TestClient(app, headers={"Content-Type": "application/json"})  # POSTs must be JSON

    def as_(who, family_id):
        monkeypatch.setattr(s, "external_api_test_user_id", who.id if hasattr(who, "id") else str(who))
        monkeypatch.setattr(s, "external_api_test_family_id", str(family_id))
        return client

    client.as_ = as_  # type: ignore[attr-defined]
    return client


def key() -> str:
    return uuid.uuid4().hex


# ---------------------------------------------------------------- enablement, configuration, identity

def test_disabled_by_default_everything_503(world):
    c = TestClient(app)
    assert get_settings().external_api_enabled is False
    for path in ("/me", "/notes", "/openapi.json", "/docs", "/ai-instructions.md", "/bank/accounts"):
        r = c.get(V1 + path)
        assert r.status_code == 503 and r.json()["code"] == "external_api_disabled", path
    assert c.post(V1 + "/notes", json={"title": "x"}).status_code == 503


def test_fail_closed_on_missing_or_invalid_test_identity(world, ext, monkeypatch):
    s = get_settings()
    assert ext.get(V1 + "/me").json()["code"] == "external_api_not_configured"  # ids empty
    monkeypatch.setattr(s, "external_api_test_user_id", "not-a-uuid")
    monkeypatch.setattr(s, "external_api_test_family_id", world["fid"])
    assert ext.get(V1 + "/me").status_code == 503
    ext.as_(world["eve"], world["fid"])  # eve is not a member of this family
    assert ext.get(V1 + "/me").json()["code"] == "external_api_not_configured"
    ext.as_(uuid.uuid4(), world["fid"])  # unknown user
    assert ext.get(V1 + "/notes").status_code == 503
    # enabled but test mode off -> no authentication available -> refused
    ext.as_(world["alice"], world["fid"])
    monkeypatch.setattr(s, "external_api_test_mode", False)
    assert ext.get(V1 + "/me").json()["code"] == "external_api_not_configured"


def test_identity_cannot_be_chosen_by_the_request(world, ext):
    ext.as_(world["carol"], world["fid"])
    r = ext.get(V1 + "/me", params={"user_id": world["alice"].id}, headers={"X-User-Id": world["alice"].id})
    assert r.json()["user"]["username"] == "carol"
    # website session cookies are ignored as well
    ext.cookies.update(world["alice"].c.cookies)
    assert ext.get(V1 + "/me").json()["user"]["username"] == "carol"


def test_member_removed_from_family_is_refused_immediately(world, ext):
    ext.as_(world["carol"], world["fid"])
    assert ext.get(V1 + "/me").status_code == 200
    assert world["carol"].post(f"/api/families/{world['fid']}/leave").status_code == 204
    assert ext.get(V1 + "/me").status_code == 503


def test_startup_guard_rejects_test_mode_on_https_or_production(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "external_api_test_mode", True)
    monkeypatch.setattr(s, "public_base_url", "https://kyotozuiryu.com")
    with pytest.raises(ExternalConfigError):
        validate_external_config(s)
    monkeypatch.setattr(s, "public_base_url", "http://localhost:8081")
    monkeypatch.setattr(s, "app_origin", "https://family.example.com")
    with pytest.raises(ExternalConfigError):
        validate_external_config(s)
    monkeypatch.setattr(s, "app_origin", "http://testserver")
    validate_external_config(s)  # plain-HTTP test environment is fine
    monkeypatch.setattr(s, "cookie_secure", True)  # HTTPS cookies = a real deployment
    with pytest.raises(ExternalConfigError):
        validate_external_config(s)


def test_api_base_url_is_never_duplicated():
    from app.external.app import api_base_url

    assert api_base_url("https://kyotozuiryu.com") == "https://kyotozuiryu.com/api/v1"
    assert api_base_url("https://kyotozuiryu.com/") == "https://kyotozuiryu.com/api/v1"
    assert api_base_url("http://localhost:8082/api/v1/") == "http://localhost:8082/api/v1"


def test_post_requires_json_and_host_must_be_known(world, ext):
    ext.as_(world["alice"], world["fid"])
    raw = TestClient(app)
    r = raw.post(V1 + "/notes", data={"title": "x"})  # form post, as a foreign web page could send
    assert r.status_code == 415 and r.json()["code"] == "unsupported_media_type"
    r = raw.post(f"{V1}/bank/requests/{uuid.uuid4()}/confirm")  # no body, no content type
    assert r.status_code == 415
    r = raw.get(V1 + "/me", headers={"Host": "attacker.example"})  # DNS rebinding
    assert r.status_code == 400 and r.json()["code"] == "invalid_host"
    assert raw.get(V1 + "/me").status_code == 200  # the configured host works


# ---------------------------------------------------------------- me / family

def test_me_family_members(world, ext):
    ext.as_(world["alice"], world["fid"])
    me = ext.get(V1 + "/me").json()
    assert me["user"]["username"] == "alice" and me["family_role"] == "admin" and me["bank_role"] == "banker"
    assert me["family"]["name"] == "陳家" and me["auth_mode"] == "test"
    ext.as_(world["bob"], world["fid"])
    assert ext.get(V1 + "/me").json()["bank_role"] == "depositor"
    ext.as_(world["carol"], world["fid"])
    assert ext.get(V1 + "/me").json()["bank_role"] == "none"
    names = [m["display_name"] for m in ext.get(V1 + "/family/members").json()]
    assert names == ["Alice", "Bob", "Carol"]
    assert ext.get(V1 + "/family").json()["member_count"] == 3


# ---------------------------------------------------------------- notes

def test_create_note_private_by_default_and_shared_on_request(world, ext):
    ext.as_(world["alice"], world["fid"])
    r = ext.post(V1 + "/notes", json={"title": "買牛奶", "content": "兩瓶"})
    assert r.status_code == 201
    n = r.json()
    assert (n["shared"], n["category"], n["event_date"], n["period_enabled"]) == (False, "general", None, False)
    s = ext.post(V1 + "/notes", json={"title": "倒垃圾", "shared": True, "category": "family",
                                       "event_date": "2030-01-06", "recurrence": "weekly"}).json()
    assert (s["shared"], s["category"], s["event_date"], s["period_type"]) == (True, "family", "2030-01-06", "weekly")
    # Bob sees only the shared one; the private note is invisible to him
    ext.as_(world["bob"], world["fid"])
    titles = [x["title"] for x in ext.get(V1 + "/notes").json()["items"]]
    assert titles == ["倒垃圾"]
    assert ext.get(f"{V1}/notes/{n['id']}").status_code == 404
    assert ext.get(f"{V1}/notes/{s['id']}").json()["permissions"]["can_edit"] is False
    # the website shows the same data (shared service layer)
    assert [x["title"] for x in world["bob"].get(f"/api/families/{world['fid']}/notes").json()] == ["倒垃圾"]


def test_note_rules_are_the_existing_ones(world, ext):
    ext.as_(world["alice"], world["fid"])
    assert ext.post(V1 + "/notes", json={"title": "中" * 21}).status_code == 422  # 42 units > 40
    assert ext.post(V1 + "/notes", json={"title": "x", "content": "y" * 201}).status_code == 422
    assert ext.post(V1 + "/notes", json={"title": ""}).status_code == 422
    assert ext.post(V1 + "/notes", json={"title": "x", "category": "nope"}).status_code == 422
    assert ext.post(V1 + "/notes", json={"title": "x", "owner_id": world["bob"].id}).status_code == 422  # extra field
    r = ext.post(V1 + "/notes", json={"title": "每月繳費", "recurrence": "monthly"})  # no date -> today
    assert r.status_code == 201 and r.json()["event_date"] is not None


def test_notes_list_filters_and_pagination(world, ext):
    ext.as_(world["alice"], world["fid"])
    for i in range(5):
        ext.post(V1 + "/notes", json={"title": f"n{i}", "category": "work" if i % 2 else "general"})
    page = ext.get(V1 + "/notes", params={"limit": 2, "offset": 2}).json()
    assert page["total"] == 5 and len(page["items"]) == 2 and page["offset"] == 2
    assert ext.get(V1 + "/notes", params={"category": "work"}).json()["total"] == 2
    assert ext.get(V1 + "/notes", params={"q": "n3"}).json()["items"][0]["title"] == "n3"
    assert ext.get(V1 + "/notes", params={"limit": 101}).status_code == 422
    cats = ext.get(V1 + "/categories").json()
    assert len(cats) == 16 and cats[0] == {"key": "general", "label": "一般"}


def test_no_update_or_delete_operations(world, ext):
    ext.as_(world["alice"], world["fid"])
    nid = ext.post(V1 + "/notes", json={"title": "x"}).json()["id"]
    assert ext.patch(f"{V1}/notes/{nid}", json={"title": "y"}).status_code == 405
    assert ext.put(f"{V1}/notes/{nid}", json={"title": "y"}).status_code == 405
    assert ext.delete(f"{V1}/notes/{nid}").status_code == 405
    assert ext.delete(f"{V1}/bank/accounts/{world['aid']}").status_code == 405
    schema = ext.get(V1 + "/openapi.json").json()
    methods = {m for ops in schema["paths"].values() for m in ops}
    assert methods <= {"get", "post"}


# ---------------------------------------------------------------- bank

def deposit(ext, who, fid, amount="100.00", account_id=None, k=None):
    ext.as_(who, fid)
    body = {"amount": amount} | ({"account_id": account_id} if account_id else {})
    return ext.post(V1 + "/bank/deposits", json=body, headers={"Idempotency-Key": k or key()})


def test_deposit_workflow(world, ext, db):
    alice, bob, fid, aid = world["alice"], world["bob"], world["fid"], world["aid"]
    r = deposit(ext, bob, fid, "500.00")  # account_id omitted: bob has exactly one account
    assert r.status_code == 201 and r.json()["status"] == "pending_banker_confirmation"
    rid = r.json()["id"]
    assert ext.get(f"{V1}/bank/accounts/{aid}").json()["balance"] == "0.00"  # pending: not booked
    # the depositor cannot confirm his own deposit; the banker can
    assert ext.post(f"{V1}/bank/requests/{rid}/confirm").status_code == 403
    ext.as_(alice, fid)
    assert [x["id"] for x in ext.get(V1 + "/bank/requests").json()["items"]] == [rid]
    c = ext.post(f"{V1}/bank/requests/{rid}/confirm")
    assert c.status_code == 200 and c.json()["status"] == "completed"
    # duplicate confirmation: same result, no second posting
    again = ext.post(f"{V1}/bank/requests/{rid}/confirm")
    assert again.status_code == 200 and again.json()["ledger_transaction_id"] == c.json()["ledger_transaction_id"]
    assert ext.get(f"{V1}/bank/accounts/{aid}").json()["balance"] == "500.00"
    txs = ext.get(f"{V1}/bank/accounts/{aid}/transactions").json()
    assert txs["total"] == 1 and txs["items"][0]["signed_amount"] == "500.00"
    assert len(db.scalars(select(BankTransaction)).all()) == 1


def test_withdrawal_workflow_needs_acknowledgement(world, ext):
    alice, bob, fid, aid = world["alice"], world["bob"], world["fid"], world["aid"]
    rid = deposit(ext, bob, fid, "1000.00").json()["id"]
    ext.as_(alice, fid)
    ext.post(f"{V1}/bank/requests/{rid}/confirm")
    ext.as_(bob, fid)
    w = ext.post(V1 + "/bank/withdrawals", json={"amount": "800.00"}, headers={"Idempotency-Key": key()}).json()
    acc = ext.get(f"{V1}/bank/accounts/{aid}").json()
    assert (acc["balance"], acc["reserved_amount"], acc["available_balance"]) == ("1000.00", "800.00", "200.00")
    # over-commitment is refused by the existing reservation rule
    r = ext.post(V1 + "/bank/withdrawals", json={"amount": "200.01"}, headers={"Idempotency-Key": key()})
    assert r.status_code == 409 and r.json()["code"] == "insufficient_available"
    # depositor cannot skip the banker
    assert ext.post(f"{V1}/bank/requests/{w['id']}/acknowledge").json()["code"] == "invalid_transition"
    ext.as_(alice, fid)
    assert ext.post(f"{V1}/bank/requests/{w['id']}/confirm").json()["status"] == "pending_depositor_confirmation"
    assert ext.get(f"{V1}/bank/accounts/{aid}").json()["balance"] == "1000.00"  # not deducted yet
    assert ext.post(f"{V1}/bank/requests/{w['id']}/acknowledge").status_code == 403  # banker cannot acknowledge
    ext.as_(bob, fid)
    done = ext.post(f"{V1}/bank/requests/{w['id']}/acknowledge")
    assert done.status_code == 200 and done.json()["status"] == "completed"
    assert ext.post(f"{V1}/bank/requests/{w['id']}/acknowledge").status_code == 200  # duplicate: no 2nd deduction
    acc = ext.get(f"{V1}/bank/accounts/{aid}").json()
    assert (acc["balance"], acc["available_balance"]) == ("200.00", "200.00")


def test_idempotency_key_reuses_existing_request_protection(world, ext):
    bob, fid = world["bob"], world["fid"]
    k = key()
    r1, r2 = deposit(ext, bob, fid, "10.00", k=k), deposit(ext, bob, fid, "10.00", k=k)
    assert (r1.status_code, r2.status_code) == (201, 200) and r1.json()["id"] == r2.json()["id"]
    r3 = deposit(ext, bob, fid, "11.00", k=k)
    assert r3.status_code == 409 and r3.json()["code"] == "idempotency_mismatch"
    bad = ext.post(V1 + "/bank/deposits", json={"amount": "1.00"}, headers={"Idempotency-Key": "short"})
    assert bad.status_code == 422 and bad.json()["code"] == "invalid_idempotency_key"


def test_concurrent_confirmations_post_once(world, ext, db):
    alice, bob, fid, aid = world["alice"], world["bob"], world["fid"], world["aid"]
    rid = deposit(ext, bob, fid, "50.00").json()["id"]
    ext.as_(alice, fid)
    codes, lock = [], threading.Lock()

    def worker():
        r = TestClient(app).post(f"{V1}/bank/requests/{rid}/confirm", headers={"Content-Type": "application/json"})
        with lock:
            codes.append(r.status_code)

    ts = [threading.Thread(target=worker) for _ in range(6)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert codes == [200] * 6
    assert ext.get(f"{V1}/bank/accounts/{aid}").json()["balance"] == "50.00"
    assert len(db.scalars(select(BankTransaction)).all()) == 1


def test_bank_role_and_family_isolation(world, ext):
    alice, bob, carol, fid, aid, efid, eaid = (world[k] for k in ("alice", "bob", "carol", "fid", "aid", "efid", "eaid"))
    rid = deposit(ext, bob, fid).json()["id"]
    # a member without an account sees nothing and cannot act
    ext.as_(carol, fid)
    assert ext.get(V1 + "/bank/accounts").json()["items"] == []
    assert ext.get(f"{V1}/bank/accounts/{aid}").status_code == 404
    assert ext.get(f"{V1}/bank/accounts/{aid}/transactions").status_code == 404
    assert ext.post(f"{V1}/bank/requests/{rid}/confirm").status_code == 404
    assert ext.post(V1 + "/bank/deposits", json={"amount": "1.00"}).json()["code"] == "account_id_required"
    assert ext.post(V1 + "/bank/deposits", json={"amount": "1.00", "account_id": aid}).status_code == 404
    # the banker cannot request on someone else's account (only the depositor can)
    ext.as_(alice, fid)
    assert ext.post(V1 + "/bank/deposits", json={"amount": "1.00", "account_id": aid}).status_code == 403
    # ids from another family are invisible
    assert ext.get(f"{V1}/bank/accounts/{eaid}").status_code == 404
    ext.as_(world["eve"], efid)
    assert ext.get(f"{V1}/bank/accounts/{aid}").status_code == 404
    assert ext.post(f"{V1}/bank/requests/{rid}/confirm").status_code == 404
    assert ext.get(V1 + "/bank/requests").json()["items"] == []
    # depositor sees only his own account
    ext.as_(bob, fid)
    assert [a["id"] for a in ext.get(V1 + "/bank/accounts").json()["items"]] == [aid]


# ---------------------------------------------------------------- notifications

def test_notifications_are_the_callers_and_scoped_to_the_family(world, ext):
    alice, bob, fid = world["alice"], world["bob"], world["fid"]
    rid = deposit(ext, bob, fid).json()["id"]
    ext.as_(alice, fid)
    page = ext.get(V1 + "/notifications").json()
    assert page["unread"] == 1 and page["items"][0]["event_type"] == "bank.deposit_requested"
    assert ext.get(V1 + "/notifications/unread-count").json() == {"unread": 1}
    ext.post(f"{V1}/bank/requests/{rid}/confirm")
    ext.as_(bob, fid)
    assert [n["event_type"] for n in ext.get(V1 + "/notifications").json()["items"]] == ["bank.deposit_completed"]
    assert ext.get(V1 + "/notifications", params={"unread_only": True}).json()["unread"] == 1
    # bob also belongs to a second family where he is the banker of his own account; a request there
    # notifies him in THAT family only
    f2 = bob.create_family("Bob 的第二個家")["id"]
    bob.post(f"/api/families/{f2}/bank", json={"confirm": True})
    acc2 = bob.post(f"/api/families/{f2}/bank/accounts", json={"owner_id": bob.id}).json()["id"]
    ext.as_(bob, f2)
    ext.post(V1 + "/bank/deposits", json={"amount": "1.00", "account_id": acc2}, headers={"Idempotency-Key": key()})
    assert [n["event_type"] for n in ext.get(V1 + "/notifications").json()["items"]] == ["bank.deposit_requested"]
    ext.as_(bob, fid)
    assert [n["event_type"] for n in ext.get(V1 + "/notifications").json()["items"]] == ["bank.deposit_completed"]
    assert ext.get(V1 + "/notifications/unread-count").json() == {"unread": 1}


# ---------------------------------------------------------------- OpenAPI / docs / instructions

def test_external_openapi_contains_only_external_operations(world, ext, monkeypatch):
    monkeypatch.setattr(get_settings(), "public_base_url", "http://localhost:8081")
    schema = ext.get(V1 + "/openapi.json").json()
    assert schema["openapi"].startswith("3.1")
    paths = set(schema["paths"])
    assert paths == {
        "/me", "/family", "/family/members", "/notes", "/notes/{note_id}", "/categories",
        "/bank/accounts", "/bank/accounts/{account_id}", "/bank/accounts/{account_id}/transactions",
        "/bank/requests", "/bank/deposits", "/bank/withdrawals",
        "/bank/requests/{request_id}/confirm", "/bank/requests/{request_id}/acknowledge",
        "/notifications", "/notifications/unread-count", "/ai-instructions.md",
    }
    assert not any(p.startswith("/api") or "families" in p for p in paths)  # no internal routes
    ops = [op["operationId"] for p in schema["paths"].values() for op in p.values()]
    assert len(ops) == len(set(ops)) == 18
    assert all(op.get("summary") for p in schema["paths"].values() for op in p.values())
    assert "securitySchemes" not in schema.get("components", {}) and "security" not in schema
    # server URL is configurable and /api/v1 is not duplicated in the paths
    assert schema["servers"][0]["url"].endswith("/api/v1")
    create = schema["paths"]["/notes"]["post"]
    assert "examples" in str(schema["components"]["schemas"]["NoteCreateIn"])
    assert {"201", "422", "503"} <= set(create["responses"])
    dep = schema["paths"]["/bank/deposits"]["post"]
    assert any(p["name"] == "Idempotency-Key" for p in dep["parameters"])


def test_swagger_and_ai_instructions(world, ext):
    docs = ext.get(V1 + "/docs")
    assert docs.status_code == 200 and "swagger" in docs.text.lower() and "/api/v1/openapi.json" in docs.text
    md = ext.get(V1 + "/ai-instructions.md")
    assert md.status_code == 200 and md.headers["content-type"].startswith("text/markdown")
    assert "private" in md.text and "Idempotency-Key" in md.text and "{BASE_URL}" not in md.text


def test_internal_api_and_website_are_unaffected(world, ext):
    # the internal schema does not list the external routes, and website calls still need CSRF
    internal = TestClient(app).get("/api/openapi.json").json()
    assert not any(p.startswith("/api/v1") for p in internal["paths"])
    assert world["alice"].get(f"/api/families/{world['fid']}/notes").status_code == 200
    r = TestClient(app).post(f"/api/families/{world['fid']}/notes", json={"title": "x"})
    assert r.status_code in (401, 403)
