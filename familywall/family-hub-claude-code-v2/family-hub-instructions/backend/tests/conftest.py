"""Test fixtures. Tests run ONLY against the separate test database from compose.test.yaml."""

import itertools
import os
import uuid
from collections.abc import Iterator
from datetime import date

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core import clock
from app.core.db import get_engine, get_sessionmaker
from app.core.ratelimit import login_limiter
from app.core.registration_config import RegistrationConfig, set_registration_config_override
from app.services import email as email_svc
from app.main import app

assert os.environ.get("DB_NAME", "").endswith("_test"), "refusing to run tests against a non-test database"

TABLES = (
    "notifications, bank_interest_settlements, bank_transaction_requests, "
    "family_member_locations, family_location_shares, "
    "ai_requests, ai_budget_windows, ai_entitlements, system_feature_flags, "
    "email_verifications, registration_grants, registration_challenges, registration_flows, "
    "bank_transactions, bank_interest_rates, bank_accounts, banks, notes, family_modules, "
    "family_invitations, family_members, families, sessions, users"
)
_counter = itertools.count(1)


@pytest.fixture(scope="session", autouse=True)
def _migrate() -> None:
    cfg = Config(os.path.join(os.path.dirname(__file__), "..", "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(os.path.dirname(__file__), "..", "alembic"))
    command.upgrade(cfg, "head")


@pytest.fixture(autouse=True)
def _clean_db() -> Iterator[None]:
    with get_engine().begin() as conn:
        conn.execute(text(f"TRUNCATE {TABLES} RESTART IDENTITY CASCADE"))
    login_limiter.clear()
    email_svc.OUTBOX.clear()
    yield


@pytest.fixture(autouse=True)
def _no_registration_modules():
    """Default for the MVP test-suite: registration without security modules (legacy one-step body).
    Registration-security tests switch modules on with the `reg_config` fixture."""
    set_registration_config_override(RegistrationConfig(enabled=True, security_modules=[]))
    yield
    set_registration_config_override(None)


@pytest.fixture
def reg_config():
    def _set(modules=("canvas_game", "email_verification"), games=None, enabled=True, **game_opts):
        data = {"enabled": enabled, "security_modules": list(modules)}
        if "canvas_game" in modules or games:
            data["canvas_game"] = {"games": list(games or ["number_sequence"]), **game_opts}
        if "email_verification" in modules:
            data["email_verification"] = {"expiry_seconds": 600}
        cfg = RegistrationConfig.model_validate(data)
        set_registration_config_override(cfg)
        return cfg

    return _set


@pytest.fixture
def clock_offset(monkeypatch):
    """Move server time forward: clock_offset(seconds). Returns the current offset setter."""
    from datetime import timedelta

    real = clock.utcnow
    state = {"s": 0.0}
    monkeypatch.setattr(clock, "utcnow", lambda: real() + timedelta(seconds=state["s"]))

    def _advance(seconds: float) -> None:
        state["s"] += seconds

    return _advance


@pytest.fixture
def db():
    s = get_sessionmaker()()
    try:
        yield s
        s.commit()
    finally:
        s.close()


@pytest.fixture
def freeze_today(monkeypatch):
    def _set(d: date) -> None:
        monkeypatch.setattr(clock, "today", lambda: d)

    return _set


class Api:
    """A browser-like client: own cookie jar, CSRF header added on unsafe methods."""

    def __init__(self) -> None:
        self.c = TestClient(app)
        self.csrf = self.c.get("/api/auth/csrf").json()["csrf_token"]
        self.user: dict | None = None

    def _h(self, headers: dict | None) -> dict:
        return {"X-CSRF-Token": self.csrf, **(headers or {})}

    def get(self, url: str, **kw):
        return self.c.get(url, **kw)

    def post(self, url: str, json=None, headers=None, **kw):
        return self.c.post(url, json=json, headers=self._h(headers), **kw)

    def patch(self, url: str, json=None, headers=None, **kw):
        return self.c.patch(url, json=json, headers=self._h(headers), **kw)

    def delete(self, url: str, headers=None, **kw):
        return self.c.delete(url, headers=self._h(headers), **kw)

    # convenience -------------------------------------------------------
    def register(self, username: str | None = None, display_name: str | None = None, password: str = "correct horse 1"):
        username = username or f"user{next(_counter)}"
        r = self.post(
            "/api/auth/register",
            json={"username": username, "password": password, "display_name": display_name or username},
        )
        assert r.status_code == 201, r.text
        self.user = r.json()
        return self

    @property
    def id(self) -> str:
        assert self.user
        return self.user["id"]

    def create_family(self, name: str = "我的家") -> dict:
        r = self.post("/api/families", json={"name": name})
        assert r.status_code == 201, r.text
        return r.json()

    def invite(self, fid: str) -> str:
        r = self.post(f"/api/families/{fid}/invitations")
        assert r.status_code == 201, r.text
        return r.json()["token"]

    def join(self, token: str) -> dict:
        r = self.post("/api/families/join", json={"token": token})
        assert r.status_code == 200, r.text
        return r.json()


@pytest.fixture
def api_factory():
    return lambda: Api()


@pytest.fixture
def family_pair(api_factory):
    """admin (creator) + member in one family."""
    admin = api_factory().register("alice", "Alice")
    member = api_factory().register("bob", "Bob")
    fam = admin.create_family("陳家")
    member.join(admin.invite(fam["id"]))
    return admin, member, fam["id"]


def new_key() -> str:
    return uuid.uuid4().hex
