"""Operational safeguards: disk preflight, verified backups, safe restores.

Three failure modes this module exists to prevent:

* **A run that fills the disk.** Ingesting fifty provider series into a nearly
  full volume produces a truncated DuckDB file and a half-written snapshot, and
  the operator finds out after the fact. :func:`require_free_space` refuses to
  start instead.
* **A "backup" that cannot be restored.** A copy made while a writer holds the
  store can capture a torn database. :func:`create_backup` therefore takes the
  pipeline lock, checkpoints the store, and records a SHA-256 for every file in
  a manifest, so :func:`restore_backup` can *prove* the archive is intact
  before anything is put in place.
* **A restore that destroys the thing it recovers.** Restores extract into a
  fresh temporary directory first, are verified against the manifest, and only
  then are moved into place - and ``--apply`` never deletes: the previous state
  is renamed aside to ``pre-restore-<timestamp>`` where it can be inspected.

Credentials are never archived: ``.env`` is excluded by name, so a backup can
be shipped or committed without carrying provider keys with it.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Iterable, Sequence

from otra.config import Settings
from otra.observations import SCHEMA_VERSION

#: Refuse to start a run that cannot hold its own output.
MIN_FREE_BYTES = 200 * 1024 * 1024
#: Files never archived: credentials, the advisory lock, and DuckDB's
#: write-ahead log (the store is checkpointed before archiving, so the WAL is
#: empty and would only make the archive restorable-by-accident).
EXCLUDED_NAMES = frozenset({".env", "otra.lock", "otra.duckdb.wal"})
MANIFEST_NAME = "manifest.json"
#: How long an interrupted restore leaves its scratch directory behind.
SCRATCH_PREFIX = ".restore-"


class DiskSpaceError(RuntimeError):
    """Not enough free space to proceed safely."""


class BackupError(RuntimeError):
    """A backup could not be created or verified."""


# ---------------------------------------------------------------------------
# Disk preflight
# ---------------------------------------------------------------------------


def free_bytes(path: Path | str) -> int:
    """Free bytes on the volume that holds ``path`` (nearest existing parent)."""
    target = Path(path)
    while not target.exists() and target != target.parent:
        target = target.parent
    return shutil.disk_usage(target).free


def require_free_space(
    path: Path | str,
    *,
    minimum: int = MIN_FREE_BYTES,
    what: str = "data directory",
) -> int:
    """Raise :class:`DiskSpaceError` unless ``path``'s volume has room.

    Returns the free byte count so callers can log it when the check passes.
    """
    available = free_bytes(path)
    if available < minimum:
        raise DiskSpaceError(
            f"{what} at {path} has {available} bytes free, below the "
            f"{minimum} byte minimum - refusing to start rather than risk a "
            "truncated store or snapshot"
        )
    return available


# ---------------------------------------------------------------------------
# Backup
# ---------------------------------------------------------------------------


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _iter_files(root: Path, prefix: str) -> Iterable[tuple[Path, str]]:
    """Yield ``(absolute_path, archive_relative_path)`` under ``root``."""
    if not root.exists():
        return
    for candidate in sorted(root.rglob("*")):
        if not candidate.is_file():
            continue
        if candidate.name in EXCLUDED_NAMES:
            continue
        relative = candidate.relative_to(root)
        yield candidate, f"{prefix}/{relative.as_posix()}"


def backup_sources(data_dir: Path | str, snapshot_dir: Path | str) -> list[tuple[Path, str]]:
    """Every file that belongs in a backup, with its archive-relative name."""
    return list(_iter_files(Path(data_dir), "data")) + list(
        _iter_files(Path(snapshot_dir), "snapshots")
    )


def create_backup(
    *,
    data_dir: Path | str,
    snapshot_dir: Path | str,
    backup_dir: Path | str,
    lock_path: Path | str | None = None,
) -> Path:
    """Write a verified archive of the store and the published snapshot.

    The pipeline lock is held for the duration (when a path is given), because
    a copy taken mid-write can capture a torn DuckDB file. Acquiring it also
    closes the store cleanly, which checkpoints the WAL so the archived
    ``otra.duckdb`` is self-contained.

    The archive is written to a ``.part`` sibling and renamed into place, so an
    interrupted backup never leaves a file that looks complete.
    """
    from otra.scheduling import FileLock

    data_dir = Path(data_dir)
    snapshot_dir = Path(snapshot_dir)
    backup_dir = Path(backup_dir)
    backup_dir.mkdir(parents=True, exist_ok=True)

    def _build() -> Path:
        sources = backup_sources(data_dir, snapshot_dir)
        if not sources:
            raise BackupError(
                f"nothing to back up: no files under {data_dir} or {snapshot_dir}"
            )
        total = sum(item[0].stat().st_size for item in sources)
        # A ZIP of already-compressed database pages is close to the source
        # size, so require room for the source plus a margin.
        require_free_space(
            backup_dir,
            minimum=total + 1024 * 1024,
            what="backup destination",
        )

        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        final = backup_dir / f"otra-{stamp}.zip"
        suffix = 0
        while final.exists():
            suffix += 1
            final = backup_dir / f"otra-{stamp}-{suffix}.zip"
        part = backup_dir / f".{final.name}.part"

        manifest = {
            "created_at": stamp,
            "schema_version": SCHEMA_VERSION,
            "source": {"data_dir": str(data_dir), "snapshot_dir": str(snapshot_dir)},
            "files": [
                {
                    "path": archive_name,
                    "bytes": item.stat().st_size,
                    "sha256": _sha256(item),
                }
                for item, archive_name in sources
            ],
        }

        try:
            with zipfile.ZipFile(part, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                archive.writestr(
                    MANIFEST_NAME,
                    json.dumps(manifest, indent=2, sort_keys=True),
                )
                for item, archive_name in sources:
                    archive.write(item, arcname=archive_name)
            os.replace(part, final)
        finally:
            if part.exists():
                part.unlink()

        # Prove the archive we just wrote is readable before declaring success.
        ok, problems = verify_backup(final)
        if not ok:
            final.unlink()
            raise BackupError("archive failed verification: " + "; ".join(problems))
        return final

    if lock_path is None:
        return _build()
    with FileLock(Path(lock_path)):
        return _build()


# ---------------------------------------------------------------------------
# Verification and restore
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class BackupReport:
    archive: Path
    files: int
    bytes: int
    problems: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        return not self.problems


def verify_backup(archive: Path | str) -> tuple[bool, list[str]]:
    """Check an archive's manifest, paths and per-file SHA-256 digests."""
    problems: list[str] = []
    path = Path(archive)
    if not path.is_file():
        return False, [f"{path} does not exist"]
    try:
        with zipfile.ZipFile(path) as zipped:
            if zipped.testzip() is not None:
                problems.append("zip CRC failure")
            try:
                manifest = json.loads(zipped.read(MANIFEST_NAME).decode("utf-8"))
            except (KeyError, ValueError) as exc:
                return False, [f"unreadable manifest: {exc}"]
            entries = manifest.get("files")
            if not isinstance(entries, list) or not entries:
                problems.append("manifest lists no files")
                entries = []
            names = set(zipped.namelist())
            for entry in entries:
                name = entry.get("path", "")
                if not _safe_member(name):
                    problems.append(f"unsafe path in manifest: {name!r}")
                    continue
                if name not in names:
                    problems.append(f"missing from archive: {name}")
                    continue
                payload = zipped.read(name)
                if len(payload) != entry.get("bytes"):
                    problems.append(f"size mismatch: {name}")
                digest = hashlib.sha256(payload).hexdigest()
                if digest != entry.get("sha256"):
                    problems.append(f"checksum mismatch: {name}")
    except zipfile.BadZipFile as exc:
        problems.append(f"not a readable zip: {exc}")
    return (not problems), problems


def _safe_member(name: str) -> bool:
    """Reject absolute paths, drive letters and ``..`` traversal (zip-slip)."""
    if not name:
        return False
    pure = PurePosixPath(name)
    if pure.is_absolute() or name.startswith("/") or name.startswith("\\"):
        return False
    if ".." in pure.parts:
        return False
    if pure.parts and ":" in pure.parts[0]:
        return False
    return True


def _extract_verified(archive: Path, destination: Path) -> None:
    """Extract into ``destination`` and re-hash every file against the manifest."""
    with zipfile.ZipFile(archive) as zipped:
        manifest = json.loads(zipped.read(MANIFEST_NAME).decode("utf-8"))
        members = [entry["path"] for entry in manifest["files"]]
        for name in members:
            if not _safe_member(name):
                raise BackupError(f"refusing unsafe path in archive: {name!r}")
        for name in members:
            target = destination / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(zipped.read(name))
        for entry in manifest["files"]:
            target = destination / entry["path"]
            if not target.is_file():
                raise BackupError(f"missing after extraction: {entry['path']}")
            if target.stat().st_size != entry["bytes"] or _sha256(target) != entry["sha256"]:
                raise BackupError(f"checksum mismatch after extraction: {entry['path']}")
        # Anything in the archive that the manifest does not account for is a
        # tampered or hand-edited file.
        unexpected = set(zipped.namelist()) - set(members) - {MANIFEST_NAME}
        if unexpected:
            raise BackupError(f"archive contains unlisted files: {sorted(unexpected)}")


def restore_backup(
    archive: Path | str,
    *,
    into: Path | str,
    apply: bool = False,
    lock_path: Path | str | None = None,
) -> BackupReport:
    """Verify an archive, then place its contents under ``into``.

    ``into`` is the directory that holds ``data/`` and ``snapshots/`` (the
    backend root in a normal checkout). The archive is always extracted into a
    scratch directory first and re-hashed against the manifest, so a corrupt or
    tampered file is rejected *before* anything is moved.

    * Without ``apply`` nothing existing is touched: if the destination already
      holds content the call fails, and the verified extraction stays at
      ``into`` for inspection.
    * With ``apply`` each top-level directory the archive carries is renamed
      aside to ``<name>.pre-restore-<timestamp>`` (never deleted) and the
      verified copy moved into its place, under the pipeline lock so a run
      cannot be writing during the swap.

    ``.env`` is neither read, nor archived, nor moved by either path.
    """
    from otra.scheduling import FileLock

    archive = Path(archive)
    into = Path(into)
    ok, problems = verify_backup(archive)
    if not ok:
        raise BackupError("archive failed verification: " + "; ".join(problems))

    def _restore() -> BackupReport:
        into.mkdir(parents=True, exist_ok=True)
        scratch = Path(tempfile.mkdtemp(prefix=SCRATCH_PREFIX, dir=str(into.parent)))
        try:
            _extract_verified(archive, scratch)
            restored = sorted(item for item in scratch.iterdir() if item.is_dir())

            occupied = [
                item.name
                for item in restored
                if (into / item.name).exists() and any((into / item.name).iterdir())
            ]
            if occupied and not apply:
                raise BackupError(
                    f"{into} already contains {occupied}; re-run with apply=True "
                    "to replace them (the current copies are renamed aside, "
                    "never deleted)"
                )

            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            for item in restored:
                destination = into / item.name
                if destination.exists():
                    if destination.is_dir() and not any(destination.iterdir()):
                        destination.rmdir()
                    else:
                        aside = destination.with_name(
                            f"{destination.name}.pre-restore-{stamp}"
                        )
                        if aside.exists():
                            raise BackupError(f"refusing to overwrite existing {aside}")
                        os.replace(destination, aside)
                os.replace(item, destination)

            return BackupReport(
                archive=archive, files=_count(into), bytes=_size(into)
            )
        finally:
            shutil.rmtree(scratch, ignore_errors=True)

    if not apply or lock_path is None:
        return _restore()
    with FileLock(Path(lock_path)):
        return _restore()


def _count(root: Path) -> int:
    return sum(1 for p in root.rglob("*") if p.is_file())


def _size(root: Path) -> int:
    return sum(p.stat().st_size for p in root.rglob("*") if p.is_file())


# ---------------------------------------------------------------------------
# Preflight report
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    detail: str


def preflight(settings: Settings) -> list[Check]:
    """Run every operational check a scheduled run depends on.

    Returns one :class:`Check` per condition so a scheduler or an operator can
    see exactly which precondition failed instead of a single opaque error.
    """
    from otra.scheduling import FileLock, LockHeld

    checks: list[Check] = []

    for label, directory in (
        ("data", Path(settings.otra_data_dir)),
        ("snapshot", Path(settings.otra_snapshot_dir)),
        ("logs", Path(settings.otra_log_dir)),
    ):
        try:
            directory.mkdir(parents=True, exist_ok=True)
            require_free_space(directory, what=f"{label} directory")
            checks.append(Check(f"disk:{label}", True, f"{free_bytes(directory)} bytes free"))
        except (DiskSpaceError, OSError) as exc:
            checks.append(Check(f"disk:{label}", False, str(exc)))

    try:
        Path(settings.otra_log_dir).mkdir(parents=True, exist_ok=True)
        probe = Path(settings.otra_log_dir) / ".write-probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        checks.append(Check("logs:writable", True, "log directory accepts writes"))
    except OSError as exc:
        checks.append(Check("logs:writable", False, str(exc)))

    db_path = Path(settings.otra_data_dir) / "otra.duckdb"
    if db_path.exists():
        from otra.store import ObservationStore

        try:
            with ObservationStore(db_path) as store:
                store.conn  # open, which validates the schema version
                checks.append(
                    Check("store:schema", True, f"schema_version {SCHEMA_VERSION}")
                )
        except Exception as exc:  # noqa: BLE001 - reported, not swallowed
            checks.append(Check("store:schema", False, str(exc)))
    else:
        checks.append(Check("store:schema", True, "no store yet; it will be created"))

    lock_path = Path(settings.otra_data_dir) / "otra.lock"
    try:
        with FileLock(lock_path):
            checks.append(Check("lock:free", True, "pipeline lock is available"))
    except LockHeld:
        checks.append(Check("lock:free", False, "another run currently holds the lock"))
    except OSError as exc:
        checks.append(Check("lock:free", False, str(exc)))

    from otra.snapshot import verify_snapshot

    snapshot_dir = Path(settings.otra_snapshot_dir)
    if (snapshot_dir / "manifest.json").exists():
        ok, problems = verify_snapshot(snapshot_dir)
        checks.append(
            Check(
                "snapshot:verified",
                ok,
                "manifest and checksums match" if ok else "; ".join(problems),
            )
        )
    else:
        checks.append(Check("snapshot:verified", True, "no snapshot published yet"))

    return checks


def failed_checks(checks: Sequence[Check]) -> list[Check]:
    return [check for check in checks if not check.ok]
