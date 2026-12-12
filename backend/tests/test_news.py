"""OTRA Times pipeline tests.

No network is used. Feed parsing runs on fixed bytes, clustering on synthetic
items, and the historical archive on the published snapshot. The edition test
reads the committed edition and re-runs every validation rule against it.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from otra_ai.snapshot import SnapshotView
from otra_news.classify import classify
from otra_news.cluster import canonical_url, cluster_items
from otra_news.editorial import _series_for_topic, edition_word_count, validate_edition
from otra_news.feed import FeedItem, parse_feed
from otra_news.history import build_history_archive
from otra_news.sources import FeedSource
from otra_news.store import read_latest

BACKEND = Path(__file__).resolve().parents[1]
TIMES_ROOT = BACKEND / "snapshots" / "times"

SOURCE = FeedSource(
    id="test-central-bank",
    name="Test Central Bank",
    url="https://example.org/feed.xml",
    tier=1,
    region="north-america",
    topics=("central-banks",),
    official=True,
)


def rss(*items: str) -> bytes:
    return (
        '<?xml version="1.0" encoding="utf-8"?><rss version="2.0"><channel>'
        "<title>Test</title>"
        + "".join(items)
        + "</channel></rss>"
    ).encode()


def item(title: str, link: str, description: str = "A policy decision.") -> str:
    return (
        f"<item><title>{title}</title><link>{link}</link>"
        f"<description>{description}</description>"
        "<pubDate>Sat, 14 Nov 2026 12:00:00 GMT</pubDate></item>"
    )


def test_parse_feed_normalises_rss_items() -> None:
    body = rss(
        item(
            "Federal Reserve holds rates steady",
            "https://example.org/a?utm_source=x",
            "The FOMC left the policy rate unchanged.",
        )
    )
    items = parse_feed(body, SOURCE, now=datetime(2026, 11, 15, tzinfo=timezone.utc))
    assert len(items) == 1
    assert items[0].source_id == SOURCE.id
    assert items[0].title == "Federal Reserve holds rates steady"
    assert items[0].summary.startswith("The FOMC")


def test_parse_feed_rejects_doctype_and_entities() -> None:
    for body in (b'<!DOCTYPE rss><rss version="2.0"></rss>', b"<rss>&xxe;</rss>"):
        try:
            parse_feed(body, SOURCE)
        except ValueError:
            continue
        raise AssertionError("unsafe XML should be rejected")


def test_canonical_url_strips_tracking_only() -> None:
    assert (
        canonical_url("https://www.example.org/story/?utm_source=x&id=7#top")
        == "https://example.org/story?id=7"
    )


def test_cluster_merges_same_event_and_keeps_every_source() -> None:
    from otra_news.cluster import RawItem, story_key

    now = datetime(2026, 11, 15, tzinfo=timezone.utc)
    titles = [
        "ECB raises interest rates by 25 basis points",
        "ECB raises interest rates 25 basis points as inflation persists",
    ]
    raw = []
    for index, title in enumerate(titles):
        feed_item = FeedItem(
            source_id=f"source-{index}",
            source_name=f"Source {index}",
            tier=1,
            title=title,
            url=f"https://example{index}.org/story",
            summary="The European Central Bank raised its policy rate.",
            published_at=now,
            retrieved_at=now,                region="europe",
                official=index == 0,
        )
        raw.append(
            RawItem(
                item=feed_item,
                classification=classify(feed_item),
                canonical_url=canonical_url(feed_item.url),
                tokens=set(title.lower().replace(":", "").split()),
            )
        )
    clusters = cluster_items(raw, window_hours=72)
    assert len(clusters) == 1
    assert len(clusters[0].items) == 2
    assert story_key(titles[0], raw[0].item.url)


def test_history_archive_is_retrospective_and_complete() -> None:
    archive = build_history_archive(SnapshotView())
    coverage = archive["coverage"]
    assert coverage["firstYear"] == 1900
    assert coverage["earliestAnnualData"] and coverage["earliestAnnualData"] >= 1948
    assert len(archive["years"]) == coverage["lastYear"] - 1900 + 1
    assert len(archive["events"]) >= 18
    for year in archive["years"]:
        assert year["isRetrospective"] is True
        assert year["originalEdition"] is False
        assert year["headline"]
        assert year["coverage"] in {
            "data-and-events",
            "data-only",
            "events-only",
            "chronology-only",
        }
        if not year["events"] and year["indicators"]:
            assert year["coverage"] == "data-only"
    health = [event for event in archive["events"] if event["healthCrisis"]]
    assert health, "the archive must include a health emergency dossier"


def test_published_edition_passes_every_validation_rule() -> None:
    edition = read_latest(TIMES_ROOT)
    assert edition is not None, "run `python -m otra_news refresh` first"
    assert edition["kind"] == "live"
    assert edition["status"] == "current"
    assert edition_word_count(edition) >= 1200
    assert len(edition["stories"]) >= 20
    assert validate_edition(edition, min_words=1200) == []
    for story in edition["stories"]:
        assert story["sources"], story["slug"]
        assert story["paragraphs"]
        if story["chart"]:
            assert story["chart"]["points"], story["slug"]
            assert story["chart"]["source"], story["slug"]
    assert (TIMES_ROOT / "manifest.json").exists()


def test_charts_only_use_series_the_story_region_can_defend() -> None:
    # A rupee story must not inherit the US federal funds rate.
    assert _series_for_topic("interest-rates", "india") is None
    assert _series_for_topic("markets", "india") is None
    # Matching regional series are used where they exist.
    assert _series_for_topic("inflation", "india") == "in.inflation"
    assert _series_for_topic("growth", "china") == "cn.gdp_growth"
    assert _series_for_topic("inflation", "europe") == "ea20.hicp_inflation"
    # US series stay with US (and explicitly global) stories.
    assert _series_for_topic("interest-rates", "north-america") == "us.policy_rate_monthly"
    # Market instruments travel with the topic, not the country.
    assert _series_for_topic("energy", "middle-east") == "mkt.wti"


def test_history_manifest_verifies_every_published_file() -> None:
    import hashlib

    manifest = json.loads((TIMES_ROOT / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["files"]
    for relative, expected in manifest["files"].items():
        path = TIMES_ROOT / relative
        assert path.exists(), relative
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        assert actual == expected, f"hash mismatch for {relative}"


def test_latest_edition_is_immutable_in_the_store() -> None:
    edition = read_latest(TIMES_ROOT)
    assert edition is not None
    copy = TIMES_ROOT / "editions" / f"{edition['id']}.json"
    assert copy.exists()
    stored = json.loads(copy.read_text(encoding="utf-8"))
    assert stored["id"] == edition["id"]
    assert stored["publishedAt"] == edition["publishedAt"]
