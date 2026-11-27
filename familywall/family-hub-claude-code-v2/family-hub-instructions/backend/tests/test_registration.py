"""Enhancement Phase 3: registration with Canvas Game + Email Verification (API level)."""

import re
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.registration_config import RegistrationConfigError, parse_registration_config
from app.main import app
from app.models import RegistrationFlow, User
from app.services import email as email_svc
from app.services import registration as reg_svc
from tests.conftest import Api
from tests.game_solver import as_events, solve

PW = "correct horse 1"
COMBOS = [(), ("canvas_game",), ("email_verification",), ("canvas_game", "email_verification")]


# ---------------------------------------------------------------- helpers

def start(api: Api, username="newbie", email="kid@example.com", **extra):
    body = {"username": username, "password": PW, "display_name": "新成員", "email": email, **extra}
    return api.post("/api/auth/registration/start", json=body)


def flow_token(api: Api, **kw) -> str:
    r = start(api, **kw)
    assert r.status_code == 201, r.text
    return r.json()["flow_token"]


def challenge(api: Api, token: str, accessible=False):
    return api.post("/api/auth/challenges", json={"flow_token": token, "accessible": accessible})


def verify(api: Api, token: str, ch_id: str, events):
    return api.post(f"/api/auth/challenges/{ch_id}/verify", json={"flow_token": token, "events": events})


def play(api: Api, token: str, advance) -> dict:
    ch = challenge(api, token).json()
    advance(30)  # the player took 30 s
    r = verify(api, token, ch["id"], as_events(solve(ch["game"], ch["params"])))
    assert r.status_code == 200, r.text
    return r.json()


def last_code() -> str:
    return re.search(r"\b(\d{6})\b", email_svc.OUTBOX[-1]["body"]).group(1)


def send(api: Api, token: str, grant=None):
    return api.post("/api/auth/email/send", json={"flow_token": token, "game_grant": grant})


def verify_email(api: Api, token: str, code: str):
    return api.post("/api/auth/email/verify", json={"flow_token": token, "code": code})


def complete(api: Api, token: str, **grants):
    return api.post("/api/auth/register", json={"flow_token": token, "grants": grants})


def run_full_flow(api: Api, modules, advance, username="newbie", email="kid@example.com"):
    token = flow_token(api, username=username, email=email)
    grants = {}
    if "canvas_game" in modules:
        grants["canvas_game"] = play(api, token, advance)["grant"]
    if "email_verification" in modules:
        assert send(api, token, grants.get("canvas_game")).status_code == 200
        r = verify_email(api, token, last_code())
        assert r.status_code == 200, r.text
        grants["email_verification"] = r.json()["grant"]
    return token, grants


# ---------------------------------------------------------------- configuration

def test_shipped_yaml_matches_spec():
    text = (Path(__file__).parents[1] / "config" / "registration.yaml").read_text(encoding="utf-8")
    c = parse_registration_config(text)
    assert c.enabled and c.security_modules == ["canvas_game", "email_verification"]
    g = c.canvas_game
    assert g.selection_mode == "random" and g.required_games == 1
    assert (g.challenge_expiry, g.max_attempts) == (60, 5)
    assert g.games == ["moving_ball", "whack_a_mole", "number_sequence", "shape_matching", "odd_one_out", "bubble_pop"]
    assert c.email_verification.expiry_seconds == 600


@pytest.mark.parametrize(
    "yaml_text",
    [
        "registration: {enabled: true, security_modules: [turnstile]}",  # unknown module
        "registration: {enabled: true, security_modules: [ip_rate_limit]}",  # excluded module
        "registration: {security_modules: [canvas_game], canvas_game: {games: [chess]}}",  # unknown game
        "registration: {security_modules: [canvas_game], canvas_game: {games: []}}",  # empty game list
        "registration: {security_modules: [canvas_game]}",  # enabled without section
        "registration: {security_modules: [email_verification]}",
        "registration: {security_modules: [canvas_game, canvas_game], canvas_game: {games: [bubble_pop]}}",
        "registration: {security_modules: [canvas_game], canvas_game: {games: [bubble_pop, bubble_pop]}}",
        "registration: {security_modules: [canvas_game], canvas_game: {games: [bubble_pop], selection_mode: fixed}}",
        "registration: {security_modules: [], invite_code: {}}",  # unknown key
        "registration: {security_modules: [canvas_game], canvas_game: {games: [bubble_pop], max_attempts: 0}}",
        "registration: [",  # not YAML
        "other: {}",
    ],
)
def test_invalid_configuration_rejected(yaml_text):
    with pytest.raises(RegistrationConfigError):
        parse_registration_config(yaml_text)


def test_public_config_endpoint(api_factory, reg_config):
    reg_config(("canvas_game",), games=["bubble_pop"])
    r = api_factory().get("/api/auth/registration/config").json()
    assert r["security_modules"] == ["canvas_game"] and r["games_required"] == 1
    assert r["email_delivery_configured"] is True  # memory backend in the test stack


# ---------------------------------------------------------------- module combinations

@pytest.mark.parametrize("modules", COMBOS)
def test_each_module_combination(api_factory, reg_config, clock_offset, db, modules):
    reg_config(modules, games=["number_sequence", "odd_one_out", "moving_ball", "bubble_pop"])
    api = api_factory()
    assert api.get("/api/auth/registration/config").json()["security_modules"] == list(modules)
    token, grants = run_full_flow(api, modules, clock_offset)
    # no session before the account is created
    assert "fh_session" not in api.c.cookies and api.get("/api/auth/me").status_code == 401
    r = complete(api, token, **grants)
    assert r.status_code == 201, r.text
    assert api.get("/api/auth/me").json()["username"] == "newbie"
    user = db.scalar(select(User).where(User.username == "newbie"))
    assert user.email == "kid@example.com"
    assert (user.email_verified_at is not None) == ("email_verification" in modules)
    flow = db.scalar(select(RegistrationFlow))
    assert flow.completed_at is not None and flow.password_hash == ""


@pytest.mark.parametrize("modules", COMBOS[1:])
def test_missing_grant_blocks_account_creation(api_factory, reg_config, clock_offset, modules):
    reg_config(modules)
    api = api_factory()
    token, grants = run_full_flow(api, modules, clock_offset)
    for m in modules:
        partial = {k: v for k, v in grants.items() if k != m}
        r = complete(api, token, **partial)
        assert r.status_code == 403 and r.json()["code"] == "verification_required"
    assert complete(api, token, **grants).status_code == 201


def test_direct_register_api_blocked_when_modules_enabled(api_factory, reg_config):
    reg_config(("canvas_game",))
    api = api_factory()
    r = api.post("/api/auth/register", json={"username": "bot", "password": PW, "display_name": "bot"})
    assert r.status_code == 403 and r.json()["code"] == "verification_required"
    assert api.get("/api/auth/me").status_code == 401


def test_direct_register_still_works_without_modules(api_factory):
    assert api_factory().register("legacy").user["username"] == "legacy"


def test_registration_disabled(api_factory, reg_config):
    reg_config((), enabled=False)
    api = api_factory()
    assert start(api).status_code == 403
    r = api.post("/api/auth/register", json={"username": "x1x", "password": PW, "display_name": "x"})
    assert r.status_code == 403 and r.json()["code"] == "registration_disabled"


def test_basic_validation_cannot_be_disabled(api_factory, reg_config):
    reg_config(())
    api = api_factory()
    api.register("taken")
    assert start(api, username="taken").status_code == 409
    assert start(api, username="a b").status_code == 422
    assert api.post("/api/auth/registration/start", json={"username": "okname", "password": "short", "display_name": "x"}).status_code == 422
    reg_config(("email_verification",))
    assert start(api, username="okname", email=None).json()["code"] == "email_required"
    assert start(api, username="okname", email="not-an-email").status_code == 422


def test_existing_accounts_keep_working(api_factory, reg_config):
    old = api_factory().register("oldtimer", password=PW)  # created before modules were switched on
    reg_config()
    fresh = api_factory()
    assert fresh.post("/api/auth/login", json={"username": "oldtimer", "password": PW}).status_code == 200
    assert old.get("/api/auth/me").status_code == 200


# ---------------------------------------------------------------- canvas game verification

def test_forged_score_and_garbage_rejected(api_factory, reg_config, clock_offset):
    reg_config(("canvas_game",), games=["number_sequence"], max_attempts=3)
    api = api_factory()
    token = flow_token(api)
    ch = challenge(api, token).json()
    assert ch["game"] == "number_sequence" and ch["attempts_left"] == 3
    clock_offset(30)
    # a client-reported score is not part of the protocol
    r = api.post(f"/api/auth/challenges/{ch['id']}/verify", json={"flow_token": token, "score": 999, "passed": True})
    assert r.status_code == 422
    r = verify(api, token, ch["id"], [{"t": 2000, "x": 1, "y": 1}])
    assert r.status_code == 422 and r.json()["code"] == "challenge_failed" and r.json()["attempts_left"] == 2
    verify(api, token, ch["id"], [{"t": 2000, "x": 1, "y": 1}])
    r = verify(api, token, ch["id"], [{"t": 2000, "x": 1, "y": 1}])
    assert r.json()["code"] == "challenge_exhausted"
    # even a correct solution is refused after the attempts are used up
    r = verify(api, token, ch["id"], as_events(solve(ch["game"], ch["params"])))
    assert r.status_code == 409
    # a new challenge can be requested and passed
    assert play(api, token, clock_offset)["grant"]


def test_machine_speed_rejected(api_factory, reg_config, clock_offset):
    reg_config(("canvas_game",), games=["odd_one_out"])
    api = api_factory()
    token = flow_token(api)
    ch = challenge(api, token).json()
    clock_offset(30)
    events = as_events(solve(ch["game"], ch["params"], start=100, step=10))
    assert verify(api, token, ch["id"], events).json()["code"] == "challenge_failed"


def test_timeline_longer_than_server_time_rejected(api_factory, reg_config):
    """Pre-computed answers submitted instantly claim more time than the server has seen."""
    reg_config(("canvas_game",), games=["number_sequence"])
    api = api_factory()
    token = flow_token(api)
    ch = challenge(api, token).json()
    events = as_events(solve(ch["game"], ch["params"], start=600, step=500))  # claims ~4.6 s, 0 s elapsed
    assert verify(api, token, ch["id"], events).json()["code"] == "challenge_failed"


def test_challenge_replay_and_expiry(api_factory, reg_config, clock_offset):
    reg_config(("canvas_game",), games=["shape_matching"], required_games=2)
    api = api_factory()
    token = flow_token(api)
    ch = challenge(api, token).json()
    clock_offset(20)
    events = as_events(solve(ch["game"], ch["params"]))
    r1 = verify(api, token, ch["id"], events)
    assert r1.status_code == 200 and r1.json()["grant"] is None and r1.json()["games_passed"] == 1
    assert verify(api, token, ch["id"], events).status_code == 409  # replay of a consumed challenge
    ch2 = challenge(api, token).json()
    clock_offset(61)  # challenge_expiry is 60 s
    r = verify(api, token, ch2["id"], as_events(solve(ch2["game"], ch2["params"])))
    assert r.json()["code"] == "challenge_expired"
    assert play(api, token, clock_offset)["grant"]  # second game passed -> grant issued


def test_new_challenge_invalidates_unfinished_one(api_factory, reg_config, clock_offset):
    reg_config(("canvas_game",))
    api = api_factory()
    token = flow_token(api)
    old = challenge(api, token).json()
    challenge(api, token)
    clock_offset(20)
    assert verify(api, token, old["id"], as_events(solve(old["game"], old["params"]))).status_code == 409


def test_challenge_bound_to_its_flow(api_factory, reg_config, clock_offset):
    reg_config(("canvas_game",))
    a, b = api_factory(), api_factory()
    ta, tb = flow_token(a, username="usera"), flow_token(b, username="userb")
    ch = challenge(a, ta).json()
    clock_offset(20)
    assert verify(b, tb, ch["id"], as_events(solve(ch["game"], ch["params"]))).status_code == 404
    # grants are bound to the flow too
    grant_b = play(b, tb, clock_offset)["grant"]
    assert complete(a, ta, canvas_game=grant_b).status_code == 403


def test_challenge_limit_per_flow(api_factory, reg_config):
    reg_config(("canvas_game",))
    api = api_factory()
    token = flow_token(api)
    for _ in range(reg_svc.MAX_CHALLENGES_PER_FLOW):
        assert challenge(api, token).status_code == 201
    assert challenge(api, token).status_code == 429


def test_random_selection_and_accessible_alternative(api_factory, reg_config):
    reg_config(("canvas_game",), games=["moving_ball", "bubble_pop", "number_sequence", "odd_one_out"])
    api = api_factory()
    token = flow_token(api)
    seen = {challenge(api, token).json()["game"] for _ in range(9)}
    assert seen <= {"moving_ball", "bubble_pop", "number_sequence", "odd_one_out"} and len(seen) >= 2
    token2 = flow_token(api, username="other")
    for _ in range(5):
        assert challenge(api, token2, accessible=True).json()["game"] in {"number_sequence", "odd_one_out"}
    reg_config(("canvas_game",), games=["moving_ball"])
    token3 = flow_token(api, username="third")
    assert challenge(api, token3, accessible=True).json()["code"] == "no_accessible_game"


@pytest.mark.parametrize("game", ["moving_ball", "whack_a_mole", "number_sequence", "shape_matching", "odd_one_out", "bubble_pop"])
def test_each_game_can_be_enabled_alone(api_factory, reg_config, clock_offset, game):
    reg_config(("canvas_game",), games=[game])
    api = api_factory()
    token = flow_token(api)
    res = play(api, token, clock_offset)
    assert res["passed"] and res["grant"]


def test_concurrent_registration_consumes_grants_once(api_factory, reg_config, clock_offset, db):
    reg_config()
    api = api_factory()
    token, grants = run_full_flow(api, ("canvas_game", "email_verification"), clock_offset)
    codes: list[int] = []

    def worker():
        c = Api.__new__(Api)
        c.c = TestClient(app)
        c.c.cookies.update(api.c.cookies)
        c.csrf = api.csrf
        codes.append(complete(c, token, **grants).status_code)

    threads = [threading.Thread(target=worker) for _ in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(codes) == [201] + [422] * 5
    assert len(db.scalars(select(User)).all()) == 1


def test_grants_and_flow_are_single_use(api_factory, reg_config, clock_offset):
    reg_config()
    api = api_factory()
    token, grants = run_full_flow(api, ("canvas_game", "email_verification"), clock_offset)
    assert complete(api, token, **grants).status_code == 201
    other = api_factory()
    assert complete(other, token, **grants).json()["code"] == "flow_invalid"


def test_game_grant_expires(api_factory, reg_config, clock_offset):
    reg_config(("canvas_game",))
    api = api_factory()
    token = flow_token(api)
    grant = play(api, token, clock_offset)["grant"]
    clock_offset(16 * 60)
    assert complete(api, token, canvas_game=grant).status_code == 403


def test_flow_expires_and_is_cleaned_up(api_factory, reg_config, clock_offset, db):
    reg_config(("canvas_game",))
    api = api_factory()
    token = flow_token(api)
    clock_offset(31 * 60)
    assert challenge(api, token).json()["code"] == "flow_invalid"
    flow_token(api, username="later")  # starting a new flow purges expired ones
    assert [f.username for f in db.scalars(select(RegistrationFlow))] == ["later"]


# ---------------------------------------------------------------- email verification

def test_email_requires_game_grant_first(api_factory, reg_config, clock_offset):
    reg_config()
    api = api_factory()
    token = flow_token(api)
    assert send(api, token).json()["code"] == "game_required"
    assert send(api, token, "forged-grant-value-123456").json()["code"] == "game_required"
    assert not email_svc.OUTBOX
    grant = play(api, token, clock_offset)["grant"]
    assert send(api, token, grant).status_code == 200
    assert email_svc.OUTBOX[-1]["to"] == "kid@example.com"


def test_email_code_wrong_expired_and_attempt_limit(api_factory, reg_config, clock_offset):
    reg_config(("email_verification",))
    api = api_factory()
    token = flow_token(api)
    send(api, token)
    code = last_code()
    wrong = f"{(int(code) + 1) % 1_000_000:06d}"
    r = verify_email(api, token, wrong)
    assert r.status_code == 422 and r.json()["detail"] == reg_svc.INVALID_CODE
    for _ in range(4):
        verify_email(api, token, wrong)
    # 5 failures invalidate the code, even the right one no longer works
    assert verify_email(api, token, code).status_code == 422
    clock_offset(31)
    send(api, token)
    clock_offset(601)  # expiry_seconds = 600
    assert verify_email(api, token, last_code()).status_code == 422


def test_resend_invalidates_previous_code(api_factory, reg_config, clock_offset):
    reg_config(("email_verification",))
    api = api_factory()
    token = flow_token(api)
    assert send(api, token).status_code == 200
    first = last_code()
    r = api.post("/api/auth/email/resend", json={"flow_token": token})
    assert r.status_code == 429 and r.json()["code"] == "resend_too_soon"
    clock_offset(31)
    assert api.post("/api/auth/email/resend", json={"flow_token": token}).status_code == 200
    second = last_code()
    if first != second:
        assert verify_email(api, token, first).status_code == 422
    r = verify_email(api, token, second)
    assert r.status_code == 200 and r.json()["grant"]
    assert verify_email(api, token, second).status_code == 422  # single use


def test_send_limit_per_flow(api_factory, reg_config, clock_offset):
    reg_config(("email_verification",))
    api = api_factory()
    token = flow_token(api)
    for _ in range(reg_svc.EMAIL_MAX_SENDS):
        assert send(api, token).status_code == 200
        clock_offset(31)
    assert send(api, token).json()["code"] == "too_many_emails"


def test_code_bound_to_flow(api_factory, reg_config):
    reg_config(("email_verification",))
    a, b = api_factory(), api_factory()
    ta, tb = flow_token(a, username="usera"), flow_token(b, username="userb")
    send(a, ta)
    code_a = last_code()
    send(b, tb)
    if code_a != last_code():  # 1-in-a-million collision
        assert verify_email(b, tb, code_a).status_code == 422


def test_no_account_enumeration_by_email(api_factory, reg_config, clock_offset):
    """An address already used by an account behaves exactly like a new one."""
    reg_config(("email_verification",))
    first = api_factory()
    token, grants = run_full_flow(first, ("email_verification",), clock_offset, username="parent", email="family@example.com")
    assert complete(first, token, **grants).status_code == 201

    used, fresh = api_factory(), api_factory()
    t_used = flow_token(used, username="child1", email="family@example.com")
    t_fresh = flow_token(fresh, username="child2", email="nobody@example.com")
    r_used, r_fresh = send(used, t_used), send(fresh, t_fresh)
    assert r_used.status_code == r_fresh.status_code == 200
    assert set(r_used.json()) == set(r_fresh.json()) and r_used.json()["sent"] is True
    # and the second account with the same address can be completed (address is not unique)
    code_used = re.search(r"\b(\d{6})\b", email_svc.OUTBOX[-2]["body"]).group(1)
    g = verify_email(used, t_used, code_used).json()["grant"]
    assert complete(used, t_used, email_verification=g).status_code == 201


def test_email_unavailable_refuses_to_start(api_factory, reg_config, monkeypatch):
    reg_config(("email_verification",))
    monkeypatch.setattr(reg_svc, "delivery_configured", lambda: False)
    r = start(api_factory())
    assert r.status_code == 503 and r.json()["code"] == "email_unavailable"


def test_codes_and_tokens_are_not_stored_in_plaintext(api_factory, reg_config, db):
    reg_config(("email_verification",))
    api = api_factory()
    token = flow_token(api)
    send(api, token)
    code = last_code()
    from app.models import EmailVerification

    v = db.scalar(select(EmailVerification))
    flow = db.scalar(select(RegistrationFlow))
    assert code not in v.code_hash and flow.token_hash != token
    assert flow.password_hash.startswith("$argon2id$") and PW not in flow.password_hash
