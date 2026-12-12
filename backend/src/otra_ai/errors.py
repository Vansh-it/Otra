"""Typed errors for the AI layer.

Provider messages, stack traces and credentials must never reach a browser.
These errors carry a short, safe message and an internal ``kind`` used for
routing decisions and structured logs.
"""

from __future__ import annotations


class AIError(Exception):
    code = "ai_error"
    status = 500

    def __init__(
        self,
        message: str,
        *,
        kind: str = "error",
        retry_after: float | None = None,
        upstream_status: int | None = None,
    ) -> None:
        super().__init__(message)
        self.kind = kind
        self.retry_after = retry_after
        self.upstream_status = upstream_status


class ProviderError(AIError):
    """A single provider/model attempt failed.

    ``kind`` is one of: auth, rate_limit, timeout, network, server, bad_request,
    unsupported, malformed, cancelled.
    """

    code = "provider_error"
    status = 502


class ChainExhausted(AIError):
    code = "ai_unavailable"
    status = 503

    def __init__(self, attempts: int) -> None:
        super().__init__(
            "The AI service is temporarily unavailable. A reference explanation is still available.",
            kind="exhausted",
        )
        self.attempts = attempts


class AIValidationError(AIError):
    code = "invalid_request"
    status = 422


class RateLimited(AIError):
    code = "rate_limited"
    status = 429


class ServiceDisabled(AIError):
    code = "ai_disabled"
    status = 503


class SnapshotUnavailable(AIError):
    code = "snapshot_unavailable"
    status = 503


class TTSUnavailable(AIError):
    code = "tts_unavailable"
    status = 503


class PayloadTooLarge(AIError):
    code = "payload_too_large"
    status = 413
