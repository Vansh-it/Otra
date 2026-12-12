"""Periodic background refresh for the live edition.

The daemon is deliberately small and failure-isolated: one bad cycle logs and
the loop continues, the last good edition stays published, and each attempt is
recorded in ``status.json`` by the refresh itself.

    python -m otra_news daemon --interval 900
"""

from __future__ import annotations

import logging
import time
from pathlib import Path

from .refresh import RefreshReport, refresh_edition

log = logging.getLogger(__name__)


def run_cycle(root: Path, *, min_words: int = 1200) -> RefreshReport:
    return refresh_edition(root=root, min_words=min_words, now=None)


def run_daemon(
    root: Path,
    *,
    interval_seconds: int = 900,
    min_words: int = 1200,
    once: bool = False,
) -> int:
    if interval_seconds < 60:
        raise ValueError("interval must be at least 60 seconds")
    while True:
        started = time.monotonic()
        try:
            report = run_cycle(root, min_words=min_words)
            if report.ok:
                log.info(
                    "news cycle published %s (%d stories, %d/%d feeds)",
                    report.edition_id,
                    report.stories,
                    report.feeds_ok,
                    report.feeds_ok + report.feeds_failed,
                )
            else:
                log.warning("news cycle kept the last edition: %s", report.reason)
        except Exception:  # noqa: BLE001 - a daemon must survive one bad cycle
            log.exception("news cycle crashed; the last good edition is untouched")
        if once:
            return 0
        elapsed = time.monotonic() - started
        time.sleep(max(1.0, interval_seconds - elapsed))
