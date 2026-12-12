"""Command-line entrypoint for the OTRA pipeline.

Wires the real components together - :class:`~otra.http.Fetcher`,
:class:`~otra.raw.RawStore`, :class:`~otra.store.ObservationStore`, the job
catalogue and the snapshot publisher - and exposes them as subcommands:

* ``list-jobs``   - show every job that would run (no network).
* ``ingest``      - fetch every (or ``--only``) job and store canonical
                    observations. Purely network + storage.
* ``publish``     - build and write a frontend snapshot from whatever is
                    already stored. **No network access** - safe to run offline
                    or from a cron that only refreshes the frontend.
* ``run``         - ingest then publish, under the cross-platform file lock so
                    two scheduled runs can never overlap.
* ``verify``      - re-hash a published snapshot and report any tampering.
* ``backup``      - archive the store and the snapshot into a zip whose
                    manifest carries a SHA-256 per file (verified on write).
* ``restore``     - verify an archive, extract to a scratch directory, and
                    place it - ``--apply`` renames the previous copy aside
                    instead of deleting it.
* ``doctor``      - disk space, log writability, store schema, lock state and
                    snapshot integrity, one line per check.

Exit codes are meaningful: ``0`` success, ``1`` partial failure (some jobs
failed), ``2`` usage/configuration error, ``3`` lock already held, ``4``
operational preflight failed (not enough free disk to start safely). This lets
a scheduler distinguish "nothing to do, already running" from "the data is bad"
and from "the machine cannot take this run".
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Sequence

from otra.config import Settings, get_settings
from otra.http import Fetcher
from otra.logging_setup import configure_logging
from otra.raw import RawStore
from otra.scheduling import FileLock, LockHeld
from otra.snapshot import build_snapshot, verify_snapshot, write_snapshot
from otra.store import ObservationStore

EXIT_OK = 0
EXIT_PARTIAL = 1
EXIT_USAGE = 2
EXIT_LOCKED = 3
EXIT_PREFLIGHT = 4


def _db_path(settings: Settings) -> Path:
    return Path(settings.otra_data_dir) / "otra.duckdb"


def _jobs(settings: Settings):
    from otra.catalog import default_jobs

    # Keyed jobs (FRED) are included only when their credential is configured;
    # default_jobs omits them rather than queueing guaranteed failures.
    return default_jobs(settings.model_dump())


def _select_jobs(settings: Settings, only: Sequence[str] | None):
    jobs = _jobs(settings)
    if not only:
        return jobs
    wanted = set(only)
    selected = [j for j in jobs if j.job_id in wanted]
    missing = wanted - {j.job_id for j in selected}
    if missing:
        raise SystemExit(f"unknown job ids: {sorted(missing)}")
    return selected


def _ingest(settings: Settings, only: Sequence[str] | None):
    """Run ingestion jobs and return the run report (or ``None`` if none selected).

    The report is returned rather than an exit code so ``run`` can decide
    whether a partial refresh is still worth publishing.
    """
    from otra.pipeline import Pipeline

    jobs = _select_jobs(settings, only)
    if not jobs:
        print("no jobs selected", file=sys.stderr)
        return None

    raw_dir = Path(settings.otra_raw_dir)
    with ObservationStore(_db_path(settings)) as store:
        pipeline = Pipeline(
            fetcher=Fetcher(settings),
            raw_store=RawStore(raw_dir),
            store=store,
            settings=settings.model_dump(),
        )
        report = pipeline.run(jobs)

    print(
        json.dumps(
            {
                "ok": report.ok,
                "jobs": len(report.outcomes),
                "observations": report.total_observations,
                "gaps": report.total_gaps,
                "failures": [f.as_dict() for f in report.failures],
            },
            indent=2,
        )
    )
    return report


def _publish(settings: Settings, *, locked: bool = False) -> int:
    """Build and write a snapshot from stored data. No network.

    ``locked=True`` tells this function the caller already holds the
    data-directory lock (``run`` does, around ingest + publish). A second
    ``FileLock`` on the same path would exclude *this* process too, so the lock
    is only taken when the caller does not already hold it: standalone
    ``publish`` is protected from concurrent writers, and the nested path never
    deadlocks.
    """
    if not locked:
        lock_path = Path(settings.otra_data_dir) / "otra.lock"
        try:
            with FileLock(lock_path):
                return _write_snapshot(settings)
        except LockHeld:
            print(
                "another run holds the lock; publish skipped",
                file=sys.stderr,
            )
            return EXIT_LOCKED
    return _write_snapshot(settings)


def _write_snapshot(settings: Settings) -> int:
    snapshot_dir = Path(settings.otra_snapshot_dir)
    with ObservationStore(_db_path(settings)) as store:
        snapshot = build_snapshot(store)
    written = write_snapshot(snapshot, snapshot_dir)
    ok, problems = verify_snapshot(snapshot_dir)
    if not ok:
        print("snapshot failed verification:", file=sys.stderr)
        for p in problems:
            print(f"  - {p}", file=sys.stderr)
        return EXIT_PARTIAL
    print(f"wrote {written} ({len(snapshot.get('series', []))} series)")
    return EXIT_OK


def cmd_list_jobs(settings: Settings, _args: argparse.Namespace) -> int:
    for job in _jobs(settings):
        auth = f" [requires {job.auth_env_var}]" if job.auth_env_var else ""
        print(f"{job.job_id}\t{job.source_id}{auth}")
    return EXIT_OK


def _preflight_disk(settings: Settings) -> int | None:
    """Refuse to start a run that would fill the disk (``None`` = good to go)."""
    from otra.maintenance import DiskSpaceError, require_free_space

    try:
        require_free_space(settings.otra_data_dir, what="data directory")
    except DiskSpaceError as exc:
        print(str(exc), file=sys.stderr)
        return EXIT_PREFLIGHT
    return None


def cmd_ingest(settings: Settings, args: argparse.Namespace) -> int:
    blocked = _preflight_disk(settings)
    if blocked is not None:
        return blocked
    report = _ingest(settings, args.only)
    if report is None:
        return EXIT_USAGE
    return EXIT_OK if report.ok else EXIT_PARTIAL


def cmd_publish(settings: Settings, _args: argparse.Namespace) -> int:
    return _publish(settings)


def cmd_run(settings: Settings, args: argparse.Namespace) -> int:
    lock_path = Path(settings.otra_data_dir) / "otra.lock"
    try:
        with FileLock(lock_path):
            blocked = _preflight_disk(settings)
            if blocked is not None:
                return blocked
            report = _ingest(settings, args.only)
            if report is None:
                return EXIT_USAGE

            # A failing source must not freeze every healthy one. The store
            # keeps each failed series' last valid observations, so publishing
            # now refreshes what did update and leaves the rest untouched.
            # Only a run where *every* job failed publishes nothing: there is
            # no new data, and rewriting the snapshot would suggest otherwise.
            if not any(o.ok for o in report.outcomes):
                print(
                    "every job failed; keeping the previously published snapshot",
                    file=sys.stderr,
                )
                return EXIT_PARTIAL

            rc = _publish(settings, locked=True)
            if rc != EXIT_OK:
                return rc

            # The newspaper is downstream of the snapshot. A failure here is
            # reported but never rolls back or masks a successful data publish.
            _refresh_news(settings)

            if not report.ok:
                print(
                    f"published with {len(report.failures)} failed job(s); "
                    "their previous observations were retained",
                    file=sys.stderr,
                )
                return EXIT_PARTIAL
            return EXIT_OK
    except LockHeld:
        print("another run holds the lock; skipping", file=sys.stderr)
        return EXIT_LOCKED


def _refresh_news(settings: Settings) -> None:
    """Build a new current-world edition and history after a data publish.

    Failure isolation is deliberate: the financial snapshot is already valid,
    and an unavailable feed or malformed article must not turn that into a
    failed pipeline run. Tests never reach the network from ``otra run``.
    """
    if settings.otra_env == "test":
        return
    try:
        from otra_ai.snapshot import SnapshotView
        from otra_news.history import build_history_archive
        from otra_news.refresh import refresh_edition
        from otra_news.store import publish_history

        root = Path(settings.otra_snapshot_dir) / "times"
        result = refresh_edition(root=root)
        if not result.ok:
            print(
                f"news edition not refreshed: {result.reason or 'validation failed'}",
                file=sys.stderr,
            )
            return
        archive = build_history_archive(SnapshotView())
        publish_history(root, archive)
        print(
            f"news edition {result.edition_id} published "
            f"({result.stories} stories, {result.words} words); history rebuilt"
        )
    except Exception as exc:  # noqa: BLE001 - never fail the data publish
        print(f"news refresh skipped: {type(exc).__name__}", file=sys.stderr)


def cmd_verify(settings: Settings, _args: argparse.Namespace) -> int:
    snapshot_dir = Path(settings.otra_snapshot_dir)
    ok, problems = verify_snapshot(snapshot_dir)
    if ok:
        print("snapshot verified")
        return EXIT_OK
    for p in problems:
        print(f"  - {p}", file=sys.stderr)
    return EXIT_PARTIAL


def cmd_backup(settings: Settings, _args: argparse.Namespace) -> int:
    """Archive the store and the published snapshot into a verified zip."""
    from otra.maintenance import BackupError, DiskSpaceError, create_backup

    try:
        archive = create_backup(
            data_dir=settings.otra_data_dir,
            snapshot_dir=settings.otra_snapshot_dir,
            backup_dir=settings.otra_backup_dir,
            lock_path=Path(settings.otra_data_dir) / "otra.lock",
        )
    except (BackupError, DiskSpaceError) as exc:
        print(f"backup failed: {exc}", file=sys.stderr)
        return EXIT_PARTIAL
    except LockHeld:
        print(
            "another run holds the lock; backup skipped so the copy cannot be torn",
            file=sys.stderr,
        )
        return EXIT_LOCKED
    print(f"backup written and verified: {archive}")
    return EXIT_OK


def cmd_restore(settings: Settings, args: argparse.Namespace) -> int:
    """Verify an archive and place it under ``--into`` (nothing is deleted)."""
    from otra.maintenance import BackupError, restore_backup

    into = Path(args.into) if args.into else Path(settings.otra_data_dir).parent
    try:
        report = restore_backup(
            args.archive,
            into=into,
            apply=args.apply,
            lock_path=Path(settings.otra_data_dir) / "otra.lock",
        )
    except BackupError as exc:
        print(f"restore refused: {exc}", file=sys.stderr)
        return EXIT_PARTIAL
    except LockHeld:
        print("another run holds the lock; restore skipped", file=sys.stderr)
        return EXIT_LOCKED
    print(f"restored {report.files} file(s) ({report.bytes} bytes) from {report.archive}")
    if not args.apply:
        print(f"verified copy placed at {into}; nothing existing was replaced")
    return EXIT_OK


def cmd_doctor(settings: Settings, _args: argparse.Namespace) -> int:
    """Run every operational preflight check and report each one."""
    from otra.maintenance import failed_checks, preflight

    checks = preflight(settings)
    for check in checks:
        mark = "ok  " if check.ok else "FAIL"
        print(f"[{mark}] {check.name}: {check.detail}")
    bad = failed_checks(checks)
    if bad:
        print(f"{len(bad)} of {len(checks)} checks failed", file=sys.stderr)
        return EXIT_PARTIAL
    print(f"all {len(checks)} checks passed")
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="otra-pipeline",
        description="OTRA ingestion and snapshot publication.",
    )
    parser.add_argument("--log-level", default="INFO", help="DEBUG|INFO|WARNING|ERROR")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("list-jobs", help="show every job that would run")

    p_ingest = sub.add_parser("ingest", help="fetch jobs and store observations")
    p_ingest.add_argument(
        "--only",
        nargs="+",
        metavar="JOB_ID",
        help="run only these job ids (default: all)",
    )

    sub.add_parser("publish", help="write a snapshot from stored data (no network)")

    p_run = sub.add_parser("run", help="ingest then publish, under the file lock")
    p_run.add_argument(
        "--only",
        nargs="+",
        metavar="JOB_ID",
        help="run only these job ids (default: all)",
    )

    sub.add_parser("verify", help="re-hash the published snapshot")

    sub.add_parser(
        "backup",
        help="archive store + snapshot to a verified zip (holds the lock)",
    )

    p_restore = sub.add_parser(
        "restore",
        help="verify an archive and place it under --into (never deletes)",
    )
    p_restore.add_argument("archive", help="path to an otra-*.zip produced by backup")
    p_restore.add_argument(
        "--into",
        metavar="DIR",
        help="destination root holding data/ and snapshots/ (default: backend root)",
    )
    p_restore.add_argument(
        "--apply",
        action="store_true",
        help="replace existing content (renamed aside to *.pre-restore-<ts>)",
    )

    sub.add_parser("doctor", help="run disk, store, lock and snapshot preflight checks")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    settings = get_settings()
    configure_logging(settings.otra_log_dir, level=args.log_level, console=True)

    handlers = {
        "list-jobs": cmd_list_jobs,
        "ingest": cmd_ingest,
        "publish": cmd_publish,
        "run": cmd_run,
        "verify": cmd_verify,
        "backup": cmd_backup,
        "restore": cmd_restore,
        "doctor": cmd_doctor,
    }
    return handlers[args.command](settings, args)


if __name__ == "__main__":
    raise SystemExit(main())
