"""WebSocket endpoint: GET /api/ws (one shared connection per browser tab; SPEC v0.6 NOTIFY-02).

Security:
- authenticated with the existing HttpOnly session cookie (no token in the URL or in logs)
- the Origin header must be one of APP_ORIGIN (cross-site WebSocket hijacking protection)
- unauthenticated / foreign-origin handshakes are refused before accept (HTTP 403)
- the session is re-validated every SESSION_RECHECK_SECONDS; expired/revoked sessions and logout
  close the socket (code 4401)
- clients cannot subscribe to anything: the server pushes only the user's own events

Protocol (server -> client JSON): hello {unread}, notification {notification}, notifications_changed,
bank_changed {family_id, account_id}, ping, session_ended. Client -> server: "ping"/"pong" text.
"""

import asyncio
import contextlib

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool

from app.api.deps import SESSION_COOKIE, _origin_of
from app.core.config import get_settings
from app.core.db import get_sessionmaker
from app.core.realtime import manager
from app.core.security import hash_token
from app.services import auth as auth_svc
from app.services import notifications as notif_svc

router = APIRouter(tags=["realtime"])
HEARTBEAT_SECONDS = 25
SESSION_RECHECK_SECONDS = 60


def _user_for(token: str | None):  # noqa: ANN202
    with get_sessionmaker()() as db:
        user = auth_svc.resolve_session(db, token)
        if user is None:
            return None, 0
        return user, notif_svc.unread_count(db, user)


@router.websocket("/ws")
async def websocket_endpoint(ws: WebSocket) -> None:
    origin = ws.headers.get("origin")
    if not origin or _origin_of(origin) not in get_settings().allowed_origins:
        await ws.close(code=4403)  # before accept -> HTTP 403
        return
    token = ws.cookies.get(SESSION_COOKIE)
    user, unread = await run_in_threadpool(_user_for, token)
    if user is None:
        await ws.close(code=4401)
        return
    await ws.accept()
    session_hash = hash_token(token or "")
    manager.add(user.id, session_hash, ws)
    await ws.send_json({"type": "hello", "unread": unread})
    recheck = asyncio.get_running_loop().time() + SESSION_RECHECK_SECONDS
    try:
        while True:
            try:
                msg = await asyncio.wait_for(ws.receive_text(), timeout=HEARTBEAT_SECONDS)
                if msg == "ping":
                    await ws.send_json({"type": "pong"})
            except asyncio.TimeoutError:
                await ws.send_json({"type": "ping"})
            if asyncio.get_running_loop().time() >= recheck:
                recheck = asyncio.get_running_loop().time() + SESSION_RECHECK_SECONDS
                still, _ = await run_in_threadpool(_user_for, token)
                if still is None or still.id != user.id:
                    await ws.send_json({"type": "session_ended"})
                    await ws.close(code=4401)
                    break
    except WebSocketDisconnect:
        pass
    except RuntimeError:  # socket closed by the manager (logout) while we were waiting
        pass
    finally:
        manager.remove(user.id, ws)
        with contextlib.suppress(Exception):
            await ws.close()
