"""Per-provider circuit breakers and cooldowns.

A failed provider must not be retried on every request. The registry remembers
recent failures and makes the provider ineligible until a short cooldown has
elapsed. Authentication failures open much longer than transient ones.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

_FAILURE_THRESHOLD = 3
_TRANSIENT_COOLDOWN = 20.0
_AUTH_COOLDOWN = 900.0
_UNSUPPORTED_COOLDOWN = 3600.0
_MAX_COOLDOWN = 300.0


@dataclass
class BreakerState:
    failures: int = 0
    opened_until: float = 0.0
    last_kind: str = ""
    last_error_at: float = 0.0
    last_success_at: float = 0.0
    total_failures: int = 0
    total_successes: int = 0
    consecutive_successes: int = 0


@dataclass
class CircuitRegistry:
    clock: object = time.monotonic
    _states: dict[str, BreakerState] = field(default_factory=dict)

    def state(self, key: str) -> BreakerState:
        return self._states.setdefault(key, BreakerState())

    def is_available(self, key: str) -> bool:
        state = self.state(key)
        return self.clock() >= state.opened_until

    def cooldown_remaining(self, key: str) -> float:
        state = self.state(key)
        return max(0.0, state.opened_until - self.clock())

    def record_success(self, key: str) -> None:
        state = self.state(key)
        state.failures = 0
        state.opened_until = 0.0
        state.last_kind = ""
        state.total_successes += 1
        state.consecutive_successes += 1
        state.last_success_at = self.clock()

    def record_failure(
        self, key: str, kind: str, *, retry_after: float | None = None
    ) -> float:
        """Record a failure and return the cooldown that was applied."""
        state = self.state(key)
        state.failures += 1
        state.total_failures += 1
        state.consecutive_successes = 0
        state.last_kind = kind
        state.last_error_at = self.clock()

        if kind == "auth":
            cooldown = _AUTH_COOLDOWN
        elif kind == "unsupported":
            cooldown = _UNSUPPORTED_COOLDOWN
        elif kind == "bad_request":
            # A malformed request is not a provider outage; do not lock the
            # provider out for other requests.
            cooldown = 0.0
        elif kind == "rate_limit":
            cooldown = min(retry_after or _TRANSIENT_COOLDOWN, 60.0)
        elif kind in ("timeout", "network", "server", "malformed"):
            cooldown = _TRANSIENT_COOLDOWN
            if state.failures >= _FAILURE_THRESHOLD:
                cooldown = min(_TRANSIENT_COOLDOWN * (2 ** (state.failures - 2)), _MAX_COOLDOWN)
        else:
            cooldown = _TRANSIENT_COOLDOWN

        state.opened_until = max(state.opened_until, self.clock() + cooldown)
        return cooldown

    def snapshot(self) -> dict[str, dict[str, object]]:
        """Safe status for /api/v1/ai/status (no models, no keys)."""
        return {
            key: {
                "available": self.is_available(key),
                "failures": state.total_failures,
                "successes": state.total_successes,
                "last_kind": state.last_kind,
                "cooldown_seconds": round(self.cooldown_remaining(key), 1),
                "last_success_seconds_ago": (
                    round(self.clock() - state.last_success_at, 1)
                    if state.last_success_at
                    else None
                ),
                "last_failure_seconds_ago": (
                    round(self.clock() - state.last_error_at, 1)
                    if state.last_error_at
                    else None
                ),
            }
            for key, state in self._states.items()
        }
