"""Hardened outbound HTTP client.

Every provider request in OTRA goes through :class:`Fetcher`. That single choke
point enforces the transport policy so no adapter can accidentally weaken it:

* **TLS is always verified** against the ``certifi`` CA bundle. There is no
  parameter to disable it.
* **Every URL is validated** (HTTPS, no credentials, no private/loopback/
  link-local/CGNAT/metadata addresses, optional host allowlist) with DNS
  re-resolution to defeat rebinding.
* **Responses are size-capped** and time-bounded, so a hostile or broken
  endpoint cannot exhaust memory or hang a scheduled run.
* **Retries are bounded and jittered**, and only for transient conditions.
* **Secrets never reach the network in the clear or in logs**: API keys are
  attached as query parameters because the providers require it, but every
  logged/redacted URL strips them, and errors are sanitized before raising.

Testability: the client accepts an ``httpx.MockTransport`` so adapters can be
tested against recorded fixtures without any network access.
"""

from __future__ import annotations

import logging
import random
import ssl
import time
from dataclasses import dataclass
from typing import Callable, Mapping

import certifi
import httpx

from otra.config import Settings, get_settings
from otra.logging_setup import mask_secrets
from otra.security.urls import UrlViolation, validate_outbound_url

logger = logging.getLogger("otra.http")

# Query-parameter names that must never appear in a log or error message.
_SECRET_PARAM_NAMES = (
    "api_key",
    "apikey",
    "key",
    "token",
    "access_token",
    "auth",
    "userid",
    "user_id",
    "subscription-key",
    "client_id",
    "client_secret",
)


class FetchError(RuntimeError):
    """A fetch failed after validation, retries, or response checks.

    The message is pre-sanitized: it never contains a credential.
    """


class FetchRejected(FetchError):
    """The request was refused before reaching the network (SSRF/allowlist)."""


class ResponseTooLarge(FetchError):
    """The response exceeded the configured byte cap."""


#: Media types that are never a provider dataset: an error page rendered as
#: HTML, or a binary body an adapter would misparse as text.
_HTML_MEDIA = ("text/html", "application/xhtml+xml")
_BINARY_PREFIXES = ("image/", "audio/", "video/")
_BINARY_MEDIA = (
    "application/pdf",
    "application/zip",
    "application/gzip",
    "application/x-gzip",
    "application/x-tar",
    "application/x-bzip2",
    "application/protobuf",
    "application/x-protobuf",
    "application/wasm",
    "application/octet-stream",
)


def media_type(content_type: str | None) -> str:
    """The bare media type of a ``Content-Type`` header (parameters dropped)."""
    if not content_type:
        return ""
    return str(content_type).split(";", 1)[0].strip().lower()


def _structured_subtype(value: str) -> str:
    """The payload kind a media type names: ``json``, ``csv``, ``xml``, ..."""
    value = value.lower()
    if "+" in value:
        return value.rsplit("+", 1)[-1]
    return value.split("/", 1)[-1]


def _type_matches(media: str, expected: str) -> bool:
    """Exact match, ``type/*`` wildcard, or the same structured payload kind.

    Providers label the same body differently: ``text/csv``,
    ``application/csv`` and ``application/vnd.sdmx.data+csv`` are all CSV, and
    ``application/ld+json`` is still JSON. Matching on the payload kind keeps
    those legitimate variants working while still refusing a body of a
    different kind (``application/pdf`` can never satisfy ``application/json``).
    """
    expected = str(expected).strip().lower()
    if not media or not expected:
        return False
    if expected.endswith("/*"):
        return media.startswith(expected[:-1])
    if media == expected:
        return True
    return _structured_subtype(media) == _structured_subtype(expected)


def validate_content_type(
    content_type: str | None,
    *,
    expect: tuple[str, ...] = (),
    url: str = "",
    allow_html: bool = False,
) -> None:
    """Refuse an HTML error page or an unexpected body kind.

    A missing ``Content-Type`` is accepted: several providers omit it, and the
    adapters already validate the payload's own shape (JSON structure, CSV
    header, dataset dimensions), which is the stronger check. A *present but
    wrong* type is refused before any adapter parses it, so a 200 HTML error
    page can never be mistaken for a dataset.

    ``allow_html`` is set only by :meth:`Fetcher.get_document` for the external
    research layer, which genuinely wants a web page. Binary bodies are still
    refused there, so an opted-in fetch can never return a PDF or an archive.
    """
    media = media_type(content_type)
    if not media:
        return
    if media in _HTML_MEDIA or media.endswith("+html"):
        if not allow_html:
            raise FetchError(
                f"refusing HTML response from {url or 'provider'}: content type "
                f"{media!r} is an error page, not a dataset"
            )
        return
    if media in _BINARY_MEDIA or any(media.startswith(p) for p in _BINARY_PREFIXES):
        raise FetchError(
            f"refusing binary response from {url or 'provider'}: content type {media!r} "
            "cannot be parsed as an observation dataset"
        )
    if expect and not any(_type_matches(media, e) for e in expect):
        raise FetchError(
            f"unexpected content type from {url or 'provider'}: got {media!r}, "
            f"expected one of {tuple(expect)}"
        )


@dataclass(frozen=True)
class FetchResult:
    """A successful, validated fetch."""

    url: str
    status_code: int
    content: bytes
    content_type: str

    def text(self, encoding: str = "utf-8") -> str:
        return self.content.decode(encoding, errors="replace")

    @property
    def sha256(self) -> str:
        from otra.security.hashing import checksum_bytes

        return checksum_bytes(self.content)


def strip_secret_params(url: str, names: tuple[str, ...] = _SECRET_PARAM_NAMES) -> str:
    """Remove credential-bearing query parameters so a URL is safe to log."""
    from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

    parts = urlsplit(url)
    kept = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k.lower() not in names]
    redacted = [(k, "[REDACTED]") for k, _ in _iter_secret_params(parts.query, names)]
    return urlunsplit(
        (parts.scheme, parts.netloc, parts.path, urlencode(kept + redacted), parts.fragment)
    )


def _iter_secret_params(query: str, names: tuple[str, ...]):
    from urllib.parse import parse_qsl

    for key, value in parse_qsl(query, keep_blank_values=True):
        if key.lower() in names and value:
            yield key, value


def _is_transient(status_code: int) -> bool:
    """429 and 5xx are worth retrying; 4xx are not."""
    return status_code == 429 or status_code >= 500


class Fetcher:
    """Thread-safe-ish, policy-enforcing HTTP client for provider fetches."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        transport: httpx.BaseTransport | None = None,
        allowed_hosts: set[str] | frozenset[str] | None = None,
        sleep: Callable[[float], None] = time.sleep,
        rng: Callable[[], float] = random.random,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.settings = settings or get_settings()
        self._allowed_hosts = set(allowed_hosts) if allowed_hosts is not None else None
        self._sleep = sleep
        self._rng = rng
        self._clock = clock
        #: Last request start per host, so pacing never couples unrelated hosts.
        self._last_request_at: dict[str, float] = {}

        # certifi is mandatory: the system store failed to verify some provider
        # certs in this environment (see BACKEND_00). Building the context
        # explicitly (rather than passing verify=<path>) keeps the CA bundle
        # inspectable and avoids httpx's deprecated string form.
        self.ssl_context = ssl.create_default_context(cafile=certifi.where())
        self._client = httpx.Client(
            transport=transport,
            timeout=httpx.Timeout(self.settings.http_timeout_seconds),
            follow_redirects=False,  # redirects can bypass host allowlists
            verify=self.ssl_context,
            headers={"User-Agent": self.settings.http_user_agent},
        )

    def __enter__(self) -> Fetcher:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        self._client.close()

    # -- public API -----------------------------------------------------

    def get(
        self,
        url: str,
        *,
        params: Mapping[str, str | int] | None = None,
        headers: Mapping[str, str] | None = None,
        expect_content_types: tuple[str, ...] = (),
        allow_html: bool = False,
        follow_redirects: bool = False,
        max_redirects: int = 3,
        max_bytes: int | None = None,
    ) -> FetchResult:
        """Fetch ``url`` and return the validated body.

        Raises :class:`FetchRejected` if the destination is not permitted,
        :class:`FetchError` for transport/status/content-type failures, and
        :class:`ResponseTooLarge` if the body exceeds the configured cap.

        Redirects stay refused by default because a redirect can bypass a host
        allowlist. ``follow_redirects=True`` is opt-in and re-validates every
        hop through the same :func:`validate_outbound_url` policy, so a public
        link that bounces to a private address is still rejected.
        """
        from urllib.parse import urlencode, urljoin, urlsplit, urlunsplit

        # Attach params before validation so the validated URL is the real one.
        if params:
            parts = urlsplit(url)
            query = urlencode(sorted((str(k), str(v)) for k, v in params.items()))
            existing = parts.query
            url = urlunsplit(
                (parts.scheme, parts.netloc, parts.path, f"{existing}&{query}" if existing else query, parts.fragment)
            )

        allow_insecure = self.settings.allow_insecure_urls
        byte_cap = int(max_bytes or self.settings.http_max_bytes)
        attempts = self.settings.http_retries + 1
        last_error = "unknown error"
        attempt = 0
        hops = 0

        while True:
            safe_url = strip_secret_params(url)
            try:
                validate_outbound_url(
                    url,
                    allowed_hosts=self._allowed_hosts,
                    allow_insecure=allow_insecure,
                )
            except UrlViolation as exc:
                # The exception may quote the URL; sanitize before propagating.
                raise FetchRejected(f"request refused: {mask_secrets(str(exc))}") from None

            # Host-specific pacing: two jobs that hit the same provider are
            # spaced by the configured interval, so a run can never burst a
            # host's rate limit. Retries are paced too. Different hosts are
            # independent, so one slow provider never slows the others.
            self._pace(url)
            try:
                response = self._request(url, headers=headers)
            except httpx.TimeoutException:
                last_error = "request timed out"
                attempt += 1
                if attempt < attempts:
                    self._backoff(attempt - 1)
                    continue
                break
            except httpx.TransportError as exc:
                last_error = f"transport error: {type(exc).__name__}"
                attempt += 1
                if attempt < attempts:
                    self._backoff(attempt - 1)
                    continue
                break

            if follow_redirects and 300 <= response.status_code < 400:
                location = response.headers.get("location", "")
                if location:
                    hops += 1
                    if hops > max_redirects:
                        raise FetchError(
                            f"too many redirects (more than {max_redirects}) from {safe_url}"
                        )
                    target = urljoin(url, location)
                    if target.rstrip("/") == url.rstrip("/"):
                        raise FetchError(f"redirect loop at {safe_url}")
                    logger.debug(
                        "http.redirect hop=%d from=%s to=%s",
                        hops,
                        safe_url,
                        strip_secret_params(target),
                    )
                    url = target
                    continue

            if _is_transient(response.status_code):
                last_error = f"HTTP {response.status_code}"
                attempt += 1
                if attempt < attempts:
                    self._backoff(attempt - 1, retry_after=response.headers.get("Retry-After"))
                    continue
                # Final attempt: fall through to the exhausted-attempts
                # error so the caller can tell a retried source failure
                # apart from a single rejected request.
                break

            if response.status_code >= 400:
                raise FetchError(
                    f"HTTP {response.status_code} from {safe_url}"
                )

            # A redirect that was not opted into can never be satisfied, so it
            # is a hard failure rather than an empty body an adapter might
            # mistake for a valid, if empty, dataset.
            if 300 <= response.status_code < 400:
                location = response.headers.get("location", "")
                raise FetchError(
                    f"HTTP {response.status_code} redirect from {safe_url} "
                    f"to {strip_secret_params(location) if location else '<missing location>'} "
                    "is not followed"
                )

            content = response.content
            if len(content) > byte_cap:
                raise ResponseTooLarge(
                    f"response from {safe_url} is {len(content)} bytes, "
                    f"exceeding the {byte_cap} byte cap"
                )

            content_type = response.headers.get("content-type", "")
            # Refuse an HTML error page or an unexpected binary body before
            # any adapter gets the bytes.
            validate_content_type(
                content_type,
                expect=expect_content_types,
                url=safe_url,
                allow_html=allow_html,
            )

            return FetchResult(
                url=safe_url,
                status_code=response.status_code,
                content=content,
                content_type=content_type,
            )

        raise FetchError(f"fetch failed for {safe_url} after {attempts} attempts: {last_error}")

    def get_document(
        self,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
        max_redirects: int = 3,
        max_bytes: int = 2_000_000,
    ) -> FetchResult:
        """Fetch a human-readable page for the external research layer.

        Same policy as :meth:`get` — HTTPS, DNS-validated against private
        ranges on every hop, bounded size, bounded retries — but HTML is the
        expected body instead of a failure. Binary bodies are still refused.
        """
        return self.get(
            url,
            headers=headers,
            expect_content_types=("text/html", "text/plain", "application/xhtml+xml"),
            allow_html=True,
            follow_redirects=True,
            max_redirects=max_redirects,
            max_bytes=max_bytes,
        )

    # -- internals ------------------------------------------------------

    def _pace(self, url: str) -> None:
        """Sleep until this host's minimum inter-request gap has elapsed."""
        interval = float(getattr(self.settings, "http_host_min_interval_seconds", 0.0) or 0.0)
        if interval <= 0:
            return
        from urllib.parse import urlsplit

        host = (urlsplit(url).hostname or "").lower()
        if not host:
            return
        now = self._clock()
        last = self._last_request_at.get(host)
        if last is not None:
            remaining = interval - (now - last)
            if remaining > 0:
                self._sleep(remaining)
                now = self._clock()
        self._last_request_at[host] = now

    def _request(self, url: str, *, headers: Mapping[str, str] | None) -> httpx.Response:
        # Stream so the size cap can be enforced without buffering a huge body
        # in memory first.
        with self._client.stream("GET", url, headers=dict(headers or {})) as response:
            max_bytes = self.settings.http_max_bytes
            chunks: list[bytes] = []
            total = 0
            for chunk in response.iter_bytes():
                total += len(chunk)
                if total > max_bytes:
                    raise ResponseTooLarge(
                        f"response exceeds the {max_bytes} byte cap"
                    )
                chunks.append(chunk)
            # NB: the body is already fully buffered in ``chunks`` by
            # ``iter_bytes`` above. Calling ``response.read()`` here would try
            # to re-read a consumed stream and raise ``StreamConsumed`` - a bug
            # only a real (non-mocked) request exposes.
            # ``iter_bytes`` above transparently decodes the transfer content
            # coding (gzip/deflate/br), so ``chunks`` holds *decompressed* bytes.
            # The synthetic Response we build must not advertise the original
            # ``content-encoding``, or a later ``.content``/``.read`` would try
            # to decompress already-decoded bytes and fail with "incorrect
            # header check". We therefore drop the coding and length headers and
            # let httpx recompute the length from the real bytes.
            headers = {
                k: v
                for k, v in response.headers.items()
                if k.lower() not in {"content-encoding", "content-length", "transfer-encoding"}
            }
            return httpx.Response(
                status_code=response.status_code,
                headers=headers,
                content=b"".join(chunks),
                request=response.request,
            )

    def _backoff(self, attempt: int, *, retry_after: str | None = None) -> None:
        base = self.settings.http_backoff_seconds
        if retry_after:
            try:
                delay = min(float(retry_after), 60.0)
                self._sleep(delay)
                return
            except ValueError:
                pass
        delay = base * (2**attempt) * (0.5 + self._rng())
        self._sleep(min(delay, 60.0))
