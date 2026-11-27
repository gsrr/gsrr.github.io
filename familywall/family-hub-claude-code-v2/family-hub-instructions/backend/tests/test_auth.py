from fastapi.testclient import TestClient
from sqlalchemy import select

from app.main import app
from app.models import User, UserSession


def test_health():
    r = TestClient(app).get("/api/health")
    assert r.status_code == 200 and r.json() == {"status": "ok", "database": "ok"}


def test_register_login_logout_flow(api_factory, db):
    a = api_factory().register("Alice.W", "愛麗絲", password="s3cret-pass")
    assert a.user["username"] == "alice.w"  # normalized
    assert "password" not in str(a.user) and "hash" not in str(a.user)
    assert a.get("/api/auth/me").json()["display_name"] == "愛麗絲"

    # Session token is stored hashed, never in plaintext.
    token = a.c.cookies.get("fh_session")
    assert token and not db.scalar(select(UserSession).where(UserSession.token_hash == token))
    assert db.scalar(select(User.password_hash).where(User.username == "alice.w")).startswith("$argon2id$")

    assert a.post("/api/auth/logout").status_code == 204
    assert a.get("/api/auth/me").status_code == 401

    # Old token is revoked server-side even if replayed.
    replay = TestClient(app)
    replay.cookies.set("fh_session", token)
    assert replay.get("/api/auth/me").status_code == 401

    assert a.post("/api/auth/login", json={"username": "ALICE.W", "password": "s3cret-pass"}).status_code == 200
    assert a.get("/api/auth/me").status_code == 200


def test_duplicate_username_conflict(api_factory):
    api_factory().register("same")
    b = api_factory()
    r = b.post("/api/auth/register", json={"username": "SAME", "password": "abcdefgh1", "display_name": "x"})
    assert r.status_code == 409


def test_register_validation(api_factory):
    a = api_factory()
    bad = [
        {"username": "ab", "password": "abcdefgh1", "display_name": "x"},
        {"username": "has space", "password": "abcdefgh1", "display_name": "x"},
        {"username": "okname", "password": "short", "display_name": "x"},
        {"username": "okname", "password": "abcdefgh1", "display_name": ""},
        {"username": "okname", "password": "abcdefgh1", "display_name": "x", "role": "admin"},
    ]
    for body in bad:
        r = a.post("/api/auth/register", json=body)
        assert r.status_code == 422, body


def test_validation_error_does_not_echo_password(api_factory):
    a = api_factory()
    r = a.post("/api/auth/register", json={"username": "ab", "password": "TOPSECRETVALUE", "display_name": "x"})
    assert r.status_code == 422 and "TOPSECRETVALUE" not in r.text


def test_generic_login_error(api_factory):
    api_factory().register("bob", password="right-password")
    a = api_factory()
    r1 = a.post("/api/auth/login", json={"username": "bob", "password": "wrong-password"})
    r2 = a.post("/api/auth/login", json={"username": "nobody", "password": "wrong-password"})
    assert r1.status_code == r2.status_code == 401
    assert r1.json()["detail"] == r2.json()["detail"]


def test_login_rate_limit(api_factory):
    api_factory().register("carol", password="right-password")
    a = api_factory()
    for _ in range(10):
        assert a.post("/api/auth/login", json={"username": "carol", "password": "nope-nope"}).status_code == 401
    r = a.post("/api/auth/login", json={"username": "carol", "password": "right-password"})
    assert r.status_code == 429


def test_csrf_required_for_state_changes(api_factory):
    a = api_factory().register()
    # missing header
    r = a.c.post("/api/families", json={"name": "x"})
    assert r.status_code == 403 and r.json()["code"] == "csrf_failed"
    # wrong header
    r = a.c.post("/api/families", json={"name": "x"}, headers={"X-CSRF-Token": "forged" * 8})
    assert r.status_code == 403
    # foreign origin even with a valid token
    r = a.post("/api/families", json={"name": "x"}, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    r = a.post("/api/families", json={"name": "x"}, headers={"Sec-Fetch-Site": "cross-site"})
    assert r.status_code == 403
    # allowed origin
    r = a.post("/api/families", json={"name": "x"}, headers={"Origin": "http://testserver"})
    assert r.status_code == 201


def test_login_requires_csrf():
    c = TestClient(app)
    r = c.post("/api/auth/login", json={"username": "x", "password": "y"})
    assert r.status_code == 403


def test_unauthenticated_requests_rejected():
    c = TestClient(app)
    for url in ("/api/auth/me", "/api/families", "/api/families/00000000-0000-0000-0000-000000000000/notes"):
        assert c.get(url).status_code == 401


def test_update_display_name(api_factory):
    a = api_factory().register()
    r = a.patch("/api/auth/me", json={"display_name": "  新名字  "})
    assert r.status_code == 200 and r.json()["display_name"] == "新名字"
    assert a.patch("/api/auth/me", json={"display_name": ""}).status_code == 422


def test_cookie_flags(api_factory):
    a = api_factory()
    r = a.post("/api/auth/register", json={"username": "flags", "password": "abcdefgh1", "display_name": "x"})
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie
