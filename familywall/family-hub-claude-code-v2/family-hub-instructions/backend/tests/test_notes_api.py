from datetime import date


def url(fid, nid=None):
    return f"/api/families/{fid}/notes" + (f"/{nid}" if nid else "")


def test_create_defaults_only_title_and_content(family_pair):
    admin, _, fid = family_pair
    r = admin.post(url(fid), json={"title": "買牛奶", "content": "兩瓶"})
    assert r.status_code == 201
    n = r.json()
    assert n["category"] == "general" and n["shared"] is False
    assert n["event_date"] is None and n["effective_date"] is None and n["days_until"] is None
    assert n["period_enabled"] is False and n["period_type"] is None
    assert n["permissions"]["can_edit"] is True
    # extra fields are not accepted at creation
    assert admin.post(url(fid), json={"title": "x", "shared": True}).status_code == 422
    assert admin.post(url(fid), json={"title": ""}).status_code == 422
    assert admin.post(url(fid), json={"title": "x" * 201}).status_code == 422
    assert admin.post(url(fid), json={"title": "x", "content": "y" * 20001}).status_code == 422


def test_private_and_shared_visibility(family_pair):
    admin, member, fid = family_pair
    nid = admin.post(url(fid), json={"title": "秘密"}).json()["id"]
    assert member.get(url(fid)).json() == []
    assert member.get(url(fid, nid)).status_code == 404
    assert member.patch(url(fid, nid), json={"title": "hack"}).status_code == 404
    assert member.delete(url(fid, nid)).status_code == 404

    admin.patch(url(fid, nid), json={"shared": True})
    seen = member.get(url(fid)).json()
    assert len(seen) == 1 and seen[0]["permissions"]["can_edit"] is False
    assert seen[0]["owner"]["display_name"] == "Alice"
    # shared notes are read-only for non-owners
    assert member.patch(url(fid, nid), json={"title": "hack"}).status_code == 403
    assert member.patch(url(fid, nid), json={"shared": False}).status_code == 403
    assert member.delete(url(fid, nid)).status_code == 403
    # module summary counts only visible notes
    admin.post(url(fid), json={"title": "另一個秘密"})
    mods = {m["key"]: m for m in member.get(f"/api/families/{fid}/modules").json()}
    assert mods["notes"]["summary"] == {"count": 1}
    mods = {m["key"]: m for m in admin.get(f"/api/families/{fid}/modules").json()}
    assert mods["notes"]["summary"] == {"count": 2}


def test_owner_edit_and_delete(family_pair):
    admin, _, fid = family_pair
    nid = admin.post(url(fid), json={"title": "a"}).json()["id"]
    r = admin.patch(url(fid, nid), json={"title": "b", "content": "c", "category": "birthday"})
    assert r.status_code == 200 and (r.json()["title"], r.json()["category"]) == ("b", "birthday")
    assert admin.patch(url(fid, nid), json={"category": "spaceship"}).status_code == 422
    assert admin.patch(url(fid, nid), json={"owner_id": admin.id}).status_code == 422
    assert admin.delete(url(fid, nid)).status_code == 204
    assert admin.get(url(fid, nid)).status_code == 404


def test_cross_family_note_idor(family_pair, api_factory):
    admin, _, fid = family_pair
    nid = admin.post(url(fid), json={"title": "x"}).json()["id"]
    admin.patch(url(fid, nid), json={"shared": True})
    eve = api_factory().register("eve")
    efid = eve.create_family()["id"]
    # eve uses her own family id with someone else's note id
    assert eve.get(url(efid, nid)).status_code == 404
    assert eve.patch(url(efid, nid), json={"title": "x"}).status_code == 404
    # admin uses another family id in path for own note
    admin_other = admin.create_family("第二個家")["id"]
    assert admin.get(url(admin_other, nid)).status_code == 404


def test_recurrence_via_api(family_pair, freeze_today):
    admin, _, fid = family_pair
    freeze_today(date(2025, 2, 10))
    nid = admin.post(url(fid), json={"title": "繳房租"}).json()["id"]
    n = admin.patch(url(fid, nid), json={"event_date": "2025-01-31"}).json()
    assert n["effective_date"] == "2025-01-31" and n["days_until"] == -10
    n = admin.patch(url(fid, nid), json={"period_enabled": True}).json()
    assert n["period_type"] == "monthly" and n["event_date"] == "2025-01-31"
    assert n["effective_date"] == "2025-02-28" and n["days_until"] == 18
    freeze_today(date(2025, 3, 1))
    n = admin.get(url(fid, nid)).json()
    assert n["effective_date"] == "2025-03-31"
    assert admin.patch(url(fid, nid), json={"event_date": None}).status_code == 422
    n = admin.patch(url(fid, nid), json={"period_type": "weekly"}).json()
    assert n["event_date"] == "2025-03-31" and n["effective_date"] == "2025-03-31"
    n = admin.patch(url(fid, nid), json={"period_enabled": False}).json()
    assert (n["period_enabled"], n["period_type"], n["event_date"]) == (False, None, "2025-03-31")
    n = admin.patch(url(fid, nid), json={"event_date": None}).json()
    assert n["event_date"] is None


def test_sorting_and_filters(family_pair, freeze_today):
    admin, member, fid = family_pair
    freeze_today(date(2025, 6, 10))

    def mk(title, **patch):
        nid = admin.post(url(fid), json={"title": title, "content": f"內容 {title}"}).json()["id"]
        if patch:
            admin.patch(url(fid, nid), json=patch)
        return nid

    mk("undated")
    mk("soon", event_date="2025-06-11")
    mk("later", event_date="2025-07-01", category="travel")
    mk("old", event_date="2025-06-01")
    mk("older", event_date="2025-05-01")
    mk("today", event_date="2025-06-10", shared=True)
    mk("repeat", event_date="2025-01-15", period_enabled=True)  # -> 2025-06-15

    titles = [n["title"] for n in admin.get(url(fid)).json()]
    assert titles == ["today", "soon", "repeat", "later", "undated", "old", "older"]

    def q(**params):
        return [n["title"] for n in admin.get(url(fid), params=params).json()]

    assert q(include_expired="false") == ["today", "soon", "repeat", "later", "undated"]
    assert q(share="shared") == ["today"]
    assert "today" not in q(share="private")
    assert q(category="travel") == ["later"]
    assert q(task_type="periodic") == ["repeat"]
    assert "repeat" not in q(task_type="once")
    assert q(q="內容 so") == ["soon"]
    assert q(q="%") == []  # LIKE wildcards are escaped
    assert admin.get(url(fid), params={"category": "bogus"}).status_code == 422
    # member search only covers visible notes
    assert [n["title"] for n in member.get(url(fid), params={"q": "o"}).json()] == ["today"]
