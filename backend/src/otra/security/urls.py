"""Outbound URL validation (SSRF protection).

OTRA fetches from a fixed set of documented providers. Any URL that reaches the
network must:

* use HTTPS (unless a test explicitly enables plain HTTP for local fixtures),
* contain no embedded credentials,
* not resolve to a loopback, private, link-local, CGNAT or other internal address,
* be within an optional host allowlist.

DNS is enumerated on every check: `getaddrinfo` returns *all* addresses for the
name and each one is tested, so a host is rejected if it resolves to an
internal address on any of them, not merely on the first.

Scope of the guarantee (reviewed 2026-11-03): the addresses returned here are
recorded on the result but are **not** pinned into the connection — httpx
resolves the name again when it dials. A name whose answer flips between the
check and the connection can therefore still reach an internal address. That
residual window is accepted and recorded in SECURITY.md §12: outbound hosts
come from a fixed, code-reviewed provider allowlist, no request URL is derived
from user input, and pinning would require replacing httpx's transport.
"""

from __future__ import annotations

import ipaddress
import socket
from dataclasses import dataclass
from urllib.parse import urlparse

# IPv6 NAT64 prefixes. These translate to the public IPv4 Internet on
# IPv6-only hosts and are a legitimate path to public providers, so they are
# explicitly permitted despite being marked "reserved" by ipaddress.
# Well-known prefix (RFC 6052) and local-use prefix (RFC 8215).
_ALLOWED_RESERVED_NETWORKS = (
    ipaddress.ip_network("64:ff9b::/96"),
    ipaddress.ip_network("64:ff9b:1::/48"),
)

# Networks that must never be reachable from user-influenced fetches.
_BLOCKED_NETWORKS = [
    ipaddress.ip_network("0.0.0.0/8"),
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("169.254.0.0/16"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("198.18.0.0/15"),
    ipaddress.ip_network("192.0.0.0/24"),
    ipaddress.ip_network("198.51.100.0/24"),
    ipaddress.ip_network("203.0.113.0/24"),
    ipaddress.ip_network("100.64.0.0/10"),
    ipaddress.ip_network("224.0.0.0/4"),
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fc00::/7"),
    ipaddress.ip_network("fe80::/10"),
    ipaddress.ip_network("ff00::/8"),
]


class UrlViolation(ValueError):
    """Raised when an outbound URL fails validation."""


@dataclass(frozen=True)
class ValidatedUrl:
    url: str
    host: str
    addresses: tuple[str, ...]


def _blocked_ip(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return True
    if any(ip in allowed for allowed in _ALLOWED_RESERVED_NETWORKS):
        # NAT64 translation to the public Internet: permitted, not internal.
        return False
    return any(ip in net for net in _BLOCKED_NETWORKS) or ip.is_multicast or ip.is_reserved


def validate_outbound_url(
    url: str,
    *,
    allowed_hosts: frozenset[str] | set[str] | None = None,
    allow_insecure: bool = False,
    resolve: bool = True,
) -> ValidatedUrl:
    """Validate ``url`` and return its host plus resolved addresses.

    Raises :class:`UrlViolation` on any failure. Call this before building a
    request; do not rely on the HTTP client to catch bad destinations.
    """
    if not isinstance(url, str) or not url.strip():
        raise UrlViolation("url must be a non-empty string")
    if len(url) > 2048:
        raise UrlViolation("url exceeds 2048 characters")

    parsed = urlparse(url)
    if parsed.scheme not in ("https", "http"):
        raise UrlViolation(f"unsupported scheme: {parsed.scheme!r}")
    if parsed.scheme == "http" and not allow_insecure:
        raise UrlViolation("plain HTTP is not permitted for outbound requests")
    if parsed.username or parsed.password:
        raise UrlViolation("credentials embedded in the URL are not permitted")
    if not parsed.hostname:
        raise UrlViolation("url has no host")

    host = parsed.hostname.lower()
    if host.endswith(".local") or host == "localhost":
        if not allow_insecure:
            raise UrlViolation(f"internal host rejected: {host}")

    if allowed_hosts is not None and host not in {h.lower() for h in allowed_hosts}:
        raise UrlViolation(f"host not in allowlist: {host}")

    # Reject literal internal IPs before any DNS work.
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal is not None and _blocked_ip(str(literal)):
        raise UrlViolation(f"internal address rejected: {host}")

    addresses: list[str] = []
    if resolve:
        try:
            infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
        except socket.gaierror as exc:
            raise UrlViolation(f"host does not resolve: {host}") from exc
        for info in infos:
            addr = info[4][0]
            addresses.append(addr)
            if _blocked_ip(addr):
                raise UrlViolation(f"host resolves to a blocked address: {host} -> {addr}")

    return ValidatedUrl(url=url, host=host, addresses=tuple(dict.fromkeys(addresses)))
