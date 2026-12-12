"""Operational safeguard tests: disk preflight, verified backup, safe restore.

No network access. Backups are built from a seeded store and a seeded
snapshot directory, restored into fresh directories, and re-hashed, so the
assertions are about *integrity* rather than about the archive merely looking
plausible.
"""

from __future__ import annotations

import json
import zipfile
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from otra.maintenance import (
    BackupError,
    DiskSpaceError,
    backup_sources,
    create_backup,
    failed_checks,
    free_bytes,
    preflight,
    require_free_space,
    restore_backup,
    verify_backup,
)
from otra.observations import (
    Frequency,
    Observation,
    ObservationStatus,
    SeriesDescriptor,
    ValidationStatus,
)
from otra.store import ObservationStore

NOW = datetime(2026, 11, 3, tzinfo=timezone.utc)


def _seed(data_dir: Path, snapshot_dir: Path) -> None:
    """A small but real store plus a snapshot file to archive."""
    data_dir.mkdir(parents=True, exist_ok=True)
    snapshot_dir.mkdir(parents=True, exist_ok=True)

    descriptor = SeriesDescriptor(
        series_id="us.inflation",
        name="Inflation, consumer prices (annual %)",
        entity="US",
        indicator="inflation",
        unit="%",
        frequency=Frequency.ANNUAL,
        source_id="world_bank",
        source_series_id="FP.CPI.TOTL.ZG",
        attribution="World Bank",
        docs_url="https://datahelpdesk.worldbank.org/",
    )
    observation = Observation(
        series_id="us.inflation",
        entity="US",
        indicator="inflation",
        metric="level",
        period_start=date(2024, 6, 30),
        period_end=date(2024, 6, 30),
        value=3.2,
        unit="%",
        frequency=Frequency.ANNUAL,
        status=ObservationStatus.FINAL,
        validation=ValidationStatus.VALIDATED,
        available_at=date(2024, 6, 30),
        retrieved_at=NOW,
        source_id="world_bank",
        source_series_id="FP.CPI.TOTL.ZG",
        provenance_url="https://api.worldbank.org/",
        raw_checksum="0" * 64,
    )
    with ObservationStore(data_dir / "otra.duckdb") as store:
        store.upsert_series([descriptor])
        store.upsert([observation])

    (snapshot_dir / "snapshot.json").write_text(
        json.dumps({"schema_version": 1, "series": []}), encoding="utf-8"
    )
    (snapshot_dir / "manifest.json").write_text("{}", encoding="utf-8")

    # Must never end up in an archive: credentials, the lock and the WAL.
    (data_dir / ".env").write_text("FRED_API_KEY=SHOULD_NOT_BE_ARCHIVED", encoding="utf-8")
    (data_dir / "otra.lock").write_text("held", encoding="utf-8")
    (data_dir / "otra.duckdb.wal").write_text("wal", encoding="utf-8")


def _backup(tmp_path: Path, **kwargs) -> Path:
    data_dir, snapshot_dir = tmp_path / "data", tmp_path / "snapshots"
    return create_backup(
        data_dir=data_dir,
        snapshot_dir=snapshot_dir,
        backup_dir=tmp_path / "backups",
        **kwargs,
    )


# ---------------------------------------------------------------------------
# Disk preflight
# ---------------------------------------------------------------------------


def test_free_bytes_is_positive_and_preflight_raises_below_the_floor(
    tmp_path: Path,
) -> None:
    assert free_bytes(tmp_path) > 0
    assert require_free_space(tmp_path, minimum=1) >= 1
    with pytest.raises(DiskSpaceError, match="refusing to start"):
        require_free_space(tmp_path, minimum=2**62, what="test directory")


def test_backup_aborts_when_the_destination_has_no_room(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed(tmp_path / "data", tmp_path / "snapshots")

    def deny(path, *, minimum: int = 0, what: str = "") -> int:
        raise DiskSpaceError("simulated full disk")

    monkeypatch.setattr("otra.maintenance.require_free_space", deny)
    with pytest.raises(DiskSpaceError, match="simulated full disk"):
        _backup(tmp_path)


# ---------------------------------------------------------------------------
# Backup
# ---------------------------------------------------------------------------


def test_backup_excludes_credentials_lock_and_wal(tmp_path: Path) -> None:
    _seed(tmp_path / "data", tmp_path / "snapshots")
    names = [name for _path, name in backup_sources(tmp_path / "data", tmp_path / "snapshots")]
    assert "data/otra.duckdb" in names
    assert "snapshots/snapshot.json" in names
    assert not any(name.endswith(".env") for name in names)
    assert not any(name.endswith("otra.lock") for name in names)
    assert not any(name.endswith(".wal") for name in names)


def test_backup_is_written_atomically_and_verifies(tmp_path: Path) -> None:
    _seed(tmp_path / "data", tmp_path / "snapshots")
    archive = _backup(tmp_path)

    assert archive.is_file()
    assert archive.name.startswith("otra-") and archive.name.endswith(".zip")
    # No half-written file may survive a successful backup.
    assert not list((tmp_path / "backups").glob(".*.part"))

    ok, problems = verify_backup(archive)
    assert ok, problems

    with zipfile.ZipFile(archive) as zipped:
        manifest = json.loads(zipped.read("manifest.json"))
        assert manifest["schema_version"] == 1
        entries = {entry["path"]: entry for entry in manifest["files"]}
        assert "data/otra.duckdb" in entries
        assert all(len(entry["sha256"]) == 64 for entry in manifest["files"])
        # The archived bytes really are the source bytes.
        assert zipped.read("data/otra.duckdb") == (
            tmp_path / "data" / "otra.duckdb"
        ).read_bytes()


def test_backup_with_nothing_to_archive_fails_loudly(tmp_path: Path) -> None:
    with pytest.raises(BackupError, match="nothing to back up"):
        create_backup(
            data_dir=tmp_path / "missing",
            snapshot_dir=tmp_path / "also-missing",
            backup_dir=tmp_path / "backups",
        )


# ---------------------------------------------------------------------------
# Verification and restore
# ---------------------------------------------------------------------------


def test_tampered_archive_is_rejected_before_restore(tmp_path: Path) -> None:
    _seed(tmp_path / "data", tmp_path / "snapshots")
    archive = _backup(tmp_path)

    tampered = tmp_path / "tampered.zip"
    with zipfile.ZipFile(archive) as src, zipfile.ZipFile(tampered, "w") as dst:
        for name in src.namelist():
            payload = src.read(name)
            if name == "data/otra.duckdb":
                payload = payload + b"corrupted"
            dst.writestr(name, payload)

    ok, problems = verify_backup(tampered)
    assert not ok
    assert any("checksum mismatch" in problem or "size mismatch" in problem for problem in problems)

    with pytest.raises(BackupError, match="failed verification"):
        restore_backup(tampered, into=tmp_path / "restored")


def test_zip_slip_paths_are_refused(tmp_path: Path) -> None:
    archive = tmp_path / "evil.zip"
    manifest = {"schema_version": 1, "files": [{"path": "../../etc/passwd", "bytes": 4, "sha256": "0" * 64}]}
    with zipfile.ZipFile(archive, "w") as zipped:
        zipped.writestr("manifest.json", json.dumps(manifest))
        zipped.writestr("../../etc/passwd", b"pwned")

    ok, problems = verify_backup(archive)
    assert not ok
    assert any("unsafe path" in problem for problem in problems)
    with pytest.raises(BackupError, match="failed verification"):
        restore_backup(archive, into=tmp_path / "restored")
    assert not (tmp_path / "restored").exists()


def test_restore_places_a_verified_copy_without_touching_anything(tmp_path: Path) -> None:
    _seed(tmp_path / "data", tmp_path / "snapshots")
    archive = _backup(tmp_path)

    destination = tmp_path / "elsewhere"
    report = restore_backup(archive, into=destination)

    assert report.ok and report.files >= 3
    assert (destination / "data" / "otra.duckdb").read_bytes() == (
        tmp_path / "data" / "otra.duckdb"
    ).read_bytes()
    assert (destination / "snapshots" / "snapshot.json").is_file()
    # The original is untouched and no scratch directory survives.
    assert (tmp_path / "data" / "otra.duckdb").is_file()
    assert not list(tmp_path.glob(".restore-*"))


def test_restore_refuses_to_clobber_without_apply(tmp_path: Path) -> None:
    _seed(tmp_path / "data", tmp_path / "snapshots")
    archive = _backup(tmp_path)

    destination = tmp_path / "live"
    (destination / "data").mkdir(parents=True)
    (destination / "data" / "otra.duckdb").write_bytes(b"live")

    with pytest.raises(BackupError, match="already contains"):
        restore_backup(archive, into=destination)
    # The refusal changed nothing.
    assert (destination / "data" / "otra.duckdb").read_bytes() == b"live"


def test_apply_replaces_by_renaming_the_previous_copy_aside(tmp_path: Path) -> None:
    _seed(tmp_path / "data", tmp_path / "snapshots")
    archive = _backup(tmp_path)

    destination = tmp_path / "live"
    (destination / "data").mkdir(parents=True)
    (destination / "data" / "otra.duckdb").write_bytes(b"stale")

    report = restore_backup(archive, into=destination, apply=True)
    assert report.ok

    aside = list(destination.glob("data.pre-restore-*"))
    assert len(aside) == 1, "the previous copy must be renamed aside, never deleted"
    assert (aside[0] / "otra.duckdb").read_bytes() == b"stale"
    assert (destination / "data" / "otra.duckdb").read_bytes() != b"stale"
    # Credentials were never archived, so they can never be restored either.
    assert not (destination / "data" / ".env").exists()


# ---------------------------------------------------------------------------
# Preflight report
# ---------------------------------------------------------------------------


def _settings(tmp_path: Path, **overrides):
    from otra.config import Settings

    base = dict(
        otra_env="test",
        otra_data_dir=tmp_path / "data",
        otra_snapshot_dir=tmp_path / "snapshots",
        otra_raw_dir=tmp_path / "data" / "raw",
        otra_log_dir=tmp_path / "logs",
        otra_backup_dir=tmp_path / "backups",
        allow_insecure_urls=True,
    )
    base.update(overrides)
    return Settings(**base)  # type: ignore[arg-type]


def test_preflight_reports_every_check(tmp_path: Path) -> None:
    checks = preflight(_settings(tmp_path))
    names = {check.name for check in checks}
    assert {
        "disk:data",
        "disk:snapshot",
        "disk:logs",
        "logs:writable",
        "store:schema",
        "lock:free",
        "snapshot:verified",
    } <= names
    assert failed_checks(checks) == [], [c for c in checks if not c.ok]
    # Every check carries a human-readable detail, never a bare bool.
    assert all(check.detail for check in checks)


def test_preflight_flags_a_corrupt_snapshot(tmp_path: Path) -> None:
    snapshot_dir = tmp_path / "snapshots"
    snapshot_dir.mkdir(parents=True)
    (snapshot_dir / "manifest.json").write_text("{}", encoding="utf-8")
    (snapshot_dir / "snapshot.json").write_text("not json", encoding="utf-8")

    checks = {check.name: check for check in preflight(_settings(tmp_path))}
    assert checks["snapshot:verified"].ok is False
    assert failed_checks(list(checks.values()))


def test_preflight_flags_an_unwritable_log_directory(tmp_path: Path) -> None:
    blocker = tmp_path / "logs-blocker"
    blocker.write_text("a file where the log directory belongs", encoding="utf-8")
    checks = {check.name: check for check in preflight(_settings(tmp_path, otra_log_dir=blocker))}
    assert checks["logs:writable"].ok is False
    assert checks["disk:logs"].ok is False
