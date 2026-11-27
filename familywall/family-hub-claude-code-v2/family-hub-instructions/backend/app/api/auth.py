import re

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.orm import Session

from app.api.deps import CSRF_COOKIE, SESSION_COOKIE, client_ip, current_user
from app.core.config import get_settings
from app.core.db import get_db
from app.core.realtime import manager
from app.core.security import hash_token, new_token
from app.models import User
from app.schemas.auth import CsrfOut, LoginIn, MePatch, RegisterIn, UserOut
from app.schemas.registration import RegisterFlowIn
from app.services import auth as auth_svc
from app.services import registration as reg_svc

router = APIRouter(prefix="/auth", tags=["auth"])
_TOKEN_RE = re.compile(r"^[A-Za-z0-9_\-]{32,64}$")


def _user_out(u: User) -> UserOut:
    return UserOut(id=u.id, username=u.username, display_name=u.display_name)


def _set_session_cookie(resp: Response, token: str) -> None:
    s = get_settings()
    resp.set_cookie(
        SESSION_COOKIE, token, max_age=s.session_ttl_hours * 3600, httponly=True,
        secure=s.cookie_secure, samesite="lax", path="/",
    )


@router.get("/csrf", response_model=CsrfOut, summary="Issue CSRF token (double-submit cookie)")
def csrf(request: Request, response: Response) -> CsrfOut:
    token = request.cookies.get(CSRF_COOKIE)
    if not token or not _TOKEN_RE.match(token):
        token = new_token()
    response.set_cookie(
        CSRF_COOKIE, token, max_age=60 * 60 * 24 * 30, httponly=False,
        secure=get_settings().cookie_secure, samesite="lax", path="/",
    )
    return CsrfOut(csrf_token=token)


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def register(data: RegisterFlowIn | RegisterIn, response: Response, db: Session = Depends(get_db)) -> UserOut:
    """Create the account and log in.

    With security modules enabled: `{flow_token, grants}` from the registration flow; every enabled
    module's grant is consumed atomically. Without modules, the original one-step body still works."""
    if isinstance(data, RegisterFlowIn):
        user = reg_svc.complete(db, data.flow_token, data.grants.model_dump())
    else:
        user = reg_svc.register_direct(db, data.username, data.password, data.display_name)
    token, _ = auth_svc.create_session(db, user)
    _set_session_cookie(response, token)
    return _user_out(user)


@router.post("/login", response_model=UserOut)
def login(data: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)) -> UserOut:
    user = auth_svc.authenticate(db, data.username, data.password, client_ip(request))
    auth_svc.revoke_session(db, request.cookies.get(SESSION_COOKIE))  # no session fixation
    token, _ = auth_svc.create_session(db, user)
    _set_session_cookie(response, token)
    return _user_out(user)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(request: Request, response: Response, db: Session = Depends(get_db)) -> Response:
    token = request.cookies.get(SESSION_COOKIE)
    auth_svc.revoke_session(db, token)
    if token:
        manager.close_session(hash_token(token))  # close this session's WebSocket(s)
    response.status_code = status.HTTP_204_NO_CONTENT
    response.delete_cookie(SESSION_COOKIE, path="/", httponly=True, secure=get_settings().cookie_secure, samesite="lax")
    return response


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(current_user)) -> UserOut:
    return _user_out(user)


@router.patch("/me", response_model=UserOut)
def update_me(data: MePatch, user: User = Depends(current_user), db: Session = Depends(get_db)) -> UserOut:
    user.display_name = data.display_name
    db.flush()
    return _user_out(user)
