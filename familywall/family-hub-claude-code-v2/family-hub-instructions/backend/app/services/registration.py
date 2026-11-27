"""Registration flow with the configured security modules (Enhancement Phase 3).

    start (account info) -> [canvas_game: challenge -> verify -> game grant]
                         -> [email_verification: send code -> verify -> email grant]
                         -> register: consume all required grants atomically, create user + session

Security properties:
- The client holds a random flow token; the DB stores only its HMAC. Challenges, codes and grants
  are bound to the flow (and the code also to the email address).
- Challenge parameters are generated here; taps are replayed server-side (no client score).
- Rows are locked (SELECT ... FOR UPDATE) for every state change, so challenges, codes and grants are
  consumed exactly once even under concurrent requests.
- Failed attempts are committed before the error is returned, so retry counters cannot be reset
  by provoking a rollback.
- No session exists until `complete` succeeds.
"""

import hmac
import secrets
import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core import clock
from app.core.errors import AppError
from app.core.registration_config import RegistrationConfig, get_registration_config
from app.core.security import hash_password, hash_token, new_token
from app.models import EmailVerification, RegistrationChallenge, RegistrationFlow, RegistrationGrant, User
from app.services import auth as auth_svc
from app.services import canvas_games
from app.services.email import EmailDeliveryError, delivery_configured, send_email

FLOW_TTL = timedelta(minutes=30)
MAX_CHALLENGES_PER_FLOW = 10
GAME_GRANT_TTL = timedelta(minutes=15)
EMAIL_GRANT_TTL = timedelta(minutes=10)
EMAIL_MAX_SENDS = 5
EMAIL_RESEND_COOLDOWN = timedelta(seconds=30)
EMAIL_MAX_ATTEMPTS = 5

INVALID_CODE = "驗證碼錯誤或已過期"


def _cfg() -> RegistrationConfig:
    return get_registration_config()


def _err(status: int, code: str, msg: str, **extra: object) -> AppError:
    return AppError(status, code, msg, **extra)


def _fail(db: Session, status: int, code: str, msg: str, **extra: object) -> AppError:
    """Persist counters/status changes made so far, then return the error to raise."""
    db.commit()
    return _err(status, code, msg, **extra)


def public_config() -> dict[str, Any]:
    c = _cfg()
    g, e = c.canvas_game, c.email_verification
    return {
        "enabled": c.enabled,
        "security_modules": list(c.security_modules),
        "games_required": g.required_games if g and c.has("canvas_game") else 0,
        "challenge_expiry": g.challenge_expiry if g else 0,
        "max_attempts": g.max_attempts if g else 0,
        "email_expiry_seconds": e.expiry_seconds if e else 0,
        "email_delivery_configured": delivery_configured(),
    }


def _require_enabled() -> RegistrationConfig:
    c = _cfg()
    if not c.enabled:
        raise _err(403, "registration_disabled", "目前未開放註冊")
    return c


def _require_module(c: RegistrationConfig, module: str) -> None:
    if not c.has(module):
        raise _err(404, "module_disabled", "此驗證方式未啟用")


def _load_flow(db: Session, flow_token: str) -> RegistrationFlow:
    flow = db.scalar(
        select(RegistrationFlow).where(RegistrationFlow.token_hash == hash_token(flow_token)).with_for_update()
    )
    if not flow or flow.completed_at is not None or flow.expires_at <= clock.utcnow():
        raise _err(422, "flow_invalid", "註冊流程已失效，請重新開始")
    return flow


def _issue_grant(db: Session, flow: RegistrationFlow, kind: str, ttl: timedelta) -> tuple[str, datetime]:
    token = new_token()
    expires = clock.utcnow() + ttl
    db.add(RegistrationGrant(flow_id=flow.id, kind=kind, token_hash=hash_token(token), expires_at=expires))
    db.flush()
    return token, expires


def _valid_grant(db: Session, flow: RegistrationFlow, kind: str, token: str | None) -> RegistrationGrant | None:
    if not token:
        return None
    return db.scalar(
        select(RegistrationGrant)
        .where(
            RegistrationGrant.token_hash == hash_token(token),
            RegistrationGrant.flow_id == flow.id,
            RegistrationGrant.kind == kind,
            RegistrationGrant.consumed_at.is_(None),
            RegistrationGrant.expires_at > clock.utcnow(),
        )
        .with_for_update()
    )


def cleanup_expired(db: Session) -> int:
    """Delete expired pending registrations (challenges, codes and grants cascade)."""
    res = db.execute(delete(RegistrationFlow).where(RegistrationFlow.expires_at <= clock.utcnow()))
    return res.rowcount or 0


# ---------------------------------------------------------------- 1. start

def start(db: Session, username: str, password: str, display_name: str, email: str | None) -> dict[str, Any]:
    c = _require_enabled()
    if c.has("email_verification"):
        if not email:
            raise _err(422, "email_required", "請輸入 Email")
        if not delivery_configured():
            raise _err(503, "email_unavailable", "系統尚未設定寄信服務，暫時無法註冊，請聯絡管理員")
    cleanup_expired(db)
    uname = auth_svc.check_new_account(db, username, password)
    token = new_token()
    flow = RegistrationFlow(
        token_hash=hash_token(token), username=uname, display_name=display_name,
        password_hash=hash_password(password), email=email, games_passed=0, challenges_issued=0,
        expires_at=clock.utcnow() + FLOW_TTL,
    )
    db.add(flow)
    db.flush()
    return {"flow_token": token, "expires_at": flow.expires_at, "steps": list(c.security_modules)}


# ---------------------------------------------------------------- 2. canvas game

def _challenge_out(ch: RegistrationChallenge, flow: RegistrationFlow, required: int) -> dict[str, Any]:
    return {
        "id": ch.id, "game": ch.game, "params": ch.params, "expires_at": ch.expires_at,
        "max_attempts": ch.max_attempts, "attempts_left": ch.max_attempts - ch.attempts,
        "games_required": required, "games_passed": flow.games_passed,
    }


def issue_challenge(db: Session, flow_token: str, accessible: bool = False) -> dict[str, Any]:
    c = _require_enabled()
    _require_module(c, "canvas_game")
    g = c.canvas_game
    assert g is not None
    flow = _load_flow(db, flow_token)
    if flow.games_passed >= g.required_games:
        raise _err(409, "games_already_passed", "已完成遊戲驗證")
    if flow.challenges_issued >= MAX_CHALLENGES_PER_FLOW:
        raise _err(429, "too_many_challenges", "嘗試次數過多，請重新開始註冊")
    pool = [x for x in g.games if not accessible or x in canvas_games.STATIC_GAMES]
    if not pool:
        raise _err(422, "no_accessible_game", "目前沒有可用鍵盤操作的遊戲，請改用滑鼠或觸控")
    game = secrets.choice(pool)  # selection_mode: random
    now = clock.utcnow()
    # an unfinished earlier challenge of this flow can no longer be used
    for old in db.scalars(
        select(RegistrationChallenge)
        .where(RegistrationChallenge.flow_id == flow.id, RegistrationChallenge.status == "active")
        .with_for_update()
    ):
        old.status, old.finished_at = "failed", now
    ch = RegistrationChallenge(
        flow_id=flow.id, game=game, params=canvas_games.generate(game), status="active", attempts=0,
        max_attempts=g.max_attempts, issued_at=now, expires_at=now + timedelta(seconds=g.challenge_expiry),
    )
    flow.challenges_issued += 1
    db.add(ch)
    db.flush()
    return _challenge_out(ch, flow, g.required_games)


def verify_challenge(
    db: Session, challenge_id: uuid.UUID, flow_token: str, taps: list[canvas_games.Tap]
) -> dict[str, Any]:
    c = _require_enabled()
    _require_module(c, "canvas_game")
    g = c.canvas_game
    assert g is not None
    flow = _load_flow(db, flow_token)
    ch = db.scalar(
        select(RegistrationChallenge)
        .where(RegistrationChallenge.id == challenge_id, RegistrationChallenge.flow_id == flow.id)
        .with_for_update()
    )
    if ch is None:
        raise _err(404, "challenge_not_found", "找不到此驗證關卡")
    if ch.status != "active":
        raise _err(409, "challenge_used", "此驗證關卡已使用過，請重新取得")
    now = clock.utcnow()
    if now >= ch.expires_at:
        ch.status, ch.finished_at = "failed", now
        raise _fail(db, 422, "challenge_expired", "遊戲已逾時，請重新開始")

    ch.attempts += 1
    elapsed_ms = (now - ch.issued_at).total_seconds() * 1000
    result = canvas_games.validate(ch.game, ch.params, taps, elapsed_ms)
    if not result.passed:
        left = ch.max_attempts - ch.attempts
        if left <= 0:
            ch.status, ch.finished_at = "failed", now
            raise _fail(db, 422, "challenge_exhausted", "嘗試次數已用完，請換一個遊戲", attempts_left=0)
        raise _fail(db, 422, "challenge_failed", "未通過遊戲驗證，請再試一次", attempts_left=left)

    ch.status, ch.finished_at = "passed", now  # consumed: a replay gets 409
    flow.games_passed += 1
    out: dict[str, Any] = {"passed": True, "games_passed": flow.games_passed, "games_required": g.required_games}
    if flow.games_passed >= g.required_games:
        out["grant"], out["grant_expires_at"] = _issue_grant(db, flow, "canvas_game", GAME_GRANT_TTL)
    db.flush()
    return out


# ---------------------------------------------------------------- 3. email verification

def _code_hash(flow: RegistrationFlow, email: str, code: str) -> str:
    return hash_token(f"email-code:{flow.id}:{email}:{code}")


def send_code(db: Session, flow_token: str, game_grant: str | None) -> dict[str, Any]:
    """First send and resend. Every send invalidates earlier codes of the flow.

    The response never depends on whether the address belongs to an existing account."""
    c = _require_enabled()
    _require_module(c, "email_verification")
    e = c.email_verification
    assert e is not None
    flow = _load_flow(db, flow_token)
    if c.has("canvas_game") and _valid_grant(db, flow, "canvas_game", game_grant) is None:
        raise _err(403, "game_required", "請先完成遊戲驗證")
    if flow.email_verified_at is not None:
        raise _err(409, "email_already_verified", "Email 已完成驗證")
    if not flow.email:
        raise _err(422, "email_required", "請輸入 Email")
    now = clock.utcnow()
    previous = list(
        db.scalars(select(EmailVerification).where(EmailVerification.flow_id == flow.id).with_for_update())
    )
    if previous:
        last = max(p.created_at for p in previous)
        if len(previous) >= EMAIL_MAX_SENDS:
            raise _err(429, "too_many_emails", "寄送次數過多，請重新開始註冊")
        if now < last + EMAIL_RESEND_COOLDOWN:
            raise _err(429, "resend_too_soon", "請稍候再重新寄送", resend_after=(last + EMAIL_RESEND_COOLDOWN).isoformat())
    for p in previous:
        if p.consumed_at is None and p.invalidated_at is None:
            p.invalidated_at = now
    code = f"{secrets.randbelow(1_000_000):06d}"
    expires = now + timedelta(seconds=e.expiry_seconds)
    db.add(EmailVerification(
        flow_id=flow.id, email=flow.email, code_hash=_code_hash(flow, flow.email, code), attempts=0,
        created_at=now, expires_at=expires,
    ))
    db.flush()
    minutes = max(1, e.expiry_seconds // 60)
    try:
        send_email(
            flow.email,
            "Family Hub 註冊驗證碼",
            f"你的 Family Hub 註冊驗證碼是：{code}\n\n此驗證碼 {minutes} 分鐘內有效，且只能使用一次。\n"
            "如果這不是你本人的操作，請忽略這封信。",
        )
    except EmailDeliveryError:
        raise _err(503, "email_send_failed", "驗證信寄送失敗，請稍後再試") from None
    return {"sent": True, "expires_at": expires, "resend_after": now + EMAIL_RESEND_COOLDOWN}


def verify_code(db: Session, flow_token: str, code: str) -> dict[str, Any]:
    c = _require_enabled()
    _require_module(c, "email_verification")
    flow = _load_flow(db, flow_token)
    now = clock.utcnow()
    v = db.scalar(
        select(EmailVerification)
        .where(
            EmailVerification.flow_id == flow.id,
            EmailVerification.consumed_at.is_(None),
            EmailVerification.invalidated_at.is_(None),
        )
        .order_by(EmailVerification.created_at.desc())
        .limit(1)
        .with_for_update()
    )
    if v is None or v.expires_at <= now or flow.email is None or v.email != flow.email:
        raise _err(422, "invalid_code", INVALID_CODE)
    v.attempts += 1
    if not hmac.compare_digest(v.code_hash, _code_hash(flow, flow.email, code)):
        if v.attempts >= EMAIL_MAX_ATTEMPTS:
            v.invalidated_at = now
        raise _fail(db, 422, "invalid_code", INVALID_CODE)
    v.consumed_at = now
    flow.email_verified_at = now
    token, expires = _issue_grant(db, flow, "email_verification", EMAIL_GRANT_TTL)
    return {"grant": token, "grant_expires_at": expires}


# ---------------------------------------------------------------- 4. create the account

def complete(db: Session, flow_token: str, grants: dict[str, str | None]) -> User:
    c = _require_enabled()
    flow = _load_flow(db, flow_token)  # row lock: concurrent completions of one flow serialize here
    now = clock.utcnow()
    for module in c.security_modules:
        grant = _valid_grant(db, flow, module, grants.get(module))
        if grant is None:
            raise _err(403, "verification_required", "尚未完成所有註冊驗證步驟", module=module)
        grant.consumed_at = now
    verified = flow.email_verified_at if c.has("email_verification") else None
    user = auth_svc.create_user(
        db, flow.username, flow.password_hash, flow.display_name, email=flow.email, email_verified_at=verified
    )
    flow.completed_at = now
    flow.password_hash = ""  # the account now holds the hash; do not keep a second copy
    db.flush()
    return user


def register_direct(db: Session, username: str, password: str, display_name: str) -> User:
    """Legacy one-step registration, only while no security module is enabled."""
    c = _require_enabled()
    if c.security_modules:
        raise _err(403, "verification_required", "註冊需要完成驗證步驟")
    return auth_svc.register(db, username, password, display_name)
