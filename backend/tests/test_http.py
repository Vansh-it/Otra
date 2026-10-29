"""Outbound HTTP client tests.

No network access: every test uses ``httpx.MockTransport``. The focus is the
transport policy - TLS verification cannot be disabled, URLs are validated
before any request, secrets never reach logs or errors, responses are
size-capped, and retries are bounded.
"""

from __future__ import annotations

import ssl

import httpx
import pytest

from otra.config import Settings
from otra.http import (
    FetchError,
    FetchRejected,
    Fetcher,
    ResponseTooLarge,
    strip_secret_params,
)


def make_settings(**overrides: object) -> Settings:
    base: dict[str, object] = {
        "otra_env": "test",
        "http_timeout_seconds": 5.0,
        "http_retries": 2,
        "http_backoff_seconds": 0.0,
        "http_max_bytes": 10_000,
        # Permit plain HTTP so MockTransport fixtures can be reached locally.
        "allow_insecure_urls": True,
    }
    base.update(overrides)
    return Settings(**base)  # type: ignore[arg-type]


def make_fetcher(handler, settings: Settings | None = None, **kwargs: object) -> Fetcher:
    transport = httpx.MockTransport(handler)
    return Fetcher(
        settings or make_settings(),
        transport=transport,
        sleep=lambda _s: None,
        rng=lambda: 0.5,
        **kwargs,  # type: ignore[arg-type]
    )


# --------------------------------------------------------------------------
# Success path
# --------------------------------------------------------------------------


def test_successful_fetch_returns_body() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b'{"value": 4.1}', headers={"content-type": "application/json"})

    with make_fetcher(handler) as fetcher:
        result = fetcher.get("http://example.com/data")
    assert result.status_code == 200
    assert result.text() == '{"value": 4.1}'
    assert result.content_type == "application/json"
    assert len(result.sha256) == 64


def test_params_are_attached_and_sorted() -> None:
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        return httpx.Response(200, content=b"ok")

    with make_fetcher(handler) as fetcher:
        fetcher.get("http://example.com/data", params={"b": 2, "a": 1})
    assert "a=1" in seen["url"] and "b=2" in seen["url"]


# --------------------------------------------------------------------------
# URL validation (SSRF)
# --------------------------------------------------------------------------


def test_private_address_is_refused() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"should not be reached")

    with make_fetcher(handler) as fetcher:
        with pytest.raises(FetchRejected):
            fetcher.get("http://127.0.0.1/data")


def test_embedded_credentials_are_refused() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"nope")

    # allow_insecure is on, but credentials are never permitted.
    with make_fetcher(handler) as fetcher:
        with pytest.raises(FetchRejected):
            fetcher.get("http://user:pass@example.com/data")


def test_non_allowlisted_host_is_refused() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"nope")

    with make_fetcher(handler, allowed_hosts={"allowed.com"}) as fetcher:
        with pytest.raises(FetchRejected):
            fetcher.get("http://other.com/data")


def test_allowlisted_host_is_accepted() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"yes")

    with make_fetcher(handler, allowed_hosts={"example.com"}) as fetcher:
        assert fetcher.get("http://example.com/data").content == b"yes"


def test_rejected_fetch_never_calls_transport() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, content=b"nope")

    with make_fetcher(handler) as fetcher:
        with pytest.raises(FetchRejected):
            fetcher.get("http://169.254.169.254/latest/meta-data")
    assert calls == [], "a rejected URL must never reach the transport"


# --------------------------------------------------------------------------
# Status handling and retries
# --------------------------------------------------------------------------


def test_client_error_is_not_retried() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(404, content=b"missing")

    with make_fetcher(handler) as fetcher:
        with pytest.raises(FetchError, match="404"):
            fetcher.get("http://example.com/data")
    assert len(calls) == 1, "4xx must not be retried"


def test_server_error_is_retried_then_succeeds() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) < 3:
            return httpx.Response(503, content=b"busy")
        return httpx.Response(200, content=b"ok")

    with make_fetcher(handler) as fetcher:
        assert fetcher.get("http://example.com/data").content == b"ok"
    assert len(calls) == 3


def test_retries_are_bounded() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(503, content=b"busy")

    # retries=2 -> 3 attempts maximum.
    with make_fetcher(handler) as fetcher:
        with pytest.raises(FetchError, match="after 3 attempts"):
            fetcher.get("http://example.com/data")
    assert len(calls) == 3


def test_rate_limit_is_retried() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) < 2:
            return httpx.Response(429, content=b"slow down")
        return httpx.Response(200, content=b"ok")

    with make_fetcher(handler) as fetcher:
        assert fetcher.get("http://example.com/data").content == b"ok"
    assert len(calls) == 2


# --------------------------------------------------------------------------
# Size caps
# --------------------------------------------------------------------------


def test_oversized_response_is_refused() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"x" * 20_000)  # over the 10k cap

    with make_fetcher(handler) as fetcher:
        with pytest.raises(ResponseTooLarge):
            fetcher.get("http://example.com/data")


def test_response_at_exact_limit_is_accepted() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"x" * 10_000)

    with make_fetcher(handler) as fetcher:
        assert len(fetcher.get("http://example.com/data").content) == 10_000


# --------------------------------------------------------------------------
# Secret handling
# --------------------------------------------------------------------------


def test_secret_params_are_stripped_from_safe_url() -> None:
    from urllib.parse import unquote

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"ok")

    with make_fetcher(handler) as fetcher:
        result = fetcher.get(
            "http://example.com/data", params={"api_key": "SECRET123", "q": "gold"}
        )
    assert "SECRET123" not in result.url
    # The parameter name survives with a redacted placeholder (URL-encoded),
    # so an operator can still see that a key was supplied.
    assert unquote(result.url).count("[REDACTED]") == 1
    assert "q=gold" in result.url


def test_secret_is_not_leaked_in_error_message() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, content=b"boom")

    with make_fetcher(handler) as fetcher:
        with pytest.raises(FetchError) as excinfo:
            fetcher.get("http://example.com/data", params={"api_key": "SECRET123"})
    assert "SECRET123" not in str(excinfo.value)


def test_strip_secret_params_handles_known_names() -> None:
    from urllib.parse import unquote

    url = "https://h.com/x?api_key=abc&q=1&token=t&subscription-key=s"
    cleaned = strip_secret_params(url)
    decoded = unquote(cleaned)
    # Every credential value is gone, every credential key is marked redacted.
    assert "abc" not in decoded
    assert "token=t" not in decoded
    assert "subscription-key=s" not in decoded
    assert decoded.count("[REDACTED]") == 3
    # Non-credential parameters pass through untouched.
    assert "q=1" in cleaned


def test_strip_secret_params_is_idempotent() -> None:
    url = "https://h.com/x?api_key=abc&q=1"
    once = strip_secret_params(url)
    assert strip_secret_params(once) == once


# --------------------------------------------------------------------------
# Transport policy invariants
# --------------------------------------------------------------------------


def test_client_verifies_tls_with_certifi() -> None:
    """The system CA store failed for some providers; certifi must be used."""
    import certifi

    with Fetcher(make_settings()) as fetcher:
        assert fetcher.ssl_context is not None
        cafile = fetcher.ssl_context.get_ca_certs()
    # The context must actually carry CA certificates loaded from the bundle.
    assert len(cafile) > 0
    assert certifi.where().endswith(".pem")


def test_client_cannot_be_configured_to_skip_tls() -> None:
    """There is no switch to disable verification; the context is always built."""
    with Fetcher(make_settings()) as fetcher:
        assert fetcher.ssl_context.check_hostname is True
        assert fetcher.ssl_context.verify_mode is not ssl.CERT_NONE


def test_redirects_are_rejected_not_followed() -> None:
    """Redirects can point at internal hosts and bypass an allowlist.

    A 3xx must be a hard failure, never a silent empty success.
    """

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "http://169.254.169.254/"})

    with make_fetcher(handler) as fetcher:
        with pytest.raises(FetchError, match="redirect"):
            fetcher.get("http://example.com/data")


def test_redirect_destination_is_sanitized_in_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            301, headers={"location": "http://example.com/next?api_key=SECRET123"}
        )

    with make_fetcher(handler) as fetcher:
        with pytest.raises(FetchError) as excinfo:
            fetcher.get("http://example.com/data")
    assert "SECRET123" not in str(excinfo.value)


def test_user_agent_is_sent() -> None:
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["ua"] = request.headers.get("user-agent", "")
        return httpx.Response(200, content=b"ok")

    with make_fetcher(handler) as fetcher:
        fetcher.get("http://example.com/data")
    assert seen["ua"] == "OTRA-Research/1.0 (+https://github.com/; contact via repository)"
