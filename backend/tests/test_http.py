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
# Content-type validation
# --------------------------------------------------------------------------


def test_html_error_page_is_refused_even_with_200() -> None:
    """A 200 HTML page is an error page, never a dataset."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, content=b"<html><body>Maintenance</body></html>",
            headers={"content-type": "text/html; charset=utf-8"},
        )

    with make_fetcher(handler) as fetcher:
        with pytest.raises(FetchError, match="HTML"):
            fetcher.get("http://example.com/data")


def test_binary_response_is_refused() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"\x89PNG\r\n", headers={"content-type": "image/png"})

    with make_fetcher(handler) as fetcher:
        with pytest.raises(FetchError, match="binary"):
            fetcher.get("http://example.com/data")


def test_unexpected_media_type_is_refused_when_the_job_declares_one() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"<html>nope</html>", headers={"content-type": "text/html"})

    with make_fetcher(handler) as fetcher:
        with pytest.raises(FetchError, match="HTML"):
            fetcher.get("http://example.com/data", expect_content_types=("application/json",))


def test_declared_media_type_is_accepted() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, content=b'{"ok": true}', headers={"content-type": "application/json; charset=utf-8"}
        )

    with make_fetcher(handler) as fetcher:
        result = fetcher.get(
            "http://example.com/data", expect_content_types=("application/json",)
        )
    assert result.content_type.startswith("application/json")


def test_structured_suffix_variants_of_a_declared_type_are_accepted() -> None:
    """`application/ld+json` and `application/vnd.sdmx.data+csv` are still json/csv."""
    from otra.http import validate_content_type

    validate_content_type("application/ld+json", expect=("application/json",))
    validate_content_type("application/vnd.sdmx.data+csv", expect=("text/csv",))
    validate_content_type("text/csv; charset=utf-8", expect=("text/csv",))
    with pytest.raises(FetchError):
        validate_content_type("application/json", expect=("text/*",))


def test_missing_content_type_is_left_to_the_adapter() -> None:
    """Several providers omit the header; the adapter validates the payload."""
    from otra.http import validate_content_type

    validate_content_type("", expect=("application/json",))
    validate_content_type(None, expect=("application/json",))  # type: ignore[arg-type]


def test_job_specs_carry_content_type_expectations() -> None:
    from otra.catalog import default_jobs, keyed_jobs

    jobs = default_jobs() + keyed_jobs({"fred_api_key": "test-key"})
    by_source = {job.source_id: job for job in jobs}
    assert by_source["world_bank"].content_types == ("application/json", "text/json")
    assert by_source["us_treasury"].content_types[0].startswith("text/csv")
    assert by_source["fred"].content_types == ("application/json",)


# --------------------------------------------------------------------------
# Per-host request pacing
# --------------------------------------------------------------------------


def test_same_host_requests_are_spaced_by_the_configured_interval() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"ok", headers={"content-type": "application/json"})

    clock = {"now": 0.0}
    slept: list[float] = []

    def sleep(seconds: float) -> None:
        slept.append(seconds)
        clock["now"] += seconds

    settings = make_settings(http_host_min_interval_seconds=1.5)
    with Fetcher(
        settings,
        transport=httpx.MockTransport(handler),
        sleep=sleep,
        rng=lambda: 0.5,
        clock=lambda: clock["now"],
    ) as fetcher:
        fetcher.get("http://example.com/a")
        fetcher.get("http://example.com/b")
        fetcher.get("http://other.com/a")  # different host: no coupling

    assert slept == [1.5], f"only the second call to example.com may wait, got {slept}"


def test_pacing_is_skipped_when_disabled() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"ok")

    slept: list[float] = []
    settings = make_settings(http_host_min_interval_seconds=0.0)
    with Fetcher(
        settings,
        transport=httpx.MockTransport(handler),
        sleep=slept.append,
        rng=lambda: 0.5,
    ) as fetcher:
        fetcher.get("http://example.com/a")
        fetcher.get("http://example.com/b")
    assert slept == []


def test_retries_are_paced_too() -> None:
    calls: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) < 2:
            return httpx.Response(503, content=b"busy")
        return httpx.Response(200, content=b"ok")

    slept: list[float] = []
    settings = make_settings(http_host_min_interval_seconds=1.0)
    with Fetcher(
        settings,
        transport=httpx.MockTransport(handler),
        sleep=slept.append,
        rng=lambda: 0.5,
    ) as fetcher:
        assert fetcher.get("http://example.com/data").content == b"ok"
    # Attempt 1 records the host; the retry waits the pacing interval before
    # firing (the backoff sleep is separate and is 0 in these settings).
    assert any(s >= 0.99 for s in slept), slept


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
