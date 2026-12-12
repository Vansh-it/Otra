"""Feed retrieval and safe parsing.

Retrieval goes through :class:`otra.http.Fetcher`, so every request inherits the
project's TLS verification, URL validation, SSRF protection, size cap, bounded
retries and host pacing. Parsing uses the standard library with an explicit
DOCTYPE/ENTITY refusal: news XML is untrusted input and must not be able to
expand entities or load external resources.

Nothing here writes to disk or to the edition. It returns normalised records;
classification, clustering and ranking happen in their own modules.
"""

from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Iterable
from urllib.parse import urlsplit

from otra.http import Fetcher, FetchError

from .sources import FeedSource

_TAG = re.compile(r"<[^>]+>")
_SPACE = re.compile(r"\s+")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_MAX_TITLE = 300
_MAX_SUMMARY = 700
_MAX_URL = 1200

#: Feed bodies are XML. Some servers label RSS as generic text; all are still
#: parsed as XML here. HTML is refused by the Fetcher itself.
FEED_CONTENT_TYPES = (
    "application/rss+xml",
    "application/atom+xml",
    "application/xml",
    "application/rdf+xml",
    "text/xml",
    "application/octet-stream",
)

_FEED_DATE_FALLBACK_HOURS = 72


def clean_text(value: str | None, limit: int) -> str:
    if not value:
        return ""
    text = html.unescape(value)
    text = _TAG.sub(" ", text)
    text = _CONTROL.sub(" ", text)
    return _SPACE.sub(" ", text).strip()[:limit]


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower()


def _child_text(node: ET.Element, names: Iterable[str]) -> str:
    wanted = {name.lower() for name in names}
    for child in list(node):
        if _local(child.tag) in wanted and child.text:
            return child.text
    return ""


def _link(node: ET.Element) -> str:
    """RSS <link> text, Atom <link href>, or RDF <link>."""
    for child in list(node):
        if _local(child.tag) != "link":
            continue
        href = child.get("href")
        if href:
            rel = (child.get("rel") or "alternate").lower()
            if rel == "alternate":
                return href.strip()
            continue
        if child.text and child.text.strip():
            return child.text.strip()
    return ""


def parse_date(value: str | None, *, fallback: datetime | None = None) -> datetime | None:
    raw = (value or "").strip()
    if not raw:
        return fallback
    try:
        parsed = parsedate_to_datetime(raw)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except (TypeError, ValueError, IndexError):
        pass
    try:
        normalised = raw.replace("Z", "+00:00")
        parsed = datetime.fromisoformat(normalised)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except ValueError:
        return fallback


def safe_url(value: str) -> str:
    url = (value or "").strip()
    if not url or len(url) > _MAX_URL:
        return ""
    try:
        parts = urlsplit(url)
    except ValueError:
        return ""
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return ""
    if parts.username or parts.password:
        return ""
    return url


@dataclass
class FeedItem:
    source_id: str
    source_name: str
    tier: int
    region: str
    title: str
    url: str
    summary: str
    published_at: datetime
    retrieved_at: datetime
    official: bool = False
    categories: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, object]:
        return {
            "sourceId": self.source_id,
            "sourceName": self.source_name,
            "tier": self.tier,
            "region": self.region,
            "official": self.official,
            "title": self.title,
            "url": self.url,
            "summary": self.summary,
            "publishedAt": self.published_at.isoformat(),
            "retrievedAt": self.retrieved_at.isoformat(),
            "categories": list(self.categories),
        }


@dataclass
class FeedResult:
    source: FeedSource
    items: list[FeedItem] = field(default_factory=list)
    ok: bool = True
    error: str | None = None
    fetched_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def as_status(self) -> dict[str, object]:
        return {
            "id": self.source.id,
            "name": self.source.name,
            "url": self.source.url,
            "ok": self.ok,
            "items": len(self.items),
            "error": self.error,
            "fetchedAt": self.fetched_at.isoformat(),
        }


def parse_feed(
    body: bytes,
    source: FeedSource,
    *,
    retrieved_at: datetime | None = None,
    now: datetime | None = None,
) -> list[FeedItem]:
    """Parse one RSS/Atom/RDF body into normalised items.

    A malformed feed raises ``ValueError``; the caller records the source as
    failed and keeps the last good edition. Individual malformed items are
    skipped rather than failing the whole feed.
    """
    if not body or len(body) > 5_000_000:
        raise ValueError("feed body is empty or implausibly large")
    head = body[:4096].lower()
    if b"<!doctype" in head or b"<!entity" in head:
        raise ValueError("feed contains a DOCTYPE/ENTITY declaration")

    try:
        root = ET.fromstring(body)
    except ET.ParseError as exc:
        raise ValueError(f"feed is not valid XML: {exc}") from exc

    retrieved = retrieved_at or datetime.now(timezone.utc)
    reference = now or retrieved
    channel_title = ""
    items: list[ET.Element] = []
    for node in root.iter():
        name = _local(node.tag)
        if name == "title" and not channel_title:
            channel_title = clean_text(node.text, _MAX_TITLE)
        if name in ("item", "entry"):
            items.append(node)

    parsed: list[FeedItem] = []
    seen_urls: set[str] = set()
    for node in items:
        title = clean_text(_child_text(node, ("title",)), _MAX_TITLE)
        url = safe_url(_link(node))
        if not title or not url or url in seen_urls:
            continue
        summary = clean_text(
            _child_text(node, ("description", "summary", "content", "encoded")),
            _MAX_SUMMARY,
        )
        published = parse_date(
            _child_text(node, ("pubdate", "published", "updated", "date", "modified")),
            fallback=None,
        )
        # A feed without dates is still usable, but an item dated in the future
        # is clamped: a publisher clock error must not make stale copy look new.
        if published is None:
            published = reference - timedelta(hours=_FEED_DATE_FALLBACK_HOURS)
        if published > reference + timedelta(hours=6):
            published = reference
        categories = tuple(
            clean_text(child.text, 80)
            for child in list(node)
            if _local(child.tag) == "category" and child.text
        )[:6]
        seen_urls.add(url)
        parsed.append(
            FeedItem(
                source_id=source.id,
                source_name=source.name if not channel_title else source.name,
                tier=source.tier,
                region=source.region,
                title=title,
                url=url,
                summary=summary,
                published_at=published,
                retrieved_at=retrieved,
                official=source.official,
                categories=categories,
            )
        )
    return parsed


def fetch_feed(fetcher: Fetcher, source: FeedSource, *, now: datetime | None = None) -> FeedResult:
    """Fetch and parse one feed. Never raises for a provider failure."""
    retrieved = datetime.now(timezone.utc)
    try:
        result = fetcher.get(source.url, expect_content_types=FEED_CONTENT_TYPES)
        items = parse_feed(result.content, source, retrieved_at=retrieved, now=now)
    except (FetchError, ValueError) as exc:
        return FeedResult(
            source=source,
            ok=False,
            error=clean_text(str(exc), 240),
            fetched_at=retrieved,
        )
    if not items:
        return FeedResult(
            source=source,
            ok=False,
            error="feed contained no usable items",
            fetched_at=retrieved,
        )
    return FeedResult(source=source, items=items, fetched_at=retrieved)


def fetch_all(
    fetcher: Fetcher,
    sources: Iterable[FeedSource],
    *,
    now: datetime | None = None,
) -> list[FeedResult]:
    """Fetch feeds sequentially. Each failure is isolated."""
    return [fetch_feed(fetcher, source, now=now) for source in sources]
