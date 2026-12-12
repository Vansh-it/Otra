"""News refresh orchestration.

A refresh is failure-isolated from the financial pipeline:

    fetch feeds -> normalise -> cluster -> classify -> rank -> build edition
              -> validate -> publish -> index

If every feed fails, or the edition fails validation, the last good edition and
``latest.json`` remain untouched and ``status.json`` records the failure. A
partial feed failure still publishes, because the edition reports which sources
were unavailable and how fresh the surviving reporting is.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from otra.config import Settings, get_settings
from otra.http import Fetcher
from otra_ai.snapshot import SnapshotView

from .classify import classify
from .cluster import RawItem, canonical_url, cluster_items, title_tokens
from .editorial import build_edition
from .feed import fetch_all
from .images import ImageService
from .sources import ALL_FEEDS, FeedSource
from .store import PublishResult, latest_summary, publish_edition, record_status

log = logging.getLogger(__name__)

MAX_ITEMS_PER_FEED = 80
MIN_RELEVANCE = 0.25


@dataclass
class RefreshReport:
    ok: bool
    edition_id: str | None = None
    stories: int = 0
    words: int = 0
    items: int = 0
    clusters: int = 0
    feeds_ok: int = 0
    feeds_failed: int = 0
    reason: str | None = None
    feed_status: list[dict[str, Any]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "editionId": self.edition_id,
            "stories": self.stories,
            "words": self.words,
            "items": self.items,
            "clusters": self.clusters,
            "feedsOk": self.feeds_ok,
            "feedsFailed": self.feeds_failed,
            "reason": self.reason,
            "feeds": self.feed_status,
        }


def build_raw_items(items: Iterable[Any]) -> list[RawItem]:
    prepared: list[RawItem] = []
    for item in items:
        classification = classify(item)
        if classification.relevance < MIN_RELEVANCE:
            continue
        url = canonical_url(item.url)
        if not url:
            continue
        prepared.append(
            RawItem(
                item=item,
                classification=classification,
                canonical_url=url,
                tokens=title_tokens(item.title),
            )
        )
    return prepared


def refresh_edition(
    *,
    root: Path,
    snapshot: SnapshotView | None = None,
    settings: Settings | None = None,
    sources: Iterable[FeedSource] | None = None,
    now: datetime | None = None,
    min_words: int = 1200,
    max_briefs: int | None = None,
    images: bool = True,
    image_limit: int | None = None,
) -> RefreshReport:
    now = now or datetime.now(timezone.utc)
    settings = settings or get_settings()
    snapshot = snapshot or SnapshotView()
    sources = tuple(sources or ALL_FEEDS)

    try:
        with Fetcher(settings) as fetcher:
            results = fetch_all(fetcher, sources, now=now)
    except Exception as exc:  # noqa: BLE001 - a refresh must never crash the pipeline
        log.exception("news refresh could not start")
        record_status(root, ok=False, reason=f"fetcher unavailable: {type(exc).__name__}")
        return RefreshReport(ok=False, reason="fetcher_unavailable")

    feed_status = [result.as_status() for result in results]
    feeds_ok = sum(1 for result in results if result.ok)
    feeds_failed = len(results) - feeds_ok
    if feeds_ok == 0:
        record_status(root, ok=False, reason="every feed failed", feed_status=feed_status)
        log.warning("news refresh: every feed failed; keeping the last good edition")
        return RefreshReport(
            ok=False,
            reason="all_feeds_failed",
            feeds_ok=0,
            feeds_failed=feeds_failed,
            feed_status=feed_status,
        )

    items = [
        item
        for result in results
        if result.ok
        for item in result.items[:MAX_ITEMS_PER_FEED]
    ]
    prepared = build_raw_items(items)
    if not prepared:
        record_status(
            root, ok=False, reason="no financially relevant items", feed_status=feed_status, items=len(items)
        )
        return RefreshReport(
            ok=False,
            reason="no_relevant_items",
            items=len(items),
            feeds_ok=feeds_ok,
            feeds_failed=feeds_failed,
            feed_status=feed_status,
        )

    clusters = cluster_items(prepared)
    edition_id = now.strftime("%Y-%m-%dT%H%M%SZ")

    try:
        edition = build_edition(
            clusters,
            snapshot,
            edition_id=edition_id,
            published_at=now,
            feed_status=feed_status,
            min_words=min_words,
        )
        if max_briefs is not None:
            # Retained for tests and editor overrides; the builder already caps.
            edition["editorBriefing"] = edition.get("editorBriefing") or ""
        if images:
            try:
                ImageService(root=root).enrich_edition(edition, limit=image_limit)
            except Exception as exc:  # noqa: BLE001 - imagery must not block publication
                log.warning("news imagery unavailable: %s", type(exc).__name__)
                edition.setdefault("provenance", {})["images"] = {
                    "provider": "Wikimedia Commons",
                    "selected": 0,
                    "withoutImage": len(edition.get("stories") or []),
                    "errors": 1,
                    "note": "Image enrichment failed; text remains available. No placeholder image was inserted.",
                }
        published: PublishResult = publish_edition(edition, root, min_words=min_words)
    except ValueError as exc:
        log.warning("news edition rejected: %s", exc)
        record_status(
            root,
            ok=False,
            reason=str(exc)[:400],
            feed_status=feed_status,
            items=len(items),
            clusters=len(clusters),
        )
        return RefreshReport(
            ok=False,
            reason="edition_rejected",
            items=len(items),
            clusters=len(clusters),
            feeds_ok=feeds_ok,
            feeds_failed=feeds_failed,
            feed_status=feed_status,
        )
    except Exception as exc:  # noqa: BLE001
        log.exception("news edition could not be published")
        record_status(
            root,
            ok=False,
            reason=f"publish failed: {type(exc).__name__}",
            feed_status=feed_status,
        )
        return RefreshReport(
            ok=False,
            reason="publish_failed",
            feeds_ok=feeds_ok,
            feeds_failed=feeds_failed,
            feed_status=feed_status,
        )

    record_status(
        root,
        ok=True,
        edition_id=published.id,
        feed_status=feed_status,
        items=len(items),
        clusters=len(clusters),
    )
    log.info(
        "news edition %s published: %d stories, %d words, %d/%d feeds",
        published.id,
        published.stories,
        published.words,
        feeds_ok,
        len(results),
    )
    return RefreshReport(
        ok=True,
        edition_id=published.id,
        stories=published.stories,
        words=published.words,
        items=len(items),
        clusters=len(clusters),
        feeds_ok=feeds_ok,
        feeds_failed=feeds_failed,
        feed_status=feed_status,
    )


def news_status(root: Path) -> dict[str, Any]:
    latest = latest_summary(root)
    try:
        status = __import__("json").loads((root / "status.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        status = None
    return {"latest": latest, "lastAttempt": status}
