"""In-process sliding-window limiter for failed logins (single uvicorn worker)."""

import threading
import time
from collections import defaultdict, deque


class FailureLimiter:
    def __init__(self) -> None:
        self._events: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _prune(self, key: str, window: float, now: float) -> deque[float]:
        q = self._events[key]
        while q and q[0] <= now - window:
            q.popleft()
        if not q:
            self._events.pop(key, None)
            q = self._events[key]
        return q

    def blocked(self, key: str, limit: int, window: float) -> bool:
        with self._lock:
            q = self._prune(key, window, time.monotonic())
            blocked = len(q) >= limit
            if not q:
                self._events.pop(key, None)
            return blocked

    def record(self, key: str, window: float) -> None:
        with self._lock:
            now = time.monotonic()
            self._prune(key, window, now).append(now)

    def reset(self, key: str) -> None:
        with self._lock:
            self._events.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._events.clear()


login_limiter = FailureLimiter()
