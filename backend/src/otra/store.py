"""Canonical observation storage (DuckDB + Parquet).

DuckDB holds the queryable canonical layer; Parquet is the portable, immutable
export consumed by the snapshot publisher and by the static frontend build.

Design decisions
----------------
* **One table, one shape.** ``observations`` mirrors
  :class:`otra.observations.Observation` column-for-column, so a row can be
  reconstructed without lossy mapping.
* **No silent coercion.** A missing measurement is stored as SQL ``NULL`` and
  read back as ``None``. Nothing in this module converts ``NULL`` to ``0``.
* **Idempotent writes.** Re-ingesting the same series/period replaces the
  previous row only when the incoming revision is greater-or-equal, so an older
  pull can never clobber a newer revision.
* **Atomic exports.** Parquet and JSON exports are written to a temporary file
  and renamed, so a crash mid-export never publishes a truncated file.
"""

from __future__ import annotations

import json
import math
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Sequence

import duckdb

from otra.observations import (
    SCHEMA_VERSION,
    Frequency,
    Observation,
    ObservationStatus,
    SeriesDescriptor,
    ValidationStatus,
    assert_same_schema_version,
    validate_collection,
)
from otra.security.hashing import checksum_file, write_manifest

_OBSERVATION_COLUMNS = (
    "series_id VARCHAR NOT NULL,"
    "entity VARCHAR NOT NULL,"
    "indicator VARCHAR NOT NULL,"
    "metric VARCHAR NOT NULL,"
    "period_start DATE NOT NULL,"
    "period_end DATE NOT NULL,"
    "value DOUBLE,"
    "unit VARCHAR NOT NULL,"
    "frequency VARCHAR NOT NULL,"
    "status VARCHAR NOT NULL,"
    "validation VARCHAR NOT NULL,"
    "available_at DATE NOT NULL,"
    "retrieved_at TIMESTAMPTZ NOT NULL,"
    "source_id VARCHAR,"
    "source_series_id VARCHAR,"
    "provenance_url VARCHAR,"
    "raw_checksum VARCHAR,"
    "revision INTEGER NOT NULL,"
    "notes VARCHAR,"
    "PRIMARY KEY (series_id, period_start, period_end)"
)

_SERIES_COLUMNS = (
    "series_id VARCHAR NOT NULL PRIMARY KEY,"
    "name VARCHAR NOT NULL,"
    "entity VARCHAR NOT NULL,"
    "indicator VARCHAR NOT NULL,"
    "unit VARCHAR NOT NULL,"
    "frequency VARCHAR NOT NULL,"
    "source_id VARCHAR,"
    "source_series_id VARCHAR,"
    "attribution VARCHAR,"
    "docs_url VARCHAR"
)


def _date(value: date | datetime | str) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def _row_to_observation(row: dict[str, Any]) -> Observation:
    """Rebuild a canonical Observation from a stored row.

    DuckDB surfaces a ``NULL`` DOUBLE as ``NaN`` once it passes through pandas.
    That must be converted back to ``None``: ``NaN`` is a real number that would
    render as a fabricated data point, whereas ``None`` correctly means
    "no observation". Timestamps are normalised to UTC so records round-trip
    equal regardless of the reader's local timezone.
    """
    raw_value = row["value"]
    if raw_value is not None:
        try:
            if math.isnan(raw_value):
                raw_value = None
        except TypeError:
            pass

    retrieved = row["retrieved_at"]
    if retrieved is not None and retrieved.tzinfo is not None:
        retrieved = retrieved.astimezone(timezone.utc)

    return Observation(
        series_id=row["series_id"],
        entity=row["entity"],
        indicator=row["indicator"],
        metric=row["metric"],
        period_start=_date(row["period_start"]),
        period_end=_date(row["period_end"]),
        value=raw_value,
        unit=row["unit"],
        frequency=Frequency(row["frequency"]),
        status=ObservationStatus(row["status"]),
        validation=ValidationStatus(row["validation"]),
        available_at=_date(row["available_at"]),
        retrieved_at=retrieved,
        source_id=row["source_id"],
        source_series_id=row["source_series_id"],
        provenance_url=row["provenance_url"],
        raw_checksum=row["raw_checksum"],
        revision=row["revision"],
        notes=row["notes"],
    )


class ObservationStore:
    """DuckDB-backed store for canonical observations and series metadata."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn: duckdb.DuckDBPyConnection | None = None

    # -- lifecycle ------------------------------------------------------

    @property
    def conn(self) -> duckdb.DuckDBPyConnection:
        if self._conn is None:
            self._conn = duckdb.connect(str(self.path))
            self._initialise()
        return self._conn

    def _initialise(self) -> None:
        self.conn.execute(f"CREATE TABLE IF NOT EXISTS observations ({_OBSERVATION_COLUMNS})")
        self.conn.execute(f"CREATE TABLE IF NOT EXISTS series ({_SERIES_COLUMNS})")
        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS meta ("
            "key VARCHAR PRIMARY KEY, value VARCHAR NOT NULL)"
        )
        # An existing store already carries its own version. Read it first and
        # refuse a mismatch instead of overwriting: silently relabelling an
        # older database as the current schema would let every later reader
        # trust tables that do not match what this build expects.
        row = self.conn.execute(
            "SELECT value FROM meta WHERE key = 'schema_version'"
        ).fetchone()
        if row is None:
            self.conn.execute(
                "INSERT INTO meta (key, value) VALUES ('schema_version', ?)",
                [str(SCHEMA_VERSION)],
            )
            return
        if row[0] != str(SCHEMA_VERSION):
            raise ValueError(
                f"store schema_version {row[0]!r} does not match {SCHEMA_VERSION}; "
                "this database belongs to a different build of OTRA"
            )

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def __enter__(self) -> ObservationStore:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # -- writes ---------------------------------------------------------

    def upsert_series(self, descriptors: Iterable[SeriesDescriptor]) -> int:
        rows = [
            (
                d.series_id,
                d.name,
                d.entity,
                d.indicator,
                d.unit,
                d.frequency.value,
                d.source_id,
                d.source_series_id,
                d.attribution,
                d.docs_url,
            )
            for d in descriptors
        ]
        if not rows:
            return 0
        self.conn.executemany(
            "INSERT INTO series VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT (series_id) DO UPDATE SET "
            "name = excluded.name, entity = excluded.entity, "
            "indicator = excluded.indicator, unit = excluded.unit, "
            "frequency = excluded.frequency, source_id = excluded.source_id, "
            "source_series_id = excluded.source_series_id, "
            "attribution = excluded.attribution, docs_url = excluded.docs_url",
            rows,
        )
        return len(rows)

    def upsert(self, observations: Iterable[Observation]) -> int:
        """Insert observations, keeping the newest revision of each period.

        Cross-record invariants are validated first, so a batch that would
        corrupt a series (mixed units, duplicate periods, illustrative mixed
        with sourced) is rejected before a single row is written.
        """
        records = validate_collection(observations)
        if not records:
            return 0

        rows = [
            (
                r.series_id,
                r.entity,
                r.indicator,
                r.metric,
                r.period_start,
                r.period_end,
                r.value,  # stays None -> SQL NULL; never becomes 0
                r.unit,
                r.frequency.value,
                r.status.value,
                r.validation.value,
                r.available_at,
                r.retrieved_at,
                r.source_id,
                r.source_series_id,
                r.provenance_url,
                r.raw_checksum,
                r.revision,
                r.notes,
            )
            for r in records
        ]
        self.conn.executemany(
            "INSERT INTO observations VALUES ("
            "?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT (series_id, period_start, period_end) DO UPDATE SET "
            "value = CASE WHEN excluded.revision >= observations.revision "
            "THEN excluded.value ELSE observations.value END, "
            "revision = CASE WHEN excluded.revision >= observations.revision "
            "THEN excluded.revision ELSE observations.revision END, "
            "status = CASE WHEN excluded.revision >= observations.revision "
            "THEN excluded.status ELSE observations.status END, "
            "validation = CASE WHEN excluded.revision >= observations.revision "
            "THEN excluded.validation ELSE observations.validation END, "
            "retrieved_at = CASE WHEN excluded.revision >= observations.revision "
            "THEN excluded.retrieved_at ELSE observations.retrieved_at END, "
            "raw_checksum = CASE WHEN excluded.revision >= observations.revision "
            "THEN excluded.raw_checksum ELSE observations.raw_checksum END, "
            "available_at = CASE WHEN excluded.revision >= observations.revision "
            "THEN excluded.available_at ELSE observations.available_at END",
            rows,
        )
        return len(rows)

    # -- reads ----------------------------------------------------------

    def count(self) -> int:
        return int(self.conn.execute("SELECT COUNT(*) FROM observations").fetchone()[0])

    def series_ids(self) -> list[str]:
        rows = self.conn.execute(
            "SELECT DISTINCT series_id FROM observations ORDER BY series_id"
        ).fetchall()
        return [r[0] for r in rows]

    def read_series(self, series_id: str) -> list[Observation]:
        rows = self.conn.execute(
            "SELECT * FROM observations WHERE series_id = ? ORDER BY period_end",
            [series_id],
        ).df()
        return [_row_to_observation(rec) for rec in rows.to_dict(orient="records")]

    def read_all(self) -> list[Observation]:
        rows = self.conn.execute(
            "SELECT * FROM observations ORDER BY series_id, period_end"
        ).df()
        return [_row_to_observation(rec) for rec in rows.to_dict(orient="records")]

    def series_descriptors(self) -> list[SeriesDescriptor]:
        rows = self.conn.execute("SELECT * FROM series ORDER BY series_id").df()
        return [
            SeriesDescriptor(
                series_id=r["series_id"],
                name=r["name"],
                entity=r["entity"],
                indicator=r["indicator"],
                unit=r["unit"],
                frequency=Frequency(r["frequency"]),
                source_id=r["source_id"],
                source_series_id=r["source_series_id"],
                attribution=r["attribution"],
                docs_url=r["docs_url"],
            )
            for r in rows.to_dict(orient="records")
        ]

    def missing_value_count(self) -> int:
        """Count of genuine NULL measurements. Must never be reported as zeros."""
        return int(
            self.conn.execute(
                "SELECT COUNT(*) FROM observations WHERE value IS NULL"
            ).fetchone()[0]
        )

    # -- integrity ------------------------------------------------------

    def verify_schema_version(self) -> bool:
        row = self.conn.execute(
            "SELECT value FROM meta WHERE key = 'schema_version'"
        ).fetchone()
        return row is not None and row[0] == str(SCHEMA_VERSION)

    # -- exports --------------------------------------------------------

    def export_parquet(self, destination: Path | str) -> Path:
        """Atomically export the canonical table to Parquet."""
        target = Path(destination)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(target.suffix + ".tmp")
        if tmp.exists():
            tmp.unlink()
        self.conn.execute(
            "COPY (SELECT * FROM observations ORDER BY series_id, period_end) "
            "TO ? (FORMAT PARQUET)",
            [str(tmp)],
        )
        tmp.replace(target)
        return target

    def export_json(
        self, destination: Path | str, *, extra: dict[str, Any] | None = None
    ) -> Path:
        """Atomically export a self-describing JSON payload.

        The payload carries ``schema_version`` so a reader can refuse an
        incompatible file instead of misinterpreting it.
        """
        target = Path(destination)
        target.parent.mkdir(parents=True, exist_ok=True)

        payload: dict[str, Any] = {
            "schema_version": SCHEMA_VERSION,
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "series": [d.model_dump(mode="json") for d in self.series_descriptors()],
            "observations": [
                json.loads(r.model_dump_json()) for r in self.read_all()
            ],
        }
        if extra:
            payload.update(extra)

        tmp = target.with_suffix(target.suffix + ".tmp")
        tmp.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
        tmp.replace(target)
        return target

    def export_snapshot(self, directory: Path | str, *, files: Sequence[str]) -> Path:
        """Write a tamper-evident manifest over the files in ``directory``."""
        target = Path(directory)
        target.mkdir(parents=True, exist_ok=True)
        manifest = write_manifest(
            target,
            files,
            {
                "schema_version": SCHEMA_VERSION,
                "observations": self.count(),
                "series": len(self.series_ids()),
                "missing_values": self.missing_value_count(),
            },
        )
        return manifest

    @staticmethod
    def verify_export(path: Path | str) -> str:
        """Return the sha256 of an exported file (for provenance linking)."""
        return checksum_file(path)


def load_observations_from_payload(payload: dict[str, Any]) -> list[Observation]:
    """Read a JSON export back into typed Observations, enforcing schema version."""
    assert_same_schema_version(payload)
    raw = payload.get("observations", [])
    if not isinstance(raw, list):
        raise ValueError("payload observations must be a list")
    return [Observation.model_validate(item) for item in raw]
