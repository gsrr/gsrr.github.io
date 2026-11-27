from datetime import timedelta

from app.core import clock


def test_create_and_list_multiple_families(api_factory):
    a = api_factory().register("alice", "Alice")
    f1 = a.create_family("陳家")
    f2 = a.create_family("林家")
    assert f1["my_role"] == "admin"
    fams = a.get("/api/families").json()
    assert [f["name"] for f in fams] == ["陳家", "林家"]
    assert fams[0]["members"][0]["display_name"] == "Alice"
    assert fams[0]["member_count"] == 1
    mods = a.get(f"/api/families/{f2['id']}/modules").json()
    assert {m["key"]: m["enabled"] for m in mods} == {"notes": True, "bank": True, "location": True}


def test_create_requires_name_only(api_factory):
    a = api_factory().register()
    assert a.post("/api/families", json={"name": ""}).status_code == 422
    assert a.post("/api/families", json={"name": "x", "created_by": "someone"}).status_code == 422


def test_invitation_join_single_use(api_factory):
    admin = api_factory().register("alice")
    b = api_factory().register("bob")
    c = api_factory().register("carol")
    fid = admin.create_family()["id"]
    token = admin.invite(fid)
    joined = b.join(token)
    assert joined["id"] == fid and joined["my_role"] == "member"
    assert joined["member_count"] == 2
    r = c.post("/api/families/join", json={"token": token})
    assert r.status_code == 422  # single use
    assert c.get(f"/api/families/{fid}").status_code == 404


def test_already_member_conflict(api_factory):
    admin = api_factory().register()
    fid = admin.create_family()["id"]
    r = admin.post("/api/families/join", json={"token": admin.invite(fid)})
    assert r.status_code == 409


def test_revoked_and_expired_invitations(api_factory, monkeypatch):
    admin = api_factory().register()
    b = api_factory().register()
    fid = admin.create_family()["id"]
    r = admin.post(f"/api/families/{fid}/invitations").json()
    assert len(admin.get(f"/api/families/{fid}/invitations").json()) == 1
    assert admin.delete(f"/api/families/{fid}/invitations/{r['id']}").status_code == 204
    assert admin.get(f"/api/families/{fid}/invitations").json() == []
    assert b.post("/api/families/join", json={"token": r["token"]}).status_code == 422

    token = admin.invite(fid)
    real = clock.utcnow
    monkeypatch.setattr(clock, "utcnow", lambda: real() + timedelta(hours=25))
    assert b.post("/api/families/join", json={"token": token}).status_code == 422


def test_member_cannot_admin(family_pair):
    admin, member, fid = family_pair
    assert member.post(f"/api/families/{fid}/invitations").status_code == 403
    assert member.get(f"/api/families/{fid}/invitations").status_code == 403
    assert member.patch(f"/api/families/{fid}", json={"name": "改名"}).status_code == 403
    assert member.delete(f"/api/families/{fid}/members/{admin.id}").status_code == 403
    assert member.patch(f"/api/families/{fid}/modules", json={"key": "bank", "enabled": False}).status_code == 403
    assert admin.patch(f"/api/families/{fid}", json={"name": "改名"}).json()["name"] == "改名"


def test_cross_family_isolation(family_pair, api_factory):
    admin, member, fid = family_pair
    outsider = api_factory().register("eve")
    other_fid = outsider.create_family("別人家")["id"]
    for url in (f"/api/families/{fid}", f"/api/families/{fid}/members", f"/api/families/{fid}/modules",
                f"/api/families/{fid}/notes", f"/api/families/{fid}/bank"):
        assert outsider.get(url).status_code == 404, url
    assert outsider.post(f"/api/families/{fid}/invitations").status_code == 404
    assert outsider.post(f"/api/families/{fid}/notes", json={"title": "x"}).status_code == 404
    assert admin.get(f"/api/families/{other_fid}").status_code == 404
    assert [f["id"] for f in outsider.get("/api/families").json()] == [other_fid]


def test_last_admin_cannot_leave(family_pair):
    admin, _, fid = family_pair
    r = admin.post(f"/api/families/{fid}/leave")
    assert r.status_code == 409 and r.json()["code"] == "last_admin"


def test_remove_and_leave_rules(family_pair, api_factory):
    admin, member, fid = family_pair
    member.post(f"/api/families/{fid}/notes", json={"title": "mine"})
    r = admin.delete(f"/api/families/{fid}/members/{member.id}")
    assert r.status_code == 409 and "便利貼" in r.json()["detail"]

    c = api_factory().register("carol")
    c.join(admin.invite(fid))
    assert c.post(f"/api/families/{fid}/leave").status_code == 204
    assert c.get(f"/api/families/{fid}").status_code == 404

    d = api_factory().register("dave")
    d.join(admin.invite(fid))
    assert admin.delete(f"/api/families/{fid}/members/{d.id}").status_code == 204
    assert len(admin.get(f"/api/families/{fid}/members").json()) == 2


def test_banker_and_depositor_cannot_leave(family_pair):
    admin, member, fid = family_pair
    admin.post(f"/api/families/{fid}/bank", json={"confirm": True})
    admin.post(f"/api/families/{fid}/bank/accounts", json={"owner_id": member.id})
    r = member.post(f"/api/families/{fid}/leave")
    assert r.status_code == 409 and "銀行" in r.json()["detail"]


def test_module_toggle_blocks_api_but_keeps_data(family_pair, db):
    admin, member, fid = family_pair
    admin.post(f"/api/families/{fid}/notes", json={"title": "keep me"})
    assert admin.patch(f"/api/families/{fid}/modules", json={"key": "notes", "enabled": False}).status_code == 200
    r = admin.get(f"/api/families/{fid}/notes")
    assert r.status_code == 403 and r.json()["code"] == "module_disabled"
    mods = {m["key"]: m for m in member.get(f"/api/families/{fid}/modules").json()}
    assert mods["notes"]["enabled"] is False and mods["notes"]["summary"] is None
    admin.patch(f"/api/families/{fid}/modules", json={"key": "notes", "enabled": True})
    assert [n["title"] for n in admin.get(f"/api/families/{fid}/notes").json()] == ["keep me"]
    assert admin.patch(f"/api/families/{fid}/modules", json={"key": "nope", "enabled": True}).status_code == 404


def test_admin_role_cannot_be_injected(family_pair):
    # role only changes server-side; there is no API to self-promote
    admin, member, fid = family_pair
    assert member.patch(f"/api/families/{fid}", json={"name": "x", "role": "admin"}).status_code == 422
    roles = {m["user_id"]: m["role"] for m in member.get(f"/api/families/{fid}/members").json()}
    assert roles[member.id] == "member"
