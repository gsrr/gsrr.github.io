"""AI Gateway foundation: every provider call goes through reserve -> call -> settle.

reserve (one PostgreSQL transaction, budget window rows locked FOR UPDATE):
    feature flag + kill switch, known prices, entitlement, per-user daily and per-minute limits,
    per-family daily limit, global concurrency, daily AND monthly budget (spent + reserved + this
    request's maximum possible cost). Then the maximum cost is reserved.
call: outside any transaction, with a timeout.
settle (another transaction, same locks):
    success with usage   -> release the reservation, book the actual cost (rounded up)
    timeout/unknown usage-> keep the full reservation (status unknown_usage) until reconciled
    provider error       -> release only when the provider guarantees it was not billed
Retries (at most AI_MAX_RETRIES) are new attempts: they re-reserve and count toward every limit.
Idempotency: (user, idempotency_key) — a key that already succeeded is never sent again.
Prompt and output text are never stored or logged.
"""

import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_CEILING, Decimal

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.ai.config import AISettings, get_ai_settings
from app.ai.provider import LLMProvider, LLMRequest, LLMResponse, ProviderError, ProviderTimeout
from app.core import clock
from app.core.db import get_sessionmaker
from app.core.errors import AppError
from app.models.ai import AIBudgetWindow, AIEntitlement, AIRequest, SystemFeatureFlag
from app.schemas.text import weighted_len

log = logging.getLogger(__name__)
KILL_SWITCH_FLAG = "ai_kill_switch"
UNIT = Decimal("0.0001")
MTOK = Decimal(1_000_000)


@dataclass(frozen=True)
class GatewayResult:
    request_id: uuid.UUID
    status: str  # succeeded | duplicate
    response: LLMResponse | None = None


def _ai_error(status: int, code: str, msg: str) -> AppError:
    return AppError(status, code, msg)


def ceil_money(v: Decimal) -> Decimal:
    return v.quantize(UNIT, rounding=ROUND_CEILING)


def cost(settings: AISettings, input_tokens: int, output_tokens: int) -> Decimal:
    assert settings.input_price_twd_per_mtok is not None and settings.output_price_twd_per_mtok is not None
    raw = (Decimal(input_tokens) * settings.input_price_twd_per_mtok + Decimal(output_tokens) * settings.output_price_twd_per_mtok) / MTOK
    return ceil_money(raw)


def estimate_input_tokens(request: LLMRequest) -> int:
    """Conservative estimate without a tokenizer: weighted length (ASCII 1, other code points 2)."""
    return weighted_len(request.system) + weighted_len(request.user_text)


def kill_switch_active(db: Session) -> bool:
    flag = db.get(SystemFeatureFlag, KILL_SWITCH_FLAG)
    return bool(flag and flag.enabled)


def set_kill_switch(db: Session, on: bool) -> None:
    db.execute(
        insert(SystemFeatureFlag)
        .values(key=KILL_SWITCH_FLAG, enabled=on)
        .on_conflict_do_update(index_elements=["key"], set_={"enabled": on, "updated_at": func.now()})
    )


def _month_start(d: date) -> date:
    return d.replace(day=1)


class AIGateway:
    def __init__(
        self,
        provider: LLMProvider,
        settings: AISettings | None = None,
        session_factory: Callable[[], Session] | sessionmaker[Session] | None = None,
    ):
        self.provider = provider
        self.s = settings or get_ai_settings()
        self.sessions = session_factory or get_sessionmaker()

    # ------------------------------------------------------------ public

    def run(self, user_id: uuid.UUID, family_id: uuid.UUID | None, idempotency_key: str,
            request: LLMRequest, feature: str = "notes.parse") -> GatewayResult:
        self._preflight(request)
        attempt = self._next_attempt(user_id, idempotency_key)
        if isinstance(attempt, GatewayResult):
            return attempt
        last_error: AppError | None = None
        for n in range(attempt, attempt + self.s.max_retries + 1):
            req_id = self._reserve(user_id, family_id, idempotency_key, n, feature)
            try:
                response = self.provider.complete(request, self.s.timeout_seconds)
            except ProviderTimeout:
                self._settle_unknown(req_id, "timeout")
                last_error = _ai_error(504, "ai_timeout", "AI 服務逾時，請改用手動新增")
                continue
            except ProviderError as e:
                self._settle_error(req_id, e)
                last_error = _ai_error(502, "ai_provider_error", "AI 服務暫時無法使用，請改用手動新增")
                if e.retryable:
                    continue
                raise last_error from None
            if response.usage is None:
                self._settle_unknown(req_id, "usage_unknown")
            else:
                self._settle_success(req_id, response)
            return GatewayResult(request_id=req_id, status="succeeded", response=response)
        assert last_error is not None
        raise last_error

    def reconcile(self, request_id: uuid.UUID, actual_twd: Decimal) -> None:
        """Book the verified cost of an unknown_usage attempt and release its reservation."""
        with self.sessions() as db, db.begin():
            row = db.get(AIRequest, request_id, with_for_update=True)
            if row is None or row.status != "unknown_usage":
                raise _ai_error(409, "ai_not_reconcilable", "此 AI 請求不需核對")
            day, month = self._lock_windows(db, row.created_at.astimezone(clock.local_tz()).date())
            self._move(day, month, release=row.reserved_twd, spend=ceil_money(actual_twd))
            row.status, row.actual_twd, row.settled_at = "reconciled", ceil_money(actual_twd), clock.utcnow()

    # ------------------------------------------------------------ checks

    def _switch_check(self, db: Session) -> None:
        if not self.s.enabled:
            raise _ai_error(503, "ai_disabled", "AI 功能未啟用")
        if self.s.kill_switch or kill_switch_active(db):
            raise _ai_error(503, "ai_emergency_stop", "AI 功能已緊急停用，請改用手動新增")

    def _preflight(self, request: LLMRequest) -> None:
        with self.sessions() as db:
            self._switch_check(db)
        if self.s.input_price_twd_per_mtok is None or self.s.output_price_twd_per_mtok is None:
            raise _ai_error(503, "ai_pricing_unknown", "AI 費率未設定，無法確認額度")
        if estimate_input_tokens(request) > self.s.max_input_tokens:
            raise _ai_error(422, "ai_input_too_large", "輸入文字過長")
        if request.max_output_tokens > self.s.max_output_tokens:
            raise _ai_error(422, "ai_output_too_large", "輸出上限超過設定")

    def _next_attempt(self, user_id: uuid.UUID, key: str) -> int | GatewayResult:
        with self.sessions() as db:
            rows = db.scalars(
                select(AIRequest).where(AIRequest.user_id == user_id, AIRequest.idempotency_key == key)
                .order_by(AIRequest.attempt)
            ).all()
        if not rows:
            return 1
        done = next((r for r in rows if r.status == "succeeded"), None)
        if done is not None:
            return GatewayResult(request_id=done.id, status="duplicate")
        if any(r.status == "reserved" for r in rows):
            raise _ai_error(409, "ai_in_progress", "相同的 AI 請求正在處理中")
        raise _ai_error(409, "ai_failed", "此 AI 請求已失敗，請重新操作")

    # ------------------------------------------------------------ reservation / settlement

    def _lock_windows(self, db: Session, today: date) -> tuple[AIBudgetWindow, AIBudgetWindow]:
        for scope, start, limit in (
            ("day", today, self.s.daily_budget_twd),
            ("month", _month_start(today), self.s.monthly_budget_twd),
        ):
            db.execute(
                insert(AIBudgetWindow)
                .values(id=uuid.uuid4(), scope=scope, period_start=start, limit_twd=limit, reserved_twd=0, spent_twd=0)
                .on_conflict_do_nothing(index_elements=["scope", "period_start"])
            )
        rows = db.scalars(
            select(AIBudgetWindow)
            .where(
                ((AIBudgetWindow.scope == "day") & (AIBudgetWindow.period_start == today))
                | ((AIBudgetWindow.scope == "month") & (AIBudgetWindow.period_start == _month_start(today)))
            )
            .order_by(AIBudgetWindow.scope)  # day, month: consistent lock order
            .with_for_update()
        ).all()
        day = next(r for r in rows if r.scope == "day")
        month = next(r for r in rows if r.scope == "month")
        # configuration changes apply to the current windows
        day.limit_twd, month.limit_twd = self.s.daily_budget_twd, self.s.monthly_budget_twd
        return day, month

    @staticmethod
    def _move(day: AIBudgetWindow, month: AIBudgetWindow, *, release: Decimal = Decimal(0),
              reserve: Decimal = Decimal(0), spend: Decimal = Decimal(0)) -> None:
        for w in (day, month):
            w.reserved_twd = w.reserved_twd - release + reserve
            w.spent_twd = w.spent_twd + spend

    def _reserve(self, user_id: uuid.UUID, family_id: uuid.UUID | None, key: str, attempt: int, feature: str) -> uuid.UUID:
        max_cost = cost(self.s, self.s.max_input_tokens, self.s.max_output_tokens)
        now = clock.utcnow()
        today = clock.today()
        with self.sessions() as db, db.begin():
            day, month = self._lock_windows(db, today)  # serializes every reservation
            self._switch_check(db)
            ent = db.get(AIEntitlement, user_id)
            if ent is None or not ent.enabled:
                raise _ai_error(403, "ai_not_entitled", "此帳號尚未開放 AI 功能")
            day_start = clock.local_day_start(today)

            def count(*conds) -> int:  # noqa: ANN002
                return db.scalar(select(func.count()).select_from(AIRequest).where(*conds)) or 0

            if count(AIRequest.user_id == user_id, AIRequest.created_at >= now - timedelta(minutes=1)) >= self.s.user_per_minute:
                raise _ai_error(429, "ai_rate_limited", "AI 請求太頻繁，請稍後再試")
            limit = ent.daily_limit if ent.daily_limit is not None else self.s.user_daily_limit
            if count(AIRequest.user_id == user_id, AIRequest.created_at >= day_start) >= limit:
                raise _ai_error(429, "ai_quota_exhausted", "今日 AI 使用次數已用完")
            if family_id is not None and count(
                AIRequest.family_id == family_id, AIRequest.created_at >= day_start
            ) >= self.s.family_daily_limit:
                raise _ai_error(429, "ai_family_quota_exhausted", "家庭今日 AI 使用次數已用完")
            if count(AIRequest.status == "reserved") >= self.s.global_concurrency:
                raise _ai_error(429, "ai_busy", "AI 服務忙碌中，請稍後再試")
            for w in (day, month):
                if w.spent_twd + w.reserved_twd + max_cost > w.limit_twd:
                    raise _ai_error(429, "ai_budget_exhausted", "AI 預算已達上限，請改用手動新增")
            row = AIRequest(
                id=uuid.uuid4(), user_id=user_id, family_id=family_id, feature=feature, idempotency_key=key,
                attempt=attempt, status="reserved", provider=self.provider.name, reserved_twd=max_cost, created_at=now,
            )
            db.add(row)
            try:
                with db.begin_nested():
                    db.flush()
            except IntegrityError:  # same (user, key, attempt) reserved concurrently
                raise _ai_error(409, "ai_in_progress", "相同的 AI 請求正在處理中") from None
            self._move(day, month, reserve=max_cost)
            return row.id

    def _settle(self, req_id: uuid.UUID, apply: Callable[[AIRequest, AIBudgetWindow, AIBudgetWindow], None]) -> None:
        with self.sessions() as db, db.begin():
            row = db.get(AIRequest, req_id)
            assert row is not None
            day, month = self._lock_windows(db, row.created_at.astimezone(clock.local_tz()).date())
            row = db.get(AIRequest, req_id, with_for_update=True, populate_existing=True)
            assert row is not None and row.status == "reserved"
            apply(row, day, month)
            row.settled_at = clock.utcnow()

    def _settle_success(self, req_id: uuid.UUID, response: LLMResponse) -> None:
        assert response.usage is not None
        actual = cost(self.s, response.usage.input_tokens, response.usage.output_tokens)

        def apply(row: AIRequest, day: AIBudgetWindow, month: AIBudgetWindow) -> None:
            self._move(day, month, release=row.reserved_twd, spend=actual)
            row.status, row.actual_twd = "succeeded", actual
            row.input_tokens, row.output_tokens = response.usage.input_tokens, response.usage.output_tokens  # type: ignore[union-attr]
            if actual > row.reserved_twd:
                log.warning("AI request %s cost more than its reservation", row.id)

        self._settle(req_id, apply)

    def _settle_unknown(self, req_id: uuid.UUID, code: str) -> None:
        def apply(row: AIRequest, _day: AIBudgetWindow, _month: AIBudgetWindow) -> None:
            row.status, row.error_code = "unknown_usage", code  # reservation stays until reconciled

        self._settle(req_id, apply)

    def _settle_error(self, req_id: uuid.UUID, err: ProviderError) -> None:
        if err.billable:
            return self._settle_unknown(req_id, err.code[:32])

        def apply(row: AIRequest, day: AIBudgetWindow, month: AIBudgetWindow) -> None:
            self._move(day, month, release=row.reserved_twd)
            row.status, row.error_code, row.actual_twd = "failed", err.code[:32], Decimal(0)

        self._settle(req_id, apply)


def usage_summary(db: Session) -> dict[str, object]:
    """Operator view: budget windows and request counts by status (no text content)."""
    windows = db.scalars(select(AIBudgetWindow).order_by(AIBudgetWindow.period_start.desc()).limit(10)).all()
    by_status = dict(db.execute(select(AIRequest.status, func.count()).group_by(AIRequest.status)).all())
    return {
        "kill_switch": kill_switch_active(db),
        "windows": [
            {"scope": w.scope, "period_start": w.period_start.isoformat(), "limit": str(w.limit_twd),
             "reserved": str(w.reserved_twd), "spent": str(w.spent_twd)}
            for w in windows
        ],
        "requests_by_status": by_status,
    }
