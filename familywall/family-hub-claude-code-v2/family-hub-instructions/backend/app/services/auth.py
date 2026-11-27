import re
import unicodedata
from datetime import datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import clock
from app.core.config import get_settings
from app.core.errors import AppError, conflict, invalid, unauthorized
from app.core.ratelimit import login_limiter
from app.core.security import hash_password, hash_token, needs_rehash, new_token, verify_password
from app.models import User, UserSession

USERNAME_RE = re.compile(r"^[a-z0-9._-]{3,32}$")
GENERIC_LOGIN_ERROR = "帳號或密碼錯誤"


def normalize_username(raw: str) -> str:
    return unicodedata.normalize("NFKC", raw).strip().lower()


def check_new_account(db: Session, username: str, password: str) -> str:
    """Basic account rules that no configuration can disable. Returns the normalized username."""
    uname = normalize_username(username)
    if not USERNAME_RE.match(uname):
        raise invalid("帳號需為 3–32 個英數字或 . _ -", "invalid_username")
    if not password.strip():
        raise invalid("密碼不可為空白", "invalid_password")
    if db.scalar(select(User.id).where(User.username == uname)):
        raise conflict("此帳號已被使用", "username_taken")
    return uname


def create_user(
    db: Session, uname: str, password_hash: str, display_name: str,
    email: str | None = None, email_verified_at: datetime | None = None,
) -> User:
    user = User(
        username=uname, password_hash=password_hash, display_name=display_name,
        email=email, email_verified_at=email_verified_at,
    )
    db.add(user)
    try:
        with db.begin_nested():
            db.flush()
    except IntegrityError:
        raise conflict("此帳號已被使用", "username_taken") from None
    return user


def register(db: Session, username: str, password: str, display_name: str) -> User:
    """Direct registration (only allowed when no registration security module is enabled)."""
    uname = check_new_account(db, username, password)
    return create_user(db, uname, hash_password(password), display_name)


def authenticate(db: Session, username: str, password: str, client_ip: str) -> User:
    s = get_settings()
    uname = normalize_username(username)
    ukey, ikey = f"u:{uname}", f"ip:{client_ip}"
    window = s.login_fail_window_seconds
    if login_limiter.blocked(ukey, s.login_fail_limit_user, window) or login_limiter.blocked(
        ikey, s.login_fail_limit_ip, window
    ):
        raise AppError(429, "rate_limited", "登入嘗試次數過多，請稍後再試")
    user = db.scalar(select(User).where(User.username == uname))
    if not verify_password(user.password_hash if user else None, password) or user is None:
        login_limiter.record(ukey, window)
        login_limiter.record(ikey, window)
        raise unauthorized(GENERIC_LOGIN_ERROR)
    login_limiter.reset(ukey)
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    return user


def create_session(db: Session, user: User) -> tuple[str, UserSession]:
    token = new_token()
    sess = UserSession(
        user_id=user.id,
        token_hash=hash_token(token),
        expires_at=clock.utcnow() + timedelta(hours=get_settings().session_ttl_hours),
    )
    db.add(sess)
    db.flush()
    return token, sess


def resolve_session(db: Session, token: str | None) -> User | None:
    if not token or len(token) > 200:
        return None
    now = clock.utcnow()
    row = db.execute(
        select(User, UserSession)
        .join(UserSession, UserSession.user_id == User.id)
        .where(
            UserSession.token_hash == hash_token(token),
            UserSession.revoked_at.is_(None),
            UserSession.expires_at > now,
        )
    ).first()
    return row[0] if row else None


def revoke_session(db: Session, token: str | None) -> None:
    if not token:
        return
    db.execute(
        update(UserSession)
        .where(UserSession.token_hash == hash_token(token), UserSession.revoked_at.is_(None))
        .values(revoked_at=clock.utcnow())
    )
