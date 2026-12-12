"""Read-only live view of the published OTRA Times edition.

The static site bakes one edition at build time. This module exposes the same
published files over HTTP so an open newspaper can revalidate against the
newest validated edition without a rebuild.

Nothing here writes an edition. A refresh is delegated to
:func:`otra_news.refresh.refresh_edition`, which already keeps the last good
edition when a source fails.
"""

from __future__ import annotations

import hashlib
import json
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .editorial import validate_edition
from .store import read_latest, read_status

#: A live response may be reused for a minute, then revalidated in the
#: background for five. The browser never blocks on a slow publisher.
LIVE_CACHE_CONTROL = "public, max-age=60, stale-while-revalidate=300"
STATUS_CACHE_CONTROL = "public, max-age=30, stale-while-revalidate=120"

#: A visitor-triggered refresh is only a nudge: the scheduled daemon and the
#: manual CLI remain the authoritative writers.
MIN_REFRESH_INTERVAL_SECONDS = 300


@dataclass
class LiveEdition:
    """One validated edition plus the metadata a reader needs to judge it."""

    ok: bool
    edition: dict[str, Any] | None
    etag: str | None
    integrity: list[str] = field(default_factory=list)
    status: dict[str, Any] | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "schemaVersion": 1,
            "ok": self.ok,
            "edition": self.edition,
            "integrity": self.integrity,
            "lastAttempt": self.status,
        }


def _canonical_etag(edition: dict[str, Any]) -> str:
    body = json.dumps(edition, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return '"' + hashlib.sha256(body.encode("utf-8")).hexdigest()[:32] + '"'


def load_live(root: Path, *, min_words: int = 1200) -> LiveEdition:
    """Return the newest published edition, or an honest empty state.

    The edition is re-validated on read. A file that fails validation is not
    served as current: the reader is told the paper is unavailable rather than
    shown a half-valid edition.
    """
    edition = read_latest(root)
    status = read_status(root)
    if edition is None:
        return LiveEdition(ok=False, edition=None, etag=None, status=status)
    problems = validate_edition(edition, min_words=min_words)
    if problems:
        return LiveEdition(
            ok=False,
            edition=None,
            etag=None,
            integrity=problems,
            status=status,
        )
    return LiveEdition(
        ok=True,
        edition=edition,
        etag=_canonical_etag(edition),
        status=status,
    )


class RefreshGate:
    """Serialise visitor-triggered refreshes and keep them rare.

    A refresh is expensive (many feeds), so a burst of readers must produce at
    most one attempt. The scheduled daemon does not pass through this gate; it
    owns its own cadence.
    """

    def __init__(self, min_interval: float = MIN_REFRESH_INTERVAL_SECONDS) -> None:
        self._lock = threading.Lock()
        self._min_interval = min_interval
        self._last: float = 0.0
        self._running = False

    def acquire(self) -> bool:
        now = time.monotonic()
        with self._lock:
            if self._running or now - self._last < self._min_interval:
                return False
            self._running = True
            return True

    def release(self) -> None:
        with self._lock:
            self._running = False
            self._last = time.monotonic()


def refresh_summary(report: Any) -> dict[str, Any]:
    return {
        "ok": bool(getattr(report, "ok", False)),
        "reason": getattr(report, "reason", None),
        "editionId": getattr(report, "edition_id", None),
        "stories": getattr(report, "stories", 0),
        "items": getattr(report, "items", 0),
        "feedsOk": getattr(report, "feeds_ok", 0),
        "feedsFailed": getattr(report, "feeds_failed", 0),
        "checkedAt": datetime.now(timezone.utc).isoformat(),
    }
