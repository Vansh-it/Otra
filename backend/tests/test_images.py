"""Wikimedia image intelligence tests. No network access is used."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from otra_news.images import ImageCache, ImageService, enrich_latest_images, set_override


class Response:
    def __init__(self, payload: dict[str, Any]) -> None:
        self.payload = payload

    def text(self) -> str:
        return json.dumps(self.payload)


class FakeFetcher:
    def __init__(self, pages: list[dict[str, Any]] | None = None) -> None:
        self.pages = pages or [PAGE]
        self.calls: list[dict[str, Any]] = []

    def get(self, url: str, **kwargs: Any) -> Response:
        self.calls.append({"url": url, **kwargs})
        return Response({"query": {"pages": self.pages}})


PAGE = {
    "pageid": 42,
    "title": "File:Federal Reserve building, Washington, D.C..jpg",
    "imageinfo": [
        {
            "url": "https://upload.wikimedia.org/wikipedia/commons/a/ab/Fed.jpg",
            "thumburl": "https://upload.wikimedia.org/wikipedia/commons/thumb/a/ab/Fed.jpg/1440px-Fed.jpg",
            "descriptionurl": "https://commons.wikimedia.org/wiki/File:Federal_Reserve_building.jpg",
            "width": 2400,
            "height": 1600,
            "mime": "image/jpeg",
            "extmetadata": {
                "ImageDescription": {
                    "value": "The Federal Reserve building in Washington, D.C. <b>headquarters</b>."
                },
                "Artist": {"value": '<a href="/wiki/User:Example">Example Photographer</a>'},
                "LicenseShortName": {"value": "CC BY-SA 4.0"},
                "LicenseUrl": {"value": "https://creativecommons.org/licenses/by-sa/4.0/"},
                "DateTimeOriginal": {"value": "2019-05-04"},
            },
        }
    ],
}


STORY = {
    "id": "fed-story",
    "slug": "fed-story",
    "headline": "Federal Reserve holds interest rates as inflation persists",
    "summary": "The Federal Reserve left its policy rate unchanged.",
    "section": "central-banks",
    "sectionTitle": "Central Banks",
    "kind": "feature",
    "region": "north-america",
    "topics": ["interest-rates", "inflation"],
    "entities": ["federal-reserve"],
    "publishedAt": "2026-11-15T12:00:00+00:00",
    "sources": [{"url": "https://example.org/fed-story"}],
}


def test_commons_search_returns_ranked_attributed_image(tmp_path: Path) -> None:
    fetcher = FakeFetcher()
    service = ImageService(
        root=tmp_path,
        fetcher=fetcher,
        overrides_path=tmp_path / "overrides.json",
    )
    image = service.select(STORY)
    assert image is not None
    assert image["provider"] == "Wikimedia Commons"
    assert image["url"].startswith("https://upload.wikimedia.org/")
    assert image["sourceUrl"].startswith("https://commons.wikimedia.org/")
    assert image["credit"] == "Example Photographer"
    assert image["license"] == "CC BY-SA 4.0"
    assert image["licenseUrl"].startswith("https://creativecommons.org/")
    assert image["caption"]
    assert image["alt"]
    assert image["confidence"] >= 45
    assert fetcher.calls
    assert "Federal Reserve" in str(fetcher.calls[0]["params"]["gsrsearch"])
    assert fetcher.calls[0]["headers"]["User-Agent"].startswith("OTRA-Times/")


def test_noncommercial_and_unknown_licences_are_rejected(tmp_path: Path) -> None:
    for licence in ("CC BY-NC 4.0", "All rights reserved", ""):
        page = json.loads(json.dumps(PAGE))
        page["imageinfo"][0]["extmetadata"]["LicenseShortName"]["value"] = licence
        fetcher = FakeFetcher([page])
        service = ImageService(
            root=tmp_path,
            fetcher=fetcher,
            overrides_path=tmp_path / "overrides.json",
        )
        assert service.select(STORY) is None


def test_low_confidence_and_visual_assets_are_rejected(tmp_path: Path) -> None:
    page = json.loads(json.dumps(PAGE))
    page["title"] = "File:Generic stock market chart.svg"
    page["imageinfo"][0]["mime"] = "image/svg+xml"
    service = ImageService(
        root=tmp_path,
        fetcher=FakeFetcher([page]),
        overrides_path=tmp_path / "overrides.json",
    )
    assert service.select(STORY) is None


def test_cache_prevents_a_second_search(tmp_path: Path) -> None:
    fetcher = FakeFetcher()
    cache = ImageCache(tmp_path / "images" / "cache.json")
    service = ImageService(root=tmp_path, fetcher=fetcher, cache=cache, overrides_path=tmp_path / "overrides.json")
    assert service.select(STORY) is not None
    calls = len(fetcher.calls)
    assert service.select(STORY) is not None
    assert len(fetcher.calls) == calls
    assert (tmp_path / "images" / "cache.json").exists()


def test_manual_remove_and_auto_override_survive_selection(tmp_path: Path) -> None:
    override = tmp_path / "overrides.json"
    set_override(
        "not-the-key",
        "remove",
        path=override,
    )
    service = ImageService(
        root=tmp_path,
        fetcher=FakeFetcher(),
        overrides_path=override,
    )
    image = service.select(STORY)
    assert image is not None
    key = image["imageKey"]
    set_override(key, "remove", path=override)
    assert service.select(STORY) is None
    set_override(key, "auto", path=override)
    assert service.select(STORY) is not None


def test_enrich_latest_updates_metadata_and_manifest(tmp_path: Path) -> None:
    root = tmp_path / "times"
    root.mkdir()
    edition = {
        "id": "2026-11-15T120000Z",
        "stories": [dict(STORY)],
        "provenance": {"images": {}},
    }
    (root / "editions").mkdir()
    (root / "editions" / f"{edition['id']}.json").write_text(json.dumps(edition), encoding="utf-8")
    (root / "latest.json").write_text(json.dumps(edition), encoding="utf-8")
    service = ImageService(
        root=root,
        fetcher=FakeFetcher(),
        overrides_path=tmp_path / "overrides.json",
    )
    report = enrich_latest_images(root, service=service)
    assert report["images"] == 1
    latest = json.loads((root / "latest.json").read_text(encoding="utf-8"))
    assert latest["stories"][0]["image"]["provider"] == "Wikimedia Commons"
    assert latest["provenance"]["images"]["selected"] == 1
    assert (root / "manifest.json").exists()
