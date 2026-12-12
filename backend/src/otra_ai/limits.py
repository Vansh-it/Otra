"""Abuse and spend controls.

The AI runtime is a public-facing boundary even when it runs locally, so every
request passes through: a global daily request budget, a daily token budget, an
IP window, a session window and a concurrency cap. State is in-process and
resets on restart, which is deliberate: no database, no persistence of user
identifiers.
"""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from datetime import date


class SlidingWindow:
    def __init__(self, *, limit: int, window_seconds: int, clock=time.monotonic) -> None:
        self.limit = limit
        self.window = window_seconds
        self._clock = clock
        self._events: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def hit(self, key: str) -> bool:
        now = self._clock()
        with self._lock:
            events = self._events[key]
            cutoff = now - self.window
            while events and events[0] <= cutoff:
                events.popleft()
            if len(events) >= self.limit:
                return False
            events.append(now)
            return True

    def count(self, key: str) -> int:
        now = self._clock()
        with self._lock:
            events = self._events[key]
            cutoff = now - self.window
            while events and events[0] <= cutoff:
                events.popleft()
            return len(events)

    def clear(self) -> None:
        with self._lock:
            self._events.clear()


class DailyBudget:
    def __init__(self, *, request_limit: int, token_limit: int, today=date.today) -> None:
        self.request_limit = request_limit
        self.token_limit = token_limit
        self._today = today
        self._date = today()
        self.requests = 0
        self.tokens = 0
        self._lock = threading.Lock()

    def _roll(self) -> None:
        current = self._today()
        if current != self._date:
            self._date = current
            self.requests = 0
            self.tokens = 0

    def check(self) -> bool:
        with self._lock:
            self._roll()
            return self.requests < self.request_limit and self.tokens < self.token_limit

    def record(self, tokens: int = 0) -> None:
        with self._lock:
            self._roll()
            self.requests += 1
            self.tokens += max(0, tokens)

    def snapshot(self) -> dict[str, object]:
        with self._lock:
            self._roll()
            return {
                "date": self._date.isoformat(),
                "requests": self.requests,
                "request_limit": self.request_limit,
                "tokens": self.tokens,
                "token_limit": self.token_limit,
            }


class ConcurrencyGuard:
    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.active = 0
        self._lock = threading.Lock()

    def acquire(self) -> bool:
        with self._lock:
            if self.active >= self.limit:
                return False
            self.active += 1
            return True

    def release(self) -> None:
        with self._lock:
            self.active = max(0, self.active - 1)
