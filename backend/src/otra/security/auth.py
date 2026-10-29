"""Token generation and constant-time validation for administrative endpoints."""

from __future__ import annotations

import hmac
import secrets
from dataclasses import dataclass

AUTH_HEADER = "Authorization"
BEARER_PREFIX = "Bearer "


def generate_token(nbytes: int = 32) -> str:
    """Return a fresh URL-safe token. Never call this with a small ``nbytes``."""
    return secrets.token_urlsafe(nbytes)


def token_matches(expected: str, provided: str) -> bool:
    """Constant-time comparison. Empty expected always fails (disabled endpoint)."""
    if not expected or not provided:
        return False
    return hmac.compare_digest(expected.encode("utf-8"), provided.encode("utf-8"))


def extract_bearer(header_value: str | None) -> str:
    if not header_value:
        return ""
    if not header_value.startswith(BEARER_PREFIX):
        return ""
    return header_value[len(BEARER_PREFIX) :].strip()


@dataclass(frozen=True)
class AuthResult:
    ok: bool
    reason: str = ""


class TokenValidator:
    """Validates admin requests against a configured bearer token.

    If no token is configured the endpoint is *disabled* rather than open: the
    validator reports ``reason="disabled"`` so the caller returns 503.
    """

    def __init__(self, expected_token: str) -> None:
        self._expected = expected_token

    @property
    def enabled(self) -> bool:
        return bool(self._expected)

    def check(self, header_value: str | None) -> AuthResult:
        if not self.enabled:
            return AuthResult(False, "disabled")
        provided = extract_bearer(header_value)
        if not provided:
            return AuthResult(False, "missing_token")
        if token_matches(self._expected, provided):
            return AuthResult(True, "")
        return AuthResult(False, "invalid_token")
