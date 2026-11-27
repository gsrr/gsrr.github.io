"""v0.6 NOTIFY-01..03: persistent Notification Center and WebSocket delivery."""

import uuid

import pytest
from sqlalchemy import select
from starlette.websockets import WebSocketDisconnect

from app.api import realtime as rt_api
from app.core.db import get_sessionmaker
from app.core.realtime import manager
from app.models import Notification, UserSession
from app.services import notifications as notif
from tests.conftest import new_key

ORIGIN = {"origin": "http://testserver"}


def B(fid):
    return f"/api/families/{fid}/bank"


@pytest.fixture
def bank(family_pair):
    alice, bob, fid = family_pair
    alice.post(B(fid), json={"confirm": True})
    aid = alice.post(f"{B(fid)}/accounts", json={"owner_id": bob.id}).json()["id"]
    return alice, bob, fid, aid


def request(api, fid, aid, kind="deposit", amount="10.00"):
    r = api.post(f"{B(fid)}/accounts/{aid}/requests", json={"kind": kind, "amount": amount, "idempotency_key": new_key()})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def make(user_id, family_id=None, title="t"):
    with get_sessionmaker()() as db, db.begin():
        n = notif.notify(db, uuid.UUID(user_id), family_id=uuid.UUID(family_id) if family_id else None,
                         module="test", event_type="test.event", title=title, message="m")
        return str(n.id)


# ---------------------------------------------------------------- Notification Center API

def test_unread_count_list_mark_read_and_all(bank):
    alice, bob, fid, aid = bank
    for _ in range(3):
        request(bob, fid, aid)
    assert alice.get("/api/notifications/unread-count").json() == {"unread": 3}
    page = alice.get("/api/notifications", params={"limit": 2}).json()
    assert page["unread"] == 3 and page["has_more"] is True and len(page["items"]) == 2
    more = alice.get("/api/notifications", params={"limit": 2, "before": page["items"][-1]["id"]}).json()
    assert len(more["items"]) == 1 and more["has_more"] is False
    first = page["items"][0]
    assert first["read_at"] is None and first["title"] == "新存款申請" and first["link"].startswith(f"/families/{fid}/bank/accounts/{aid}")
    r = alice.post(f"/api/notifications/{first['id']}/read")
    assert r.status_code == 200 and r.json()["read_at"] is not None
    assert alice.get("/api/notifications/unread-count").json() == {"unread": 2}
    assert len(alice.get("/api/notifications", params={"unread_only": True}).json()["items"]) == 2
    assert alice.post("/api/notifications/read-all").json() == {"unread": 0}
    assert alice.get("/api/notifications/unread-count").json() == {"unread": 0}
    # history is kept (no automatic deletion)
    assert len(alice.get("/api/notifications", params={"limit": 50}).json()["items"]) == 3


def test_reading_does_not_complete_the_transaction(bank):
    alice, bob, fid, aid = bank
    rid = request(bob, fid, aid)
    alice.post("/api/notifications/read-all")
    pending = alice.get(f"{B(fid)}/requests").json()
    assert [r["id"] for r in pending] == [rid] and pending[0]["status"] == "pending_banker_confirmation"


def test_isolation_between_users_and_families(bank, api_factory):
    alice, bob, fid, aid = bank
    request(bob, fid, aid)
    nid = alice.get("/api/notifications").json()["items"][0]["id"]
    assert bob.get("/api/notifications").json()["items"] == []
    assert bob.post(f"/api/notifications/{nid}/read").status_code == 404
    bob.post("/api/notifications/read-all")
    assert alice.get("/api/notifications/unread-count").json() == {"unread": 1}
    eve = api_factory().register("eve")
    assert eve.get("/api/notifications").json()["items"] == [] and eve.post(f"/api/notifications/{nid}/read").status_code == 404
    assert api_factory().get("/api/notifications").status_code == 401


def test_notifications_of_a_family_disappear_after_leaving(family_pair):
    alice, bob, fid = family_pair
    make(bob.id, fid, "家庭通知")
    make(bob.id, None, "個人通知")
    assert bob.get("/api/notifications/unread-count").json() == {"unread": 2}
    assert bob.post(f"/api/families/{fid}/leave").status_code == 204
    titles = [n["title"] for n in bob.get("/api/notifications").json()["items"]]
    assert titles == ["個人通知"]


def test_rollback_leaves_no_notification_and_publishes_nothing(bank, monkeypatch):
    alice, bob, fid, aid = bank
    sent = []
    monkeypatch.setattr(manager, "publish", lambda users, msg: sent.append(msg))
    with pytest.raises(RuntimeError):
        with get_sessionmaker()() as db, db.begin():
            notif.notify(db, uuid.UUID(bob.id), family_id=uuid.UUID(fid), module="test", event_type="x", title="t", message="m")
            raise RuntimeError("business failure")
    with get_sessionmaker()() as db:
        assert db.scalars(select(Notification)).all() == []
    assert sent == []


def test_delivery_failure_does_not_affect_the_financial_transaction(bank, monkeypatch):
    alice, bob, fid, aid = bank

    def boom(*a, **k):
        raise RuntimeError("socket layer down")

    monkeypatch.setattr(manager, "_run", boom)
    rid = request(bob, fid, aid, amount="20.00")
    assert alice.post(f"{B(fid)}/accounts/{aid}/requests/{rid}/banker-confirm").json()["status"] == "completed"
    assert alice.get(f"{B(fid)}/accounts/{aid}").json()["balance"] == "20.00"
    assert bob.get("/api/notifications/unread-count").json() == {"unread": 1}  # still persisted


# ---------------------------------------------------------------- WebSocket

def test_ws_rejects_unauthenticated_and_foreign_origin(bank, api_factory):
    alice, *_ = bank
    anon = api_factory()
    with pytest.raises(WebSocketDisconnect):
        with anon.c.websocket_connect("/api/ws", headers=ORIGIN) as ws:
            ws.receive_json()
    with pytest.raises(WebSocketDisconnect):
        with alice.c.websocket_connect("/api/ws", headers={"origin": "https://evil.example"}) as ws:
            ws.receive_json()
    with pytest.raises(WebSocketDisconnect):
        with alice.c.websocket_connect("/api/ws") as ws:  # no Origin at all
            ws.receive_json()


def test_ws_hello_and_realtime_delivery_to_all_tabs(bank):
    alice, bob, fid, aid = bank
    rid = request(bob, fid, aid)
    with alice.c.websocket_connect("/api/ws", headers=ORIGIN) as a1, alice.c.websocket_connect("/api/ws", headers=ORIGIN) as a2, \
            bob.c.websocket_connect("/api/ws", headers=ORIGIN) as b1:
        assert a1.receive_json() == {"type": "hello", "unread": 1}  # offline notification recovered on connect
        assert a2.receive_json()["type"] == "hello" and b1.receive_json() == {"type": "hello", "unread": 0}
        alice.post(f"{B(fid)}/accounts/{aid}/requests/{rid}/banker-confirm")
        # bob: the persistent notification (with its id for de-duplication) + a data-changed hint
        got = [b1.receive_json(), b1.receive_json()]
        types = {m["type"] for m in got}
        assert types == {"notification", "bank_changed"}
        n = next(m for m in got if m["type"] == "notification")["notification"]
        assert n["event_type"] == "bank.deposit_completed" and n["id"]
        # alice's two tabs both learn that the account changed
        assert a1.receive_json()["type"] == "bank_changed" and a2.receive_json()["type"] == "bank_changed"
        # reading in one tab syncs the others
        alice.post("/api/notifications/read-all")
        assert a1.receive_json() == {"type": "notifications_changed"}
        assert a2.receive_json() == {"type": "notifications_changed"}
        a1.send_text("ping")
        assert a1.receive_json() == {"type": "pong"}


def test_ws_logout_closes_the_connection(bank):
    alice, *_ = bank
    with alice.c.websocket_connect("/api/ws", headers=ORIGIN) as ws:
        ws.receive_json()
        assert alice.post("/api/auth/logout").status_code == 204
        assert ws.receive_json() == {"type": "session_ended"}
        with pytest.raises(WebSocketDisconnect):
            ws.receive_json()


def test_ws_session_expiry_is_detected(bank, monkeypatch, db):
    alice, *_ = bank
    monkeypatch.setattr(rt_api, "HEARTBEAT_SECONDS", 0.2)
    monkeypatch.setattr(rt_api, "SESSION_RECHECK_SECONDS", 0)
    with alice.c.websocket_connect("/api/ws", headers=ORIGIN) as ws:
        ws.receive_json()
        db.query(UserSession).filter(UserSession.user_id == uuid.UUID(alice.id)).delete()  # session revoked elsewhere
        db.commit()
        msgs = []
        with pytest.raises(WebSocketDisconnect) as e:
            while True:
                msgs.append(ws.receive_json())
        assert e.value.code == 4401 and {"type": "session_ended"} in msgs


def test_ws_events_only_reach_current_family_members(family_pair):
    alice, bob, fid = family_pair
    with bob.c.websocket_connect("/api/ws", headers=ORIGIN) as ws:
        ws.receive_json()
        assert bob.post(f"/api/families/{fid}/leave").status_code == 204
        make(bob.id, fid, "不該即時送出")  # e.g. an event produced right after removal
        make(bob.id, None, "個人")
        msg = ws.receive_json()
        assert msg["type"] == "notification" and msg["notification"]["title"] == "個人"
