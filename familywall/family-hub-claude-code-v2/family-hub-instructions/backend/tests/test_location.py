"""Enhancement Phase 5: Family Location authorization, privacy and ordering rules."""

import threading
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core import clock
from app.main import app
from app.models.location import FamilyLocationShare, FamilyMemberLocation
from tests.conftest import Api


def L(fid):
    return f"/api/families/{fid}/locations"


def share(api, fid, enabled=True):
    return api.c.put(f"/api/families/{fid}/location/sharing", json={"enabled": enabled}, headers={"X-CSRF-Token": api.csrf})


def report(api, fid, lat=25.0330, lon=121.5654, acc=12.5, captured=None, **extra):
    captured = captured or clock.utcnow()
    body = {"latitude": lat, "longitude": lon, "accuracy": acc, "captured_at": captured.isoformat(), **extra}
    return api.c.put(f"/api/families/{fid}/location/me", json=body, headers={"X-CSRF-Token": api.csrf})


def members(api, fid):
    r = api.get(L(fid))
    assert r.status_code == 200, r.text
    return {m["display_name"]: m for m in r.json()["members"]}


def test_sharing_is_off_by_default(family_pair):
    admin, member, fid = family_pair
    data = admin.get(L(fid)).json()
    assert data["my_sharing"] is False
    assert all(m["sharing"] is False and m["location"] is None for m in data["members"])
    assert report(admin, fid).json()["code"] == "sharing_disabled"
    s = data["settings"]
    assert (s["update_interval_seconds"], s["movement_threshold_meters"], s["stale_seconds"]) == (60, 50, 300)
    assert 30 <= s["poll_seconds"] <= 60 and "openstreetmap" in s["tile_attribution"].lower()


def test_share_report_and_view(family_pair):
    admin, member, fid = family_pair
    assert share(member, fid).json() == {"enabled": True}
    assert report(member, fid, lat=24.1477, lon=120.6736, acc=8).status_code == 200
    seen = members(admin, fid)["Bob"]
    assert seen["sharing"] is True and seen["location"]["latitude"] == pytest.approx(24.1477)
    assert seen["location"]["accuracy"] == 8 and seen["location"]["stale"] is False
    assert seen["location"]["captured_at"] and seen["location"]["received_at"]
    assert members(admin, fid)["Alice"]["location"] is None  # admin does not share


def test_revocation_deletes_position_immediately(family_pair, db):
    admin, member, fid = family_pair
    share(member, fid)
    report(member, fid)
    assert share(member, fid, False).json() == {"enabled": False}
    assert members(admin, fid)["Bob"] == {**members(admin, fid)["Bob"], "sharing": False, "location": None}
    assert db.scalar(select(FamilyMemberLocation)) is None
    assert report(member, fid).json()["code"] == "sharing_disabled"
    # re-enabling does not resurrect the old position
    share(member, fid)
    assert members(admin, fid)["Bob"]["location"] is None


def test_admin_cannot_enable_or_report_for_others(family_pair):
    admin, member, fid = family_pair
    # no API accepts another member's id: extra fields are rejected
    r = admin.c.put(f"/api/families/{fid}/location/sharing", json={"enabled": True, "user_id": member.id},
                    headers={"X-CSRF-Token": admin.csrf})
    assert r.status_code == 422
    share(member, fid)
    assert report(admin, fid, user_id=member.id).status_code == 422
    assert members(admin, fid)["Bob"]["location"] is None
    # admin enabling their own sharing does not affect Bob's position
    share(admin, fid)
    report(admin, fid)
    assert members(member, fid)["Bob"]["location"] is None


def test_cross_family_isolation(family_pair, api_factory):
    admin, member, fid = family_pair
    share(member, fid)
    report(member, fid)
    eve = api_factory().register("eve")
    efid = eve.create_family("別家")["id"]
    for r in (eve.get(L(fid)), share(eve, fid), report(eve, fid)):
        assert r.status_code == 404
    # Bob's family-A position never appears in another family he belongs to, and sharing is per family
    member.join(eve.invite(efid))
    bob_in_b = members(eve, efid)["Bob"]
    assert bob_in_b["sharing"] is False and bob_in_b["location"] is None
    assert member.get(L(efid)).json()["my_sharing"] is False  # joining does not enable sharing


def test_leaving_family_deletes_location_data(family_pair, db):
    admin, member, fid = family_pair
    share(member, fid)
    report(member, fid)
    assert member.post(f"/api/families/{fid}/leave").status_code == 204
    assert db.scalar(select(FamilyMemberLocation)) is None
    assert db.scalar(select(FamilyLocationShare)) is None
    assert "Bob" not in members(admin, fid)


def test_removed_member_location_deleted(family_pair, db):
    admin, member, fid = family_pair
    share(member, fid)
    report(member, fid)
    assert admin.delete(f"/api/families/{fid}/members/{member.id}").status_code == 204
    assert db.scalar(select(FamilyMemberLocation)) is None


def test_out_of_order_and_invalid_reports(family_pair, clock_offset):
    admin, member, fid = family_pair
    share(member, fid)
    t1 = clock.utcnow()
    assert report(member, fid, captured=t1).status_code == 200
    clock_offset(30)
    # an older fix delivered late must not overwrite the newer one
    assert report(member, fid, lat=1, captured=t1 - timedelta(seconds=5)).json()["code"] == "stale_update"
    assert report(member, fid, lat=1, captured=t1).json()["code"] == "stale_update"  # cached duplicate
    assert members(admin, fid)["Bob"]["location"]["latitude"] == pytest.approx(25.033)
    now = clock.utcnow()
    assert report(member, fid, captured=now + timedelta(minutes=10)).json()["code"] == "invalid_capture_time"
    assert report(member, fid, captured=now - timedelta(minutes=11)).json()["code"] == "capture_too_old"
    for bad in ({"lat": 91}, {"lon": -181}, {"acc": -1}):
        assert report(member, fid, **{"lat": 0, "lon": 0, "acc": 5, **bad}).status_code == 422
    naive = {"latitude": 1, "longitude": 1, "accuracy": 1, "captured_at": "2026-01-01T00:00:00"}
    assert member.c.put(f"/api/families/{fid}/location/me", json=naive, headers={"X-CSRF-Token": member.csrf}).status_code == 422
    assert report(member, fid, captured=now).status_code == 200


def test_report_rate_limit(family_pair, clock_offset):
    admin, member, fid = family_pair
    share(member, fid)
    assert report(member, fid).status_code == 200
    clock_offset(1)
    assert report(member, fid).json()["code"] == "too_frequent"
    clock_offset(10)
    assert report(member, fid).status_code == 200


def test_stale_flag(family_pair, clock_offset):
    admin, member, fid = family_pair
    share(member, fid)
    report(member, fid)
    clock_offset(301)
    loc = members(admin, fid)["Bob"]["location"]
    assert loc["stale"] is True  # last known position, clearly marked, never presented as live


def test_module_can_be_disabled(family_pair):
    admin, member, fid = family_pair
    admin.patch(f"/api/families/{fid}/modules", json={"key": "location", "enabled": False})
    assert member.get(L(fid)).json()["code"] == "module_disabled"
    assert share(member, fid).status_code == 403


def test_csrf_required_for_location_writes(family_pair):
    admin, member, fid = family_pair
    r = member.c.put(f"/api/families/{fid}/location/sharing", json={"enabled": True})
    assert r.status_code == 403


def test_summary_on_family_home(family_pair):
    admin, member, fid = family_pair
    share(member, fid)
    mods = {m["key"]: m for m in admin.get(f"/api/families/{fid}/modules").json()}
    assert mods["location"]["summary"] == {"sharing_count": 1, "my_sharing": False}


def test_concurrent_report_and_revocation(family_pair, db):
    """A report racing a revocation never leaves a position behind once sharing is off."""
    admin, member, fid = family_pair
    for i in range(10):
        share(member, fid)
        results = {}

        def clone():
            c = Api.__new__(Api)
            c.c = TestClient(app)
            c.c.cookies.update(member.c.cookies)
            c.csrf = member.csrf
            return c

        a, b = clone(), clone()
        cap = datetime.now(timezone.utc)  # the position was deleted by the previous revocation
        t1 = threading.Thread(target=lambda: results.__setitem__("r", report(a, fid, captured=cap).status_code))
        t2 = threading.Thread(target=lambda: results.__setitem__("s", share(b, fid, False).status_code))
        t1.start(), t2.start()
        t1.join(), t2.join()
        assert results["s"] == 200 and results["r"] in (200, 403)
        db.expire_all()
        assert db.scalar(select(FamilyMemberLocation)) is None
