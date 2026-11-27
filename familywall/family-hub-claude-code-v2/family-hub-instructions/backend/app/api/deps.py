from urllib.parse import urlsplit

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.db import get_db
from app.core.errors import AppError, unauthorized
from app.core.security import tokens_equal
from app.models import User
from app.services import auth as auth_svc

SESSION_COOKIE = "fh_session"
CSRF_COOKIE = "fh_csrf"
CSRF_HEADER = "X-CSRF-Token"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    user = auth_svc.resolve_session(db, request.cookies.get(SESSION_COOKIE))
    if user is None:
        raise unauthorized()
    return user


def client_ip(request: Request) -> str:
    # The backend is only reachable through nginx, which sets X-Real-IP.
    return request.headers.get("x-real-ip") or (request.client.host if request.client else "unknown")


def _origin_of(url: str) -> str | None:
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    if not parts.scheme or not parts.netloc:
        return None
    return f"{parts.scheme}://{parts.netloc}"


def verify_csrf(request: Request) -> None:
    """Double-submit token + origin validation for state-changing requests."""
    if request.method in SAFE_METHODS:
        return
    if request.headers.get("sec-fetch-site") == "cross-site":
        raise AppError(403, "csrf_failed", "跨站請求已被拒絕")
    allowed = get_settings().allowed_origins
    origin = request.headers.get("origin")
    if origin and origin != "null":
        if origin.rstrip("/") not in allowed:
            raise AppError(403, "csrf_failed", "請求來源不被允許")
    elif origin == "null":
        raise AppError(403, "csrf_failed", "請求來源不被允許")
    else:
        referer = request.headers.get("referer")
        if referer and _origin_of(referer) not in allowed:
            raise AppError(403, "csrf_failed", "請求來源不被允許")
    cookie = request.cookies.get(CSRF_COOKIE)
    header = request.headers.get(CSRF_HEADER)
    if not cookie or not header or not tokens_equal(cookie, header):
        raise AppError(403, "csrf_failed", "安全驗證失敗，請重新整理頁面後再試")
