"""CLI tests: subcommand wiring, exit codes, locking, and offline publish.

No network access. ``ingest`` is exercised against the real recorded provider
fixtures via ``httpx.MockTransport``; ``publish``/``verify`` operate on a store
seeded directly, proving they never touch the network.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timezone
from pathlib import Path

import httpx
import pytest

from otra.cli import (
    EXIT_LOCKED,
    EXIT_OK,
    EXIT_PARTIAL,
    EXIT_PREFLIGHT,
    EXIT_USAGE,
    build_parser,
    main,
)
from otra.config import Settings
from otra.http import Fetcher
from otra.observations import (
    Frequency,
    Observation,
    ObservationStatus,
    SeriesDescriptor,
    ValidationStatus,
)
from otra.scheduling import FileLock, LockHeld
from otra.store import ObservationStore

FIXTURES = Path(__file__).parent / "fixtures"
NOW = datetime(2026, 10, 30, tzinfo=timezone.utc)


def make_settings(tmp_path: Path) -> Settings:
    return Settings(
        otra_env="test",
        otra_data_dir=tmp_path / "data",
        otra_snapshot_dir=tmp_path / "snapshots",
        otra_raw_dir=tmp_path / "data" / "raw",
        otra_log_dir=tmp_path / "logs",
        otra_backup_dir=tmp_path / "backups",
        http_timeout_seconds=5.0,
        http_retries=0,
        http_backoff_seconds=0.0,
        http_max_bytes=1_000_000,
        allow_insecure_urls=True,
    )


def _db_path(settings: Settings) -> Path:
    return Path(settings.otra_data_dir) / "otra.duckdb"


def serve_fixture(name: str):
    body = (FIXTURES / name).read_bytes()
    content_type = "application/json" if name.endswith(".json") else "text/csv"

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=body, headers={"content-type": content_type})

    return handler


# --------------------------------------------------------------------------
# Parser
# --------------------------------------------------------------------------


def test_parser_exposes_every_subcommand() -> None:
    parser = build_parser()
    actions = next(a for a in parser._actions if a.dest == "command")
    assert set(actions.choices) == {
        "list-jobs",
        "ingest",
        "publish",
        "run",
        "verify",
        "backup",
        "restore",
        "doctor",
    }


def test_unknown_command_is_usage_error() -> None:
    with pytest.raises(SystemExit) as exc:
        build_parser().parse_args(["frobnicate"])
    assert exc.value.code == EXIT_USAGE


# --------------------------------------------------------------------------
# list-jobs (no network)
# --------------------------------------------------------------------------


def test_list_jobs_exits_ok_and_names_jobs(capsys, tmp_path: Path) -> None:
    rc = main(["list-jobs"])
    out = capsys.readouterr().out
    assert rc == EXIT_OK
    assert "us_treasury_yield_curve" in out
    assert "world_bank_us.inflation" in out


# --------------------------------------------------------------------------
# publish + verify (offline, seeded store)
# --------------------------------------------------------------------------


def _seed_store(settings: Settings) -> None:
    descriptor = SeriesDescriptor(
        series_id="us.inflation",
        name="Inflation, consumer prices (annual %)",
        entity="US",
        indicator="inflation",
        unit="%",
        frequency=Frequency.ANNUAL,
        source_id="world_bank",
        source_series_id="FP.CPI.TOTL.ZG",
    )
    obs = Observation(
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
    with ObservationStore(_db_path(settings)) as store:
        store.upsert_series([descriptor])
        store.upsert([obs])


def test_publish_writes_verifiable_snapshot(tmp_path: Path, capsys, monkeypatch) -> None:
    settings = make_settings(tmp_path)
    _seed_store(settings)
    monkeypatch.setattr("otra.cli.get_settings", lambda: settings)

    rc = main(["publish"])
    assert rc == EXIT_OK

    snapshot_dir = Path(settings.otra_snapshot_dir)
    snapshot_path = snapshot_dir / "snapshot.json"
    assert snapshot_path.is_file()

    payload = json.loads(snapshot_path.read_text(encoding="utf-8"))
    series = {s["id"]: s for s in payload["series"]}
    assert series["us.inflation"]["points"][0]["value"] == 3.2
    # The cadence is the provider's own; month-end alignment is declared
    # separately so a monthly grid never re-labels an annual series.
    assert series["us.inflation"]["nativeFrequency"] == "annual"
    assert series["us.inflation"]["frequency"] == "annual"
    assert series["us.inflation"]["alignment"] == "monthly"
    assert payload["alignment"] == "monthly"

    rc2 = main(["verify"])
    assert rc2 == EXIT_OK
    assert "verified" in capsys.readouterr().out


def test_verify_detects_tampering(tmp_path: Path, monkeypatch) -> None:
    settings = make_settings(tmp_path)
    _seed_store(settings)
    monkeypatch.setattr("otra.cli.get_settings", lambda: settings)
    assert main(["publish"]) == EXIT_OK

    snapshot_path = Path(settings.otra_snapshot_dir) / "snapshot.json"
    payload = json.loads(snapshot_path.read_text(encoding="utf-8"))
    payload["series"][0]["points"][0]["value"] = 999.0  # tamper
    snapshot_path.write_text(json.dumps(payload), encoding="utf-8")

    assert main(["verify"]) == EXIT_PARTIAL


def test_publish_without_ingest_is_allowed(tmp_path: Path, monkeypatch, capsys) -> None:
    # An empty store still produces a verifiable snapshot (empty series list).
    settings = make_settings(tmp_path)
    monkeypatch.setattr("otra.cli.get_settings", lambda: settings)
    rc = main(["publish"])
    assert rc == EXIT_OK


# --------------------------------------------------------------------------
# ingest (mocked network)
# --------------------------------------------------------------------------


def test_ingest_only_selects_named_jobs(tmp_path: Path, monkeypatch, capsys) -> None:
    settings = make_settings(tmp_path)
    monkeypatch.setattr("otra.cli.get_settings", lambda: settings)

    from otra.pipeline import Pipeline

    # Patch the pipeline's Fetcher to serve a real World Bank fixture.
    def fake_ingest(sel_settings, only):
        from otra.catalog import default_jobs
        from otra.raw import RawStore

        jobs = default_jobs()
        if only:
            jobs = [j for j in jobs if j.job_id in set(only)]
        store_conn = ObservationStore(_db_path(sel_settings))
        store_conn.__enter__()
        pipeline = Pipeline(
            fetcher=Fetcher(
                settings,
                transport=httpx.MockTransport(serve_fixture("worldbank_us_inflation.json")),
            ),
            raw_store=RawStore(Path(sel_settings.otra_raw_dir)),
            store=store_conn,
        )
        return pipeline.run(jobs)

    monkeypatch.setattr("otra.cli._ingest", fake_ingest)
    rc = main(["ingest", "--only", "world_bank_us.inflation"])
    assert rc == EXIT_OK


def test_ingest_unknown_job_is_error(tmp_path: Path, monkeypatch) -> None:
    settings = make_settings(tmp_path)
    monkeypatch.setattr("otra.cli.get_settings", lambda: settings)
    with pytest.raises(SystemExit):
        main(["ingest", "--only", "does_not_exist"])


# --------------------------------------------------------------------------
# run: locking
# --------------------------------------------------------------------------


def test_run_skips_when_lock_held(tmp_path: Path, monkeypatch) -> None:
    settings = make_settings(tmp_path)
    monkeypatch.setattr("otra.cli.get_settings", lambda: settings)
    Path(settings.otra_data_dir).mkdir(parents=True, exist_ok=True)
    lock_path = Path(settings.otra_data_dir) / "otra.lock"

    # Hold the lock in-process; FileLock is fd-based so this genuinely excludes.
    holder = FileLock(lock_path).acquire()
    try:
        rc = main(["run"])
        assert rc == EXIT_LOCKED
    finally:
        holder.release()


def test_publish_is_protected_by_the_same_lock(tmp_path: Path, monkeypatch) -> None:
    """Standalone publishing must not race a running ingest.

    ``run`` holds the lock around ingest + publish and calls publish with the
    lock already held, so the nested path must not try to re-acquire (that would
    exclude this very process). A *different* holder must make ``publish`` skip.
    """
    settings = make_settings(tmp_path)
    monkeypatch.setattr("otra.cli.get_settings", lambda: settings)
    Path(settings.otra_data_dir).mkdir(parents=True, exist_ok=True)
    lock_path = Path(settings.otra_data_dir) / "otra.lock"

    holder = FileLock(lock_path).acquire()
    try:
        assert main(["publish"]) == EXIT_LOCKED
    finally:
        holder.release()

    # Once released, publishing works and takes the lock itself.
    _seed_store(settings)
    assert main(["publish"]) == EXIT_OK
    assert (Path(settings.otra_snapshot_dir) / "snapshot.json").is_file()
    # The lock is released again after a successful publish.
    assert not lock_path.exists()


class FakeOutcome:
    def __init__(self, job_id: str, ok: bool) -> None:
        self.job_id = job_id
        self.ok = ok
        self.observations = 1 if ok else 0
        self.gaps = 0
        self.raw_sha256 = None
        self.error = None if ok else "provider returned 502"

    def as_dict(self) -> dict:
        return {
            "job_id": self.job_id,
            "source_id": "test",
            "ok": self.ok,
            "observations": self.observations,
            "gaps": self.gaps,
            "raw_sha256": self.raw_sha256,
            "error": self.error,
        }


class FakeReport:
    """Only the surface ``cmd_run`` actually reads."""

    def __init__(self, outcomes: list[FakeOutcome]) -> None:
        self.outcomes = outcomes

    @property
    def ok(self) -> bool:
        return all(o.ok for o in self.outcomes)

    @property
    def failures(self) -> list[FakeOutcome]:
        return [o for o in self.outcomes if not o.ok]

    @property
    def total_observations(self) -> int:
        return sum(o.observations for o in self.outcomes)

    @property
    def total_gaps(self) -> int:
        return 0


def test_run_publishes_after_ingest(tmp_path: Path, monkeypatch) -> None:
    settings = make_settings(tmp_path)
    monkeypatch.setattr("otra.cli.get_settings", lambda: settings)

    def fake_ingest(sel_settings, only):
        _seed_store(sel_settings)
        return FakeReport([FakeOutcome("job_ok", True)])

    monkeypatch.setattr("otra.cli._ingest", fake_ingest)
    rc = main(["run"])
    assert rc == EXIT_OK
    assert (Path(settings.otra_snapshot_dir) / "snapshot.json").is_file()


def test_run_publishes_healthy_jobs_when_one_source_fails(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    """A single provider outage must not freeze every other dataset."""
    settings = make_settings(tmp_path)
    monkeypatch.setattr("otra.cli.get_settings", lambda: settings)

    def fake_ingest(sel_settings, only):
        _seed_store(sel_settings)
        return FakeReport([FakeOutcome("job_ok", True), FakeOutcome("job_bad", False)])

    monkeypatch.setattr("otra.cli._ingest", fake_ingest)
    rc = main(["run"])

    # Still partial - the scheduler must see that something failed - but the
    # healthy data is published rather than withheld.
    assert rc == EXIT_PARTIAL
    assert (Path(settings.otra_snapshot_dir) / "snapshot.json").is_file()
    assert "published with 1 failed job" in capsys.readouterr().err


def test_run_does_not_publish_when_every_job_failed(tmp_path: Path, monkeypatch) -> None:
    settings = make_settings(tmp_path)
    monkeypatch.setattr("otra.cli.get_settings", lambda: settings)
    _seed_store(settings)
    monkeypatch.setattr("otra.cli._ingest", lambda s, o: FakeReport([FakeOutcome("a", True)]))
    assert main(["run"]) == EXIT_OK

    snapshot_dir = Path(settings.otra_snapshot_dir)
    before = (snapshot_dir / "snapshot.json").read_bytes()

    monkeypatch.setattr(
        "otra.cli._ingest", lambda s, o: FakeReport([FakeOutcome("a", False)])
    )
    assert main(["run"]) == EXIT_PARTIAL
    # The last known-good snapshot is untouched.
    assert (snapshot_dir / "snapshot.json").read_bytes() == before


def test_run_lock_released_after_run(tmp_path: Path, monkeypatch) -> None:
    settings = make_settings(tmp_path)
    monkeypatch.setattr("otra.cli.get_settings", lambda: settings)
    monkeypatch.setattr(
        "otra.cli._ingest", lambda s, o: FakeReport([FakeOutcome("job", True)])
    )

    assert main(["run"]) == EXIT_OK
    lock_path = Path(settings.otra_data_dir) / "otra.lock"
    # The lock file is removed on release, so a later run can acquire it.
    assert not lock_path.exists()
    assert main(["run"]) == EXIT_OK


# --------------------------------------------------------------------------
# FileLock unit behaviour
# --------------------------------------------------------------------------


def test_filelock_acquire_release(tmp_path: Path) -> None:
    path = tmp_path / "test.lock"
    with FileLock(path) as lock:
        assert lock.held
        assert path.exists()
    assert not lock.held
    assert not path.exists()


def test_filelock_second_acquire_raises(tmp_path: Path) -> None:
    path = tmp_path / "test.lock"
    first = FileLock(path).acquire()
    try:
        with pytest.raises(LockHeld):
            FileLock(path).acquire()
    finally:
        first.release()


def test_filelock_double_release_is_safe(tmp_path: Path) -> None:
    lock = FileLock(tmp_path / "test.lock").acquire()
    lock.release()
    lock.release()  # no-op, must not raise
    assert not lock.held


# --------------------------------------------------------------------------
# backup / restore / doctor / disk preflight
# --------------------------------------------------------------------------


def test_backup_creates_a_verified_archive(tmp_path: Path, monkeypatch, capsys) -> None:
    settings = make_settings(tmp_path)
    monkeypatch.setattr("otra.cli.get_settings", lambda: settings)
    _seed_store(settings)

    rc = main(["backup"])
    out = capsys.readouterr().out

    assert rc == EXIT_OK
    assert "verified" in out
    archives = list(Path(settings.otra_backup_dir).glob("otra-*.zip"))
    assert len(archives) == 1, archives


def test_backup_refuses_while_a_run_holds_the_lock(tmp_path: Path, monkeypatch, capsys) -> None:
    """A copy taken mid-write can be torn, so the lock is not optional."""
    settings = make_settings(tmp_path)
    monkeypatch.setattr("otra.cli.get_settings", lambda: settings)
    Path(settings.otra_data_dir).mkdir(parents=True, exist_ok=True)

    holder = FileLock(Path(settings.otra_data_dir) / "otra.lock").acquire()
    try:
        assert main(["backup"]) == EXIT_LOCKED
    finally:
        holder.release()
    assert "backup skipped" in capsys.readouterr().err


def test_restore_round_trip_from_a_backup(tmp_path: Path, monkeypatch, capsys) -> None:
    settings = make_settings(tmp_path)
    monkeypatch.setattr("otra.cli.get_settings", lambda: settings)
    _seed_store(settings)
    Path(settings.otra_snapshot_dir).mkdir(parents=True, exist_ok=True)
    (Path(settings.otra_snapshot_dir) / "snapshot.json").write_text(
        '{"schema_version": 1}', encoding="utf-8"
    )
    assert main(["backup"]) == EXIT_OK
    capsys.readouterr()

    archive = next(Path(settings.otra_backup_dir).glob("otra-*.zip"))
    target = tmp_path / "restored"
    rc = main(["restore", str(archive), "--into", str(target)])
    out = capsys.readouterr().out

    assert rc == EXIT_OK
    assert "nothing existing was replaced" in out
    assert (target / "data" / "otra.duckdb").is_file()
    assert (target / "snapshots" / "snapshot.json").is_file()


def test_restore_of_a_missing_archive_is_a_failure(tmp_path: Path, monkeypatch, capsys) -> None:
    settings = make_settings(tmp_path)
    monkeypatch.setattr("otra.cli.get_settings", lambda: settings)

    rc = main(["restore", str(tmp_path / "absent.zip"), "--into", str(tmp_path / "x")])
    err = capsys.readouterr().err

    assert rc == EXIT_PARTIAL
    assert "restore refused" in err


def test_doctor_reports_every_check(tmp_path: Path, monkeypatch, capsys) -> None:
    settings = make_settings(tmp_path)
    monkeypatch.setattr("otra.cli.get_settings", lambda: settings)

    rc = main(["doctor"])
    out = capsys.readouterr().out

    assert rc == EXIT_OK
    for name in ("disk:data", "logs:writable", "store:schema", "lock:free", "snapshot:verified"):
        assert f" {name}:" in out
    assert "checks passed" in out


def test_ingest_refuses_when_the_disk_is_full(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    from otra.maintenance import DiskSpaceError

    settings = make_settings(tmp_path)
    monkeypatch.setattr("otra.cli.get_settings", lambda: settings)

    def deny(path, *, minimum: int = 0, what: str = "") -> int:
        raise DiskSpaceError("simulated full disk")

    monkeypatch.setattr("otra.maintenance.require_free_space", deny)

    assert main(["ingest"]) == EXIT_PREFLIGHT
    assert "simulated full disk" in capsys.readouterr().err
