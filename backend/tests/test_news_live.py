"""Tests for the live edition JSON service.

The service must never invent an edition: a missing or invalid file is a 503,
not an empty newspaper, and a refresh request is refused unless an operator has
explicitly enabled it.
"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from otra_news.app import create_app
from otra_news.editorial import edition_word_count


def _edition() -> dict:
    edition = {
        "schemaVersion": 1,
        "kind": "live",
        "id": "2026-12-02T000000Z",
        "coverageDate": "2026-12-02",
        "publishedAt": "2026-12-02T00:00:00+00:00",
        "updatedAt": "2026-12-02T00:00:00+00:00",
        "version": 1,
        "status": "current",
        "masthead": "Test edition",
        "editorBriefing": "A test edition.",
        "closingView": [],
        "stories": [
            {
                "id": "story-1",
                "slug": "story-1",
                "headline": "A verified headline",
                "deck": "A deck",
                "paragraphs": ["A body paragraph with enough words to count for the edition."],
                "sources": [
                    {
                        "name": "Example",
                        "title": "Report",
                        "url": "https://example.com/report",
                        "publishedAt": "2026-12-02T00:00:00+00:00",
                    }
                ],
                "wordCount": 11,
                "chart": None,
                "image": None,
            }
        ],
        "sections": [{"id": "global-brief", "title": "Global Brief", "deck": "Test", "stories": ["story-1"]}],
        "dataDesk": [],
        "provenance": {"generatedBy": "test", "generatedAt": "2026-12-02T00:00:00+00:00", "feeds": []},
        "stats": {"stories": 1, "features": 0, "briefs": 1, "sections": 1, "sources": 1, "words": 0},
    }
    edition["stats"]["words"] = edition_word_count(edition)
    return edition


@pytest.fixture()
def root(tmp_path):
    return tmp_path / "times"


def test_missing_edition_is_503_not_an_empty_newspaper(root):
    client = TestClient(create_app(root, min_words=1))
    response = client.get("/times/live.json")
    assert response.status_code == 503
    payload = response.json()
    assert payload["ok"] is False
    assert payload["edition"] is None
    assert response.headers["cache-control"] == "no-store"


def test_published_edition_supports_etag_revalidation(root):
    root.mkdir(parents=True)
    edition = _edition()
    (root / "latest.json").write_text(json.dumps(edition), encoding="utf-8")
    client = TestClient(create_app(root, min_words=1))

    response = client.get("/times/live.json")
    assert response.status_code == 200
    assert response.json()["edition"]["id"] == edition["id"]
    etag = response.headers["etag"]
    assert etag
    assert "stale-while-revalidate" in response.headers["cache-control"]

    repeated = client.get("/times/live.json", headers={"If-None-Match": etag})
    assert repeated.status_code == 304
    assert repeated.content == b""


def test_invalid_edition_is_not_served_as_current(root):
    root.mkdir(parents=True)
    edition = _edition()
    edition["stories"][0]["sources"] = []
    (root / "latest.json").write_text(json.dumps(edition), encoding="utf-8")
    client = TestClient(create_app(root, min_words=1))
    response = client.get("/times/live.json")
    assert response.status_code == 503
    assert response.json()["integrity"]


def test_refresh_is_disabled_by_default(root, monkeypatch):
    monkeypatch.delenv("TIMES_ALLOW_REFRESH", raising=False)
    client = TestClient(create_app(root, min_words=1))
    response = client.post("/times/refresh")
    assert response.status_code == 403
    assert response.json()["reason"] == "refresh_disabled"


def test_refresh_requires_the_operator_token(root, monkeypatch):
    monkeypatch.setenv("TIMES_ALLOW_REFRESH", "1")
    monkeypatch.setenv("TIMES_REFRESH_TOKEN", "expected-token")
    client = TestClient(create_app(root, min_words=1))
    response = client.post("/times/refresh", headers={"X-Refresh-Token": "wrong"})
    assert response.status_code == 401
