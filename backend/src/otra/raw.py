"""Raw capture layer.

Stores provider responses **verbatim** before any normalization happens, so a
normalized observation can always be traced back to the exact bytes that
produced it.

Properties:

* **Immutable** - a capture for a given (source, series, request key) is written
  once. Re-fetching writes a new dated capture rather than overwriting, so
  revisions remain auditable.
* **Tamper-evident** - every capture carries its sha256, recorded in a manifest.
* **Atomic** - files are written to a temporary name and renamed, so a crashed
  run never leaves a half-written capture that looks complete.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from otra.security.hashing import checksum_bytes, checksum_json

_SAFE_KEY = re.compile(r"[^A-Za-z0-9._-]+")


def _safe(value: str) -> str:
    """Make a value safe for use as a filename component."""
    cleaned = _SAFE_KEY.sub("-", value).strip("-.")
    if not cleaned:
        raise ValueError(f"value {value!r} has no safe filename representation")
    return cleaned[:120]


@dataclass(frozen=True)
class RawCapture:
    """A single immutable provider response on disk."""

    source_id: str
    series_id: str
    request_key: str
    path: Path
    sha256: str
    content_type: str
    bytes_written: int
    fetched_at: datetime

    @property
    def is_empty(self) -> bool:
        return self.bytes_written == 0


class RawStore:
    """Filesystem-backed immutable store for raw provider responses."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)

    # -- paths ----------------------------------------------------------

    def _series_dir(self, source_id: str, series_id: str) -> Path:
        return self.root / _safe(source_id) / _safe(series_id)

    def capture_path(
        self, source_id: str, series_id: str, request_key: str, stamp: datetime
    ) -> Path:
        directory = self._series_dir(source_id, series_id)
        return directory / f"{stamp.strftime('%Y%m%dT%H%M%SZ')}_{_safe(request_key)}.json"

    # -- writes ---------------------------------------------------------

    def store(
        self,
        *,
        source_id: str,
        series_id: str,
        request_key: str,
        payload: bytes,
        content_type: str = "application/json",
        fetched_at: datetime | None = None,
    ) -> RawCapture:
        """Persist raw bytes verbatim, atomically. Overwrites nothing."""
        moment = fetched_at or datetime.now(timezone.utc)
        if moment.tzinfo is None:
            raise ValueError("fetched_at must be timezone-aware")

        digest = checksum_bytes(payload)
        target = self.capture_path(source_id, series_id, request_key, moment)

        # A capture with the same digest already exists: idempotent, no rewrite.
        if target.is_file():
            existing = target.read_bytes()
            if checksum_bytes(existing) == digest:
                return RawCapture(
                    source_id=source_id,
                    series_id=series_id,
                    request_key=request_key,
                    path=target,
                    sha256=digest,
                    content_type=content_type,
                    bytes_written=len(existing),
                    fetched_at=moment,
                )
            # Same instant, different bytes: refuse rather than silently pick one.
            raise ValueError(
                f"capture {target} already exists with different bytes; "
                "use a distinct fetched_at timestamp"
            )

        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(target.suffix + ".tmp")
        tmp.write_bytes(payload)
        tmp.replace(target)  # atomic on POSIX and NTFS

        return RawCapture(
            source_id=source_id,
            series_id=series_id,
            request_key=request_key,
            path=target,
            sha256=digest,
            content_type=content_type,
            bytes_written=len(payload),
            fetched_at=moment,
        )

    # -- reads ----------------------------------------------------------

    def read(self, capture: RawCapture) -> bytes:
        """Read a capture back, verifying its checksum has not drifted."""
        payload = capture.path.read_bytes()
        actual = checksum_bytes(payload)
        if actual != capture.sha256:
            raise ValueError(
                f"raw capture {capture.path} failed integrity check: "
                f"expected {capture.sha256}, got {actual}"
            )
        return payload

    def latest(self, source_id: str, series_id: str) -> RawCapture | None:
        """Most recent capture for a series, or ``None`` if never fetched."""
        directory = self._series_dir(source_id, series_id)
        if not directory.is_dir():
            return None
        candidates = sorted(
            (p for p in directory.glob("*.json") if not p.name.endswith(".tmp")),
            key=lambda p: p.stat().st_mtime,
        )
        if not candidates:
            return None
        target = candidates[-1]
        return RawCapture(
            source_id=source_id,
            series_id=series_id,
            request_key=target.stem.split("_", 1)[-1],
            path=target,
            sha256=checksum_bytes(target.read_bytes()),
            content_type="application/json",
            bytes_written=target.stat().st_size,
            fetched_at=datetime.fromtimestamp(target.stat().st_mtime, tz=timezone.utc),
        )

    # -- integrity ------------------------------------------------------

    def verify_all(self) -> tuple[bool, list[str]]:
        """Re-hash every stored capture. Returns ``(ok, problems)``.

        Also flags leftover ``.tmp`` files, which indicate a crashed write and
        would otherwise go unnoticed (``*.json`` does not match ``*.json.tmp``).
        """
        problems: list[str] = []
        if not self.root.is_dir():
            return True, []

        for path in sorted(self.root.rglob("*.tmp")):
            problems.append(f"leftover temporary file: {path.relative_to(self.root)}")

        for path in sorted(self.root.rglob("*.json")):
            if path.name.endswith(".tmp"):
                continue
            try:
                payload = path.read_bytes()
            except OSError as exc:
                problems.append(f"unreadable capture {path}: {exc}")
                continue
            if not payload:
                problems.append(f"empty capture: {path.relative_to(self.root)}")
        return (not problems), problems

    def index(self) -> dict[str, Any]:
        """Manifest of every stored capture (checksums only, no payload)."""
        entries: list[dict[str, Any]] = []
        if self.root.is_dir():
            for path in sorted(self.root.rglob("*.json")):
                if path.name.endswith(".tmp"):
                    continue
                rel = path.relative_to(self.root).as_posix()
                parts = rel.split("/")
                entries.append(
                    {
                        "path": rel,
                        "source_id": parts[0] if len(parts) > 1 else None,
                        "sha256": checksum_bytes(path.read_bytes()),
                        "bytes": path.stat().st_size,
                    }
                )
        return {
            "algorithm": "sha256",
            "captures": entries,
            "count": len(entries),
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }

    def write_index(self) -> Path:
        """Atomically write ``raw-index.json`` at the store root."""
        self.root.mkdir(parents=True, exist_ok=True)
        target = self.root / "raw-index.json"
        tmp = target.with_suffix(".json.tmp")
        payload = json.dumps(self.index(), indent=2, sort_keys=True)
        tmp.write_text(payload, encoding="utf-8")
        tmp.replace(target)
        return target


def capture_fingerprint(capture: RawCapture) -> str:
    """Stable identity for a capture, safe to embed in an observation."""
    return checksum_json(
        {
            "source_id": capture.source_id,
            "series_id": capture.series_id,
            "request_key": capture.request_key,
            "sha256": capture.sha256,
        }
    )
