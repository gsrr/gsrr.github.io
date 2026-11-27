"""Enhancement Phase 4: AI gateway foundation, exercised ONLY with the mock provider."""

import threading
import time
import uuid
from decimal import Decimal

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from app.ai.config import AISettings
from app.ai.gateway import AIGateway, cost, set_kill_switch
from app.ai.provider import LLMRequest, LLMResponse, MockLLMProvider, ProviderError, ProviderTimeout, Usage
from app.ai.schemas import NoteParseResult
from app.core.db import get_sessionmaker
from app.core.errors import AppError
from app.main import app
from app.models import AIBudgetWindow, AIEntitlement, AIRequest

PRICES = {"input_price_twd_per_mtok": Decimal("30"), "output_price_twd_per_mtok": Decimal("120")}
MAX_COST = Decimal("0.0540")  # (1000*30 + 200*120) / 1e6
REQ = LLMRequest(system="parse", user_text="明天下午三點接小孩", max_output_tokens=200)


def settings(**kw) -> AISettings:
    base = {"enabled": True, **PRICES, "user_per_minute": 100, "user_daily_limit": 100, "family_daily_limit": 100}
    return AISettings(**{**base, **kw})


@pytest.fixture
def users(api_factory, db):
    """Two entitled users in one family."""
    a = api_factory().register("ai_alice")
    b = api_factory().register("ai_bob")
    fid = a.create_family()["id"]
    b.join(a.invite(fid))
    for u in (a, b):
        db.add(AIEntitlement(user_id=uuid.UUID(u.id), enabled=True))
    db.commit()
    return uuid.UUID(a.id), uuid.UUID(b.id), uuid.UUID(fid)


def code_of(fn) -> str:
    with pytest.raises(AppError) as e:
        fn()
    return e.value.code


def windows(db) -> dict[str, AIBudgetWindow]:
    db.expire_all()
    return {w.scope: w for w in db.scalars(select(AIBudgetWindow))}


def rows(db) -> list[AIRequest]:
    db.expire_all()
    return list(db.scalars(select(AIRequest).order_by(AIRequest.created_at, AIRequest.attempt)))


def key() -> str:
    return uuid.uuid4().hex


# ---------------------------------------------------------------- switches and preconditions

def test_disabled_by_default(users):
    uid, _, fid = users
    mock = MockLLMProvider()
    assert AISettings().enabled is False
    assert code_of(lambda: AIGateway(mock, AISettings(**PRICES)).run(uid, fid, key(), REQ)) == "ai_disabled"
    assert mock.calls == []


def test_no_ai_endpoint_or_external_provider_is_exposed():
    paths = [getattr(r, "path", "") for r in app.routes]
    assert not [p for p in paths if "ai" in p.split("/")]
    assert AISettings().provider == "mock"


def test_emergency_kill_switch_env_and_runtime(users, db, family_pair):
    uid, _, fid = users
    mock = MockLLMProvider()
    assert code_of(lambda: AIGateway(mock, settings(kill_switch=True)).run(uid, fid, key(), REQ)) == "ai_emergency_stop"
    set_kill_switch(db, True)
    db.commit()
    gw = AIGateway(mock, settings())
    assert code_of(lambda: gw.run(uid, fid, key(), REQ)) == "ai_emergency_stop"
    assert mock.calls == []
    # manual features keep working while AI is stopped
    admin, _, nfid = family_pair
    assert admin.post(f"/api/families/{nfid}/notes", json={"title": "手動新增"}).status_code == 201
    set_kill_switch(db, False)
    db.commit()
    assert gw.run(uid, fid, key(), REQ).status == "succeeded"


def test_unknown_pricing_is_refused(users):
    uid, _, fid = users
    assert code_of(lambda: AIGateway(MockLLMProvider(), AISettings(enabled=True)).run(uid, fid, key(), REQ)) == "ai_pricing_unknown"


def test_requires_entitlement(api_factory):
    stranger = uuid.UUID(api_factory().register("noai").id)
    assert code_of(lambda: AIGateway(MockLLMProvider(), settings()).run(stranger, None, key(), REQ)) == "ai_not_entitled"


def test_input_and_output_caps(users):
    uid, _, fid = users
    gw = AIGateway(MockLLMProvider(), settings(max_input_tokens=20))
    long = LLMRequest(system="", user_text="字" * 11, max_output_tokens=10)  # 22 weighted units
    assert code_of(lambda: gw.run(uid, fid, key(), long)) == "ai_input_too_large"
    assert code_of(lambda: gw.run(uid, fid, key(), LLMRequest("", "x", 500))) == "ai_output_too_large"


# ---------------------------------------------------------------- reservation and settlement

def test_fixed_precision_cost_rounds_up():
    s = settings()
    assert cost(s, 1000, 200) == MAX_COST
    assert cost(s, 1, 0) == Decimal("0.0001")  # 0.00003 rounded UP, never down
    assert cost(s, 0, 0) == Decimal("0.0000")


def test_success_books_actual_cost_and_releases_reservation(users, db):
    uid, _, fid = users
    mock = MockLLMProvider([LLMResponse("{}", Usage(500, 100))])
    res = AIGateway(mock, settings()).run(uid, fid, key(), REQ)
    assert res.status == "succeeded" and res.response is not None
    w = windows(db)
    assert w["day"].reserved_twd == 0 and w["day"].spent_twd == Decimal("0.0270")
    assert w["month"].spent_twd == Decimal("0.0270")
    (r,) = rows(db)
    assert (r.status, r.reserved_twd, r.actual_twd, r.input_tokens) == ("succeeded", MAX_COST, Decimal("0.0270"), 500)


def test_idempotent_retry_does_not_call_provider_twice(users):
    uid, _, fid = users
    mock = MockLLMProvider()
    gw = AIGateway(mock, settings())
    k = key()
    first = gw.run(uid, fid, k, REQ)
    again = gw.run(uid, fid, k, REQ)
    assert again.status == "duplicate" and again.request_id == first.request_id
    assert len(mock.calls) == 1


def test_per_minute_and_daily_user_limits(users, clock_offset, db):
    uid, _, fid = users
    gw = AIGateway(MockLLMProvider(), settings(user_per_minute=3, user_daily_limit=5))
    for _ in range(3):
        gw.run(uid, fid, key(), REQ)
    assert code_of(lambda: gw.run(uid, fid, key(), REQ)) == "ai_rate_limited"
    clock_offset(61)
    gw.run(uid, fid, key(), REQ)
    gw.run(uid, fid, key(), REQ)
    clock_offset(61)
    assert code_of(lambda: gw.run(uid, fid, key(), REQ)) == "ai_quota_exhausted"
    # per-user override
    ent = db.get(AIEntitlement, uid)
    ent.daily_limit = 50
    db.commit()
    assert gw.run(uid, fid, key(), REQ).status == "succeeded"


def test_family_daily_limit(users):
    a, b, fid = users
    gw = AIGateway(MockLLMProvider(), settings(family_daily_limit=2))
    gw.run(a, fid, key(), REQ)
    gw.run(b, fid, key(), REQ)
    assert code_of(lambda: gw.run(a, fid, key(), REQ)) == "ai_family_quota_exhausted"
    assert gw.run(a, None, key(), REQ).status == "succeeded"  # not attributed to that family


@pytest.mark.parametrize(("daily", "monthly"), [(Decimal("0.11"), Decimal("150")), (Decimal("10"), Decimal("0.11"))])
def test_daily_and_monthly_budget_exhaustion(users, db, daily, monthly):
    uid, _, fid = users
    # usage equal to the maximum keeps spending at the reservation size
    mock = MockLLMProvider([LLMResponse("{}", Usage(1000, 200)) for _ in range(5)])
    gw = AIGateway(mock, settings(daily_budget_twd=daily, monthly_budget_twd=monthly))
    gw.run(uid, fid, key(), REQ)
    gw.run(uid, fid, key(), REQ)  # 0.108 spent; another 0.054 would exceed 0.11
    assert code_of(lambda: gw.run(uid, fid, key(), REQ)) == "ai_budget_exhausted"
    assert len(mock.calls) == 2


def test_timeout_keeps_reservation_and_retry_re_reserves(users, db):
    uid, _, fid = users
    mock = MockLLMProvider([ProviderTimeout(), LLMResponse("{}", Usage(100, 10))])
    res = AIGateway(mock, settings(max_retries=1)).run(uid, fid, key(), REQ)
    assert res.status == "succeeded" and len(mock.calls) == 2
    first, second = rows(db)
    assert (first.status, first.attempt, second.status, second.attempt) == ("unknown_usage", 1, "succeeded", 2)
    assert windows(db)["day"].reserved_twd == MAX_COST  # the timed-out attempt is NOT released


def test_repeated_timeouts_fail_and_can_be_reconciled(users, db):
    uid, _, fid = users
    mock = MockLLMProvider([ProviderTimeout(), ProviderTimeout(), ProviderTimeout()])
    gw = AIGateway(mock, settings(max_retries=1))
    assert code_of(lambda: gw.run(uid, fid, key(), REQ)) == "ai_timeout"
    assert len(mock.calls) == 2  # one retry only
    assert windows(db)["day"].reserved_twd == 2 * MAX_COST
    r1 = rows(db)[0]
    gw.reconcile(r1.id, Decimal("0.01"))
    w = windows(db)["day"]
    assert (w.reserved_twd, w.spent_twd) == (MAX_COST, Decimal("0.0100"))
    assert code_of(lambda: gw.reconcile(r1.id, Decimal("0.01"))) == "ai_not_reconcilable"


def test_missing_usage_keeps_reservation(users, db):
    uid, _, fid = users
    AIGateway(MockLLMProvider([LLMResponse("{}", None)]), settings()).run(uid, fid, key(), REQ)
    (r,) = rows(db)
    assert r.status == "unknown_usage" and windows(db)["day"].reserved_twd == MAX_COST


def test_provider_errors(users, db):
    uid, _, fid = users
    gw = AIGateway(MockLLMProvider([ProviderError("rejected", billable=False)]), settings())
    assert code_of(lambda: gw.run(uid, fid, key(), REQ)) == "ai_provider_error"
    assert rows(db)[0].status == "failed" and windows(db)["day"].reserved_twd == 0
    gw = AIGateway(MockLLMProvider([ProviderError("server_5xx", billable=True)]), settings())
    assert code_of(lambda: gw.run(uid, fid, key(), REQ)) == "ai_provider_error"
    assert rows(db)[-1].status == "unknown_usage" and windows(db)["day"].reserved_twd == MAX_COST


def test_failed_key_is_not_resent(users):
    uid, _, fid = users
    mock = MockLLMProvider([ProviderError("rejected", billable=False)])
    gw = AIGateway(mock, settings())
    k = key()
    code_of(lambda: gw.run(uid, fid, k, REQ))
    assert code_of(lambda: gw.run(uid, fid, k, REQ)) == "ai_failed"
    assert len(mock.calls) == 1


# ---------------------------------------------------------------- concurrency

class BlockingProvider(MockLLMProvider):
    def __init__(self):
        super().__init__()
        self.release = threading.Event()
        self.entered = threading.Semaphore(0)

    def complete(self, request, timeout_seconds):
        self.calls.append(request)
        self.entered.release()
        self.release.wait(10)
        return LLMResponse("{}", Usage(1000, 200))


def _wait_for(cond, timeout=10.0):
    end = time.time() + timeout
    while not cond():
        assert time.time() < end, "timed out"
        time.sleep(0.02)


def _parallel(n, fn):
    codes: list[str] = []
    lock = threading.Lock()

    def worker(i):
        try:
            fn(i)
            out = "ok"
        except AppError as e:
            out = e.code
        with lock:
            codes.append(out)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    return threads, codes


def test_global_concurrency_limit(users):
    uid, _, fid = users
    prov = BlockingProvider()
    gw = AIGateway(prov, settings(global_concurrency=2))
    threads, codes = _parallel(6, lambda i: gw.run(uid, fid, key(), REQ))
    assert prov.entered.acquire(timeout=10) and prov.entered.acquire(timeout=10)
    _wait_for(lambda: len(codes) == 4)  # the others are refused while two are in flight
    prov.release.set()
    for t in threads:
        t.join()
    assert sorted(codes) == ["ai_busy"] * 4 + ["ok"] * 2
    assert len(prov.calls) == 2


def test_concurrent_reservations_never_exceed_budget(users, db):
    uid, _, fid = users
    prov = BlockingProvider()
    gw = AIGateway(prov, settings(global_concurrency=50, daily_budget_twd=Decimal("0.2")))
    threads, codes = _parallel(8, lambda i: gw.run(uid, fid, key(), REQ))
    for _ in range(3):
        assert prov.entered.acquire(timeout=10)
    _wait_for(lambda: len(codes) == 5)
    w = windows(db)["day"]
    assert w.reserved_twd <= Decimal("0.2")
    prov.release.set()
    for t in threads:
        t.join()
    assert sorted(codes) == ["ai_budget_exhausted"] * 5 + ["ok"] * 3
    w = windows(db)["day"]
    assert w.spent_twd == 3 * MAX_COST and w.reserved_twd == 0


def test_concurrent_same_key_calls_provider_once(users):
    uid, _, fid = users
    prov = BlockingProvider()
    gw = AIGateway(prov, settings())
    k = key()
    threads, codes = _parallel(4, lambda i: gw.run(uid, fid, k, REQ))
    assert prov.entered.acquire(timeout=10)
    prov.release.set()
    for t in threads:
        t.join()
    assert len(prov.calls) == 1
    assert codes.count("ok") >= 1 and set(codes) <= {"ok", "ai_in_progress"}


# ---------------------------------------------------------------- future schema

def test_parse_result_schema_reuses_note_rules():
    ok = NoteParseResult(title="接小孩", content="三點", category="family", event_date="2030-01-02",
                         period_enabled=True, period_type="weekly")
    assert ok.category == "family"
    for bad in (
        {"title": "字" * 21},  # 42 weighted units
        {"title": "x", "content": "y" * 201},
        {"title": "x", "category": "unknown"},
        {"title": "x", "period_enabled": True},  # no date / type
        {"title": "x", "period_type": "weekly"},
        {"title": "x", "shared": True},  # sharing is never decided by AI
    ):
        with pytest.raises(ValidationError):
            NoteParseResult(**bad)


def test_session_factory_is_used(users):
    """The gateway works with an explicit session factory (dependency injection for tests/workers)."""
    uid, _, fid = users
    assert AIGateway(MockLLMProvider(), settings(), session_factory=get_sessionmaker()).run(uid, fid, key(), REQ).status == "succeeded"


def test_operator_cli(api_factory, db, capsys):
    from app.ai import cli
    from app.ai.gateway import kill_switch_active

    api_factory().register("cli_user")
    assert cli.main(["entitle", "cli_user", "--daily-limit", "4"]) == 0
    db.expire_all()
    ent = db.scalars(select(AIEntitlement)).one()
    assert ent.enabled and ent.daily_limit == 4
    assert cli.main(["entitle", "cli_user", "--revoke"]) == 0
    assert cli.main(["entitle", "nobody"]) == 1
    assert cli.main(["kill-switch", "on"]) == 0
    db.expire_all()
    assert kill_switch_active(db)
    assert cli.main(["kill-switch", "off"]) == 0
    assert cli.main(["status"]) == 0
    assert '"kill_switch": false' in capsys.readouterr().out
