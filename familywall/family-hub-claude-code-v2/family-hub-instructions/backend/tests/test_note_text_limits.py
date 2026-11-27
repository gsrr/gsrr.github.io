"""Enhancement Phase 2: weighted title/content limits (ASCII 1, other code points 2)."""

import uuid

import pytest
from sqlalchemy import update

from app.models import Note
from app.schemas.text import NOTE_CONTENT_MAX, NOTE_TITLE_MAX, weighted_len


def url(fid, nid=None):
    return f"/api/families/{fid}/notes" + (f"/{nid}" if nid else "")


@pytest.mark.parametrize(
    ("text", "units"),
    [
        ("", 0), ("abc", 3), ("a b\n", 4), ("中文", 4), ("中a", 3), ("é", 2), ("😀", 2),
        ("👍🏽", 4), ("ｆ", 2), ("\t", 1),
    ],
)
def test_weighted_len(text, units):
    assert weighted_len(text) == units


def test_limits_are_40_and_200():
    assert (NOTE_TITLE_MAX, NOTE_CONTENT_MAX) == (40, 200)


@pytest.mark.parametrize(
    ("body", "ok"),
    [
        ({"title": "x" * 40}, True),
        ({"title": "x" * 41}, False),
        ({"title": "中" * 20}, True),
        ({"title": "中" * 20 + "a"}, False),
        ({"title": "  " + "x" * 40 + "  "}, True),  # surrounding whitespace is stripped first
        ({"title": "t", "content": "y" * 200}, True),
        ({"title": "t", "content": "y" * 201}, False),
        ({"title": "t", "content": "內" * 100}, True),
        ({"title": "t", "content": "內" * 99 + "a\n\nb"}, False),  # inner line breaks count (198 + 4)
        ({"title": "t", "content": "é" * 100}, True),  # NFC: é = 2 units each
        ({"title": "t", "content": "😀" * 101}, False),
    ],
)
def test_create_enforces_weighted_limits(family_pair, body, ok):
    admin, _, fid = family_pair
    r = admin.post(url(fid), json=body)
    assert r.status_code == (201 if ok else 422), r.text
    if not ok:
        assert "超過上限" in r.json()["detail"]


def test_patch_text_uses_same_rules(family_pair):
    admin, _, fid = family_pair
    nid = admin.post(url(fid), json={"title": "ok"}).json()["id"]
    assert admin.patch(url(fid, nid), json={"title": "中" * 21}).status_code == 422
    assert admin.patch(url(fid, nid), json={"content": "x" * 201}).status_code == 422
    assert admin.patch(url(fid, nid), json={"title": "中" * 20, "content": "x" * 200}).status_code == 200


def test_existing_oversized_note_is_preserved_and_metadata_editable(family_pair, db):
    """Notes saved under the old 200/20000-char limits are not truncated and stay editable for metadata."""
    admin, member, fid = family_pair
    nid = admin.post(url(fid), json={"title": "old"}).json()["id"]
    long_title, long_content = "舊" * 150, "長內容" * 2000  # 300 / 12000 units
    db.execute(update(Note).where(Note.id == uuid.UUID(nid)).values(title=long_title, content=long_content))
    db.commit()

    r = admin.get(url(fid, nid))
    assert r.status_code == 200 and r.json()["title"] == long_title and r.json()["content"] == long_content

    for patch in ({"category": "birthday"}, {"shared": True}, {"event_date": "2030-01-01"}, {"period_enabled": True}):
        r = admin.patch(url(fid, nid), json=patch)
        assert r.status_code == 200, (patch, r.text)
        assert r.json()["title"] == long_title and r.json()["content"] == long_content

    # editing only the title is allowed when the new title complies; content untouched
    r = admin.patch(url(fid, nid), json={"title": "新標題"})
    assert r.status_code == 200 and r.json()["content"] == long_content
    # re-sending the oversized content is rejected, nothing is truncated
    assert admin.patch(url(fid, nid), json={"content": long_content}).status_code == 422
    assert admin.get(url(fid, nid)).json()["content"] == long_content
    # a shared oversized note is still readable by the family
    assert member.get(url(fid, nid)).json()["content"] == long_content


def test_limit_error_does_not_echo_text(family_pair):
    admin, _, fid = family_pair
    secret = "SECRETVALUE" * 5
    r = admin.post(url(fid), json={"title": secret})
    assert r.status_code == 422 and "SECRETVALUE" not in r.text
