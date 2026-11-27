"""In-process WebSocket connection manager (single backend process only).

The backend runs ONE uvicorn process (Dockerfile.backend, no --workers), so an in-memory registry
is sufficient. With several workers/instances, events would have to be distributed between
processes (e.g. PostgreSQL LISTEN/NOTIFY) — not implemented, see README.

Events are hints only: clients re-fetch authoritative data over HTTP. Publishing is thread-safe
(business code runs in FastAPI's threadpool) and never raises.
"""

import asyncio
import logging
import threading
import uuid
from dataclasses import dataclass
from typing import Any

from starlette.websockets import WebSocket

log = logging.getLogger(__name__)


@dataclass(eq=False)
class _Conn:
    ws: WebSocket
    session_hash: str
    loop: asyncio.AbstractEventLoop


class ConnectionManager:
    def __init__(self) -> None:
        self._conns: dict[uuid.UUID, list[_Conn]] = {}
        self._lock = threading.Lock()

    def add(self, user_id: uuid.UUID, session_hash: str, ws: WebSocket) -> None:
        """Call from the WebSocket handler (inside its event loop)."""
        conn = _Conn(ws, session_hash, asyncio.get_running_loop())
        with self._lock:
            self._conns.setdefault(user_id, []).append(conn)

    def remove(self, user_id: uuid.UUID, ws: WebSocket) -> None:
        with self._lock:
            conns = [c for c in self._conns.get(user_id, []) if c.ws is not ws]
            if conns:
                self._conns[user_id] = conns
            else:
                self._conns.pop(user_id, None)

    def connection_count(self, user_id: uuid.UUID | None = None) -> int:
        with self._lock:
            if user_id is not None:
                return len(self._conns.get(user_id, []))
            return sum(len(c) for c in self._conns.values())

    def _snapshot(self, user_ids: list[uuid.UUID]) -> list[tuple[uuid.UUID, _Conn]]:
        with self._lock:
            return [(uid, c) for uid in dict.fromkeys(user_ids) for c in self._conns.get(uid, [])]

    async def _send(self, uid: uuid.UUID, conn: _Conn, message: dict[str, Any]) -> None:
        try:
            await conn.ws.send_json(message)
        except Exception:  # noqa: BLE001 - a dead socket must not affect others
            self.remove(uid, conn.ws)

    async def _end(self, uid: uuid.UUID, conn: _Conn, code: int) -> None:
        self.remove(uid, conn.ws)
        try:
            await conn.ws.send_json({"type": "session_ended"})
            await conn.ws.close(code=code)
        except Exception:  # noqa: BLE001
            pass

    @staticmethod
    def _run(conn: _Conn, coro: Any) -> None:
        if conn.loop.is_closed():
            coro.close()
            return
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is conn.loop:
            conn.loop.create_task(coro)
        else:
            asyncio.run_coroutine_threadsafe(coro, conn.loop)

    def publish(self, user_ids: list[uuid.UUID], message: dict[str, Any]) -> None:
        """Deliver to every open connection of these users. Never raises."""
        for uid, conn in self._snapshot(user_ids):
            try:
                self._run(conn, self._send(uid, conn, message))
            except Exception:  # noqa: BLE001 - delivery failure must never affect business data
                log.warning("realtime publish failed")

    def close_session(self, session_hash: str, code: int = 4401) -> None:
        with self._lock:
            targets = [(uid, c) for uid, cs in self._conns.items() for c in cs if c.session_hash == session_hash]
        for uid, conn in targets:
            try:
                self._run(conn, self._end(uid, conn, code))
            except Exception:  # noqa: BLE001
                log.warning("realtime close failed")


manager = ConnectionManager()
