"""Immutable edition publication.

Layout under ``backend/snapshots/times/``::

    editions/<edition-id>.json   one file per published edition, never rewritten
    latest.json                  copy of the most recent validated edition
    archive.json                 index of editions by coverage year
    status.json                  last refresh attempt, failures and feed health
    manifest.json                SHA-256 for every published file

Publication is atomic (write to a temporary sibling, then ``os.replace``). The
``latest`` pointer moves only after the new edition has been validated and its
edition file is on disk. A failure updates ``status.json`` and leaves both the
last good edition and ``latest.json`` untouched.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .editorial import validate_edition

_ID_SAFE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{2,80}$")


def _atomic_write(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    body = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=False) + "\n"
    temporary.write_text(body, encoding="utf-8")
    os.replace(temporary, path)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@dataclass
class PublishResult:
    id: str
    path: Path
    created: bool
    words: int
    stories: int


def _unique_id(base: str, editions_dir: Path) -> str:
    candidate = base
    index = 2
    while (editions_dir / f"{candidate}.json").exists():
        candidate = f"{base}-v{index}"
        index += 1
    return candidate


def publish_edition(
    edition: dict[str, Any],
    root: Path,
    *,
    min_words: int = 1200,
) -> PublishResult:
    """Validate, then publish one edition without overwriting history."""
    base_id = str(edition.get("id") or "")
    if not _ID_SAFE.match(base_id):
        raise ValueError("edition id is missing or unsafe")
    problems = validate_edition(edition, min_words=min_words)
    if problems:
        raise ValueError("refusing to publish an invalid edition: " + "; ".join(problems[:8]))

    editions_dir = root / "editions"
    editions_dir.mkdir(parents=True, exist_ok=True)
    edition_id = _unique_id(base_id, editions_dir)
    edition["id"] = edition_id
    edition["status"] = "current"
    edition["version"] = int(edition.get("version") or 1)

    edition_path = editions_dir / f"{edition_id}.json"
    _atomic_write(edition_path, edition)

    latest_path = root / "latest.json"
    if latest_path.exists():
        try:
            previous = json.loads(latest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            previous = {}
        previous_id = str(previous.get("id") or "")
        if previous_id and previous_id != edition_id:
            previous_path = editions_dir / f"{previous_id}.json"
            if previous_path.exists():
                old = json.loads(previous_path.read_text(encoding="utf-8"))
                if old.get("status") == "current":
                    old["status"] = "superseded"
                    _atomic_write(previous_path, old)

    _atomic_write(latest_path, edition)
    _rebuild_archive(root)
    _write_manifest(root)
    return PublishResult(
        id=edition_id,
        path=edition_path,
        created=True,
        words=int((edition.get("stats") or {}).get("words") or 0),
        stories=len(edition.get("stories") or []),
    )


def _rebuild_archive(root: Path) -> None:
    editions_dir = root / "editions"
    years: dict[str, list[dict[str, Any]]] = {}
    for path in sorted(editions_dir.glob("*.json")):
        try:
            edition = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        year = str(edition.get("coverageDate") or "")[:4]
        if not year.isdigit():
            continue
        years.setdefault(year, []).append(
            {
                "id": edition.get("id"),
                "coverageDate": edition.get("coverageDate"),
                "publishedAt": edition.get("publishedAt"),
                "status": edition.get("status"),
                "stories": len(edition.get("stories") or []),
                "words": int((edition.get("stats") or {}).get("words") or 0),
                "editorBriefing": edition.get("editorBriefing"),
            }
        )
    for items in years.values():
        items.sort(key=lambda item: str(item.get("publishedAt") or ""), reverse=True)
    payload = {
        "schemaVersion": 1,
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "editions": sum(len(items) for items in years.values()),
        "years": [
            {"year": int(year), "editions": items}
            for year, items in sorted(years.items(), reverse=True)
        ],
    }
    _atomic_write(root / "archive.json", payload)


def _write_manifest(root: Path) -> None:
    files: dict[str, str] = {}
    for path in sorted(root.rglob("*.json")):
        if path.name == "manifest.json" or path.name.endswith(".tmp"):
            continue
        files[path.relative_to(root).as_posix()] = _sha256(path)
    _atomic_write(
        root / "manifest.json",
        {
            "schemaVersion": 1,
            "generatedAt": datetime.now(timezone.utc).isoformat(),
            "files": files,
        },
    )


def record_status(
    root: Path,
    *,
    ok: bool,
    reason: str | None = None,
    edition_id: str | None = None,
    feed_status: list[dict[str, Any]] | None = None,
    items: int = 0,
    clusters: int = 0,
) -> None:
    """Record an attempt without touching the last good edition."""
    root.mkdir(parents=True, exist_ok=True)
    _atomic_write(
        root / "status.json",
        {
            "schemaVersion": 1,
            "checkedAt": datetime.now(timezone.utc).isoformat(),
            "ok": ok,
            "reason": reason,
            "editionId": edition_id,
            "itemsFetched": items,
            "clusters": clusters,
            "feeds": feed_status or [],
        },
    )
    # status.json is part of the published directory, so the checksum manifest
    # must cover the post-attempt file. Recomputing here keeps `verify` honest:
    # a refresh that records its outcome after publication used to leave a stale
    # hash behind.
    _write_manifest(root)


def write_manifest(root: Path) -> None:
    """Recompute the checksum manifest after an additive publication."""
    _write_manifest(root)


def publish_history(root: Path, payload: dict[str, Any]) -> Path:
    """Publish the year archive. It is additive: editions are never deleted."""
    if not isinstance(payload.get("years"), list) or not payload["years"]:
        raise ValueError("history archive has no years")
    path = root / "history.json"
    _atomic_write(path, payload)
    write_manifest(root)
    return path


def read_latest(root: Path) -> dict[str, Any] | None:
    try:
        return json.loads((root / "latest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def read_status(root: Path) -> dict[str, Any] | None:
    try:
        return json.loads((root / "status.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def latest_summary(root: Path) -> dict[str, Any] | None:
    edition = read_latest(root)
    if not edition:
        return None
    return {
        "id": edition.get("id"),
        "coverageDate": edition.get("coverageDate"),
        "publishedAt": edition.get("publishedAt"),
        "stories": len(edition.get("stories") or []),
        "words": int((edition.get("stats") or {}).get("words") or 0),
    }
