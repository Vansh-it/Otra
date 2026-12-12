"""Canonical storage tests (DuckDB + Parquet + raw captures).

Covers the properties the pipeline depends on: atomic writes, idempotent
ingestion, revision ordering, NULL preservation (never zero), integrity
checksums and schema-version enforcement.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from otra.observations import (
    SCHEMA_VERSION,
    Frequency,
    Observation,
    ObservationStatus,
    SeriesDescriptor,
    ValidationStatus,
)
from otra.raw import RawStore, capture_fingerprint
from otra.store import ObservationStore, load_observations_from_payload

NOW = datetime(2026, 10, 29, 12, 0, tzinfo=timezone.utc)
SHA = "b" * 64


def obs(
    series_id: str = "mkt.us10y",
    value: float | None = 4.1,
    period_start: date = date(2026, 9, 1),
    period_end: date = date(2026, 9, 30),
    revision: int = 0,
    **extra: object,
) -> Observation:
    base: dict[str, object] = {
        "series_id": series_id,
        "entity": "US",
        "indicator": "us10y",
        "period_start": period_start,
        "period_end": period_end,
        "value": value,
        "unit": "%",
        "frequency": Frequency.MONTHLY,
        "status": ObservationStatus.FINAL,
        "validation": ValidationStatus.VALIDATED,
        "available_at": date(2026, 10, 1),
        "retrieved_at": NOW,
        "source_id": "us_treasury",
        "source_series_id": "10 Yr",
        "provenance_url": "https://home.treasury.gov/",
        "raw_checksum": SHA,
        "revision": revision,
    }
    base.update(extra)
    return Observation.model_validate(base)


@pytest.fixture()
def store(tmp_path: Path) -> ObservationStore:
    with ObservationStore(tmp_path / "otra.duckdb") as s:
        yield s


# --------------------------------------------------------------------------
# Basics
# --------------------------------------------------------------------------


def test_store_initialises_and_counts(store: ObservationStore) -> None:
    assert store.count() == 0
    assert store.series_ids() == []


def test_upsert_and_read_roundtrip(store: ObservationStore) -> None:
    written = store.upsert([obs(), obs(value=4.2, period_start=date(2026, 8, 1), period_end=date(2026, 8, 31))])
    assert written == 2
    assert store.count() == 2

    rows = store.read_series("mkt.us10y")
    assert len(rows) == 2
    assert [r.value for r in rows] == [4.2, 4.1]
    assert rows[0] == obs(value=4.2, period_start=date(2026, 8, 1), period_end=date(2026, 8, 31))


def test_read_all_is_ordered(store: ObservationStore) -> None:
    store.upsert([obs(period_start=date(2026, 1, 1), period_end=date(2026, 1, 31)), obs()])
    rows = store.read_all()
    assert [r.series_id for r in rows] == ["mkt.us10y", "mkt.us10y"]
    assert rows[0].period_end < rows[1].period_end


# --------------------------------------------------------------------------
# Missing data is preserved as NULL, never zero
# --------------------------------------------------------------------------


def test_null_value_survives_roundtrip(store: ObservationStore) -> None:
    store.upsert([obs(value=None)])
    (row,) = store.read_series("mkt.us10y")
    assert row.value is None
    assert row.is_missing is True


def test_null_is_not_read_back_as_nan(store: ObservationStore) -> None:
    """Regression: DuckDB->pandas turns SQL NULL into NaN, a real number.

    If NaN escaped it would render as a fabricated data point rather than a gap.
    """
    import math

    store.upsert([obs(value=None)])
    (row,) = store.read_series("mkt.us10y")
    assert row.value is None, "missing value must come back as None, not NaN"
    assert not (isinstance(row.value, float) and math.isnan(row.value))


def test_timestamps_roundtrip_in_utc(store: ObservationStore) -> None:
    """Records must compare equal regardless of the reader's local timezone."""
    store.upsert([obs()])
    (row,) = store.read_series("mkt.us10y")
    assert row.retrieved_at.utcoffset() == NOW.utcoffset()
    assert row == obs()


def test_null_and_zero_remain_distinct_in_storage(store: ObservationStore) -> None:
    store.upsert(
        [
            obs(value=None, period_start=date(2026, 8, 1), period_end=date(2026, 8, 31)),
            obs(value=0.0),
        ]
    )
    # read_series orders by period_end: August (null) precedes September (zero).
    values = [r.value for r in store.read_series("mkt.us10y")]
    assert values == [None, 0.0]
    assert store.missing_value_count() == 1


def test_zero_is_not_counted_as_missing(store: ObservationStore) -> None:
    store.upsert([obs(value=0.0)])
    assert store.missing_value_count() == 0


# --------------------------------------------------------------------------
# Revision ordering
# --------------------------------------------------------------------------


def test_newer_revision_wins(store: ObservationStore) -> None:
    store.upsert([obs(value=4.1, revision=1)])
    store.upsert([obs(value=4.5, revision=2)])
    (row,) = store.read_series("mkt.us10y")
    assert row.value == 4.5
    assert row.revision == 2


def test_older_revision_does_not_clobber_newer(store: ObservationStore) -> None:
    store.upsert([obs(value=4.5, revision=5)])
    store.upsert([obs(value=4.1, revision=2)])
    (row,) = store.read_series("mkt.us10y")
    assert row.value == 4.5
    assert row.revision == 5


def test_same_revision_is_idempotent(store: ObservationStore) -> None:
    store.upsert([obs(value=4.1, revision=1)])
    store.upsert([obs(value=4.1, revision=1)])
    assert store.count() == 1


# --------------------------------------------------------------------------
# Cross-record validation is enforced before any write
# --------------------------------------------------------------------------


def test_rejected_batch_writes_nothing(store: ObservationStore) -> None:
    """A batch with one bad record must not partially apply."""
    good = obs()
    bad = obs(unit="index")  # same series, conflicting unit
    with pytest.raises(ValueError, match="mixes units"):
        store.upsert([good, bad])
    assert store.count() == 0


def test_mixed_status_batch_is_rejected(store: ObservationStore) -> None:
    sourced = obs(series_id="S")
    illustrative = Observation.model_validate(
        {
            "series_id": "S",
            "entity": "US",
            "indicator": "us10y",
            "period_start": date(2026, 8, 1),
            "period_end": date(2026, 8, 31),
            "value": 4.0,
            "unit": "%",
            "frequency": Frequency.MONTHLY,
            "status": ObservationStatus.ILLUSTRATIVE,
            "available_at": date(2026, 10, 1),
            "retrieved_at": NOW,
            "notes": "Synthetic; not measured.",
        }
    )
    with pytest.raises(ValueError, match="mixes illustrative and sourced"):
        store.upsert([sourced, illustrative])


def test_empty_batch_is_a_no_op(store: ObservationStore) -> None:
    assert store.upsert([]) == 0
    assert store.count() == 0


# --------------------------------------------------------------------------
# Series descriptors
# --------------------------------------------------------------------------


def test_series_descriptors_roundtrip(store: ObservationStore) -> None:
    store.upsert_series(
        [
            SeriesDescriptor(
                series_id="mkt.us10y",
                name="US 10-year Treasury",
                entity="US",
                indicator="us10y",
                unit="%",
                frequency=Frequency.MONTHLY,
                source_id="us_treasury",
                source_series_id="10 Yr",
                attribution="U.S. Department of the Treasury",
            )
        ]
    )
    (d,) = store.series_descriptors()
    assert d.name == "US 10-year Treasury"
    assert d.source_id == "us_treasury"


def test_series_descriptor_upsert_is_idempotent(store: ObservationStore) -> None:
    d = SeriesDescriptor(
        series_id="mkt.us10y",
        name="US 10-year Treasury",
        entity="US",
        indicator="us10y",
        unit="%",
        frequency=Frequency.MONTHLY,
    )
    store.upsert_series([d])
    store.upsert_series([d.model_copy(update={"name": "US 10Y"})])
    descriptors = store.series_descriptors()
    assert len(descriptors) == 1
    assert descriptors[0].name == "US 10Y"


# --------------------------------------------------------------------------
# Exports: atomic, versioned, integrity-checked
# --------------------------------------------------------------------------


def test_export_parquet_creates_file(store: ObservationStore, tmp_path: Path) -> None:
    store.upsert([obs()])
    target = store.export_parquet(tmp_path / "out.parquet")
    assert target.is_file()
    assert target.stat().st_size > 0
    assert not (tmp_path / "out.parquet.tmp").exists()


def test_export_json_is_self_describing(store: ObservationStore, tmp_path: Path) -> None:
    store.upsert([obs()])
    target = store.export_json(tmp_path / "out.json")
    payload = json.loads(target.read_text(encoding="utf-8"))
    assert payload["schema_version"] == SCHEMA_VERSION
    assert len(payload["observations"]) == 1
    assert payload["observations"][0]["series_id"] == "mkt.us10y"


def test_export_json_preserves_null(store: ObservationStore, tmp_path: Path) -> None:
    store.upsert([obs(value=None)])
    payload = json.loads(store.export_json(tmp_path / "o.json").read_text(encoding="utf-8"))
    assert payload["observations"][0]["value"] is None


def test_exported_json_roundtrips_to_typed_objects(
    store: ObservationStore, tmp_path: Path
) -> None:
    store.upsert([obs(), obs(value=None, period_start=date(2026, 8, 1), period_end=date(2026, 8, 31))])
    payload = json.loads(store.export_json(tmp_path / "o.json").read_text(encoding="utf-8"))
    restored = load_observations_from_payload(payload)
    assert restored == store.read_all()


def test_payload_with_wrong_schema_version_is_refused(store: ObservationStore, tmp_path: Path) -> None:
    store.upsert([obs()])
    payload = json.loads(store.export_json(tmp_path / "o.json").read_text(encoding="utf-8"))
    payload["schema_version"] = SCHEMA_VERSION + 99
    with pytest.raises(ValueError, match="schema_version"):
        load_observations_from_payload(payload)


def test_export_leaves_no_temporary_files(store: ObservationStore, tmp_path: Path) -> None:
    store.upsert([obs()])
    store.export_parquet(tmp_path / "a.parquet")
    store.export_json(tmp_path / "a.json")
    leftovers = [p.name for p in tmp_path.iterdir() if p.name.endswith(".tmp")]
    assert leftovers == []


def test_export_snapshot_manifest_verifies(store: ObservationStore, tmp_path: Path) -> None:
    from otra.security.hashing import verify_manifest

    store.upsert([obs()])
    store.export_json(tmp_path / "snap" / "observations.json")
    store.export_snapshot(tmp_path / "snap", files=["observations.json"])
    ok, problems = verify_manifest(tmp_path / "snap")
    assert ok, problems


def test_snapshot_manifest_detects_tampering(store: ObservationStore, tmp_path: Path) -> None:
    from otra.security.hashing import verify_manifest

    store.upsert([obs()])
    snap = tmp_path / "snap"
    store.export_json(snap / "observations.json")
    store.export_snapshot(snap, files=["observations.json"])

    target = snap / "observations.json"
    payload = json.loads(target.read_text(encoding="utf-8"))
    payload["observations"][0]["value"] = 999999.0  # tamper
    target.write_text(json.dumps(payload), encoding="utf-8")

    ok, problems = verify_manifest(snap)
    assert ok is False
    assert any("checksum mismatch" in p for p in problems)


def test_schema_version_is_recorded_in_meta(store: ObservationStore) -> None:
    assert store.verify_schema_version() is True


def test_a_store_from_a_different_schema_version_is_refused(tmp_path: Path) -> None:
    """Opening a foreign database must fail, never be silently relabelled."""
    path = tmp_path / "otra.duckdb"
    with ObservationStore(path) as store:
        assert store.verify_schema_version() is True

    # Simulate a database written by a build with a different schema.
    with ObservationStore(path) as store:
        store.conn.execute(
            "UPDATE meta SET value = ? WHERE key = 'schema_version'",
            [str(SCHEMA_VERSION + 99)],
        )
        assert store.verify_schema_version() is False

    with pytest.raises(ValueError, match="schema_version"):
        with ObservationStore(path) as reopened:
            reopened.conn.execute("SELECT 1")

    # A rejected open must not have rewritten the stored version either: the
    # next open still sees the foreign value and still refuses.
    with pytest.raises(ValueError, match="schema_version"):
        with ObservationStore(path) as again:
            again.conn.execute("SELECT 1")


# --------------------------------------------------------------------------
# Raw captures: immutable, atomic, integrity-checked
# --------------------------------------------------------------------------


def test_raw_store_saves_and_reads_back(tmp_path: Path) -> None:
    raw = RawStore(tmp_path / "raw")
    payload = json.dumps({"obs": [{"value": 4.1}]}).encode("utf-8")
    capture = raw.store(
        source_id="us_treasury",
        series_id="mkt.us10y",
        request_key="2026/all",
        payload=payload,
        fetched_at=NOW,
    )
    assert capture.path.is_file()
    assert raw.read(capture) == payload


def test_raw_store_is_idempotent_for_identical_payload(tmp_path: Path) -> None:
    raw = RawStore(tmp_path / "raw")
    payload = b'{"a": 1}'
    first = raw.store(source_id="s", series_id="x", request_key="k", payload=payload, fetched_at=NOW)
    second = raw.store(source_id="s", series_id="x", request_key="k", payload=payload, fetched_at=NOW)
    assert first.path == second.path
    assert first.sha256 == second.sha256


def test_raw_store_refuses_to_overwrite_same_instant_with_different_bytes(
    tmp_path: Path,
) -> None:
    raw = RawStore(tmp_path / "raw")
    raw.store(source_id="s", series_id="x", request_key="k", payload=b"one", fetched_at=NOW)
    with pytest.raises(ValueError, match="different bytes"):
        raw.store(source_id="s", series_id="x", request_key="k", payload=b"two", fetched_at=NOW)


def test_raw_capture_detects_tampering(tmp_path: Path) -> None:
    raw = RawStore(tmp_path / "raw")
    capture = raw.store(source_id="s", series_id="x", request_key="k", payload=b"real", fetched_at=NOW)
    capture.path.write_bytes(b"evil")
    with pytest.raises(ValueError, match="integrity"):
        raw.read(capture)


def test_raw_store_reports_leftover_temporary_files(tmp_path: Path) -> None:
    raw = RawStore(tmp_path / "raw")
    raw.store(source_id="s", series_id="x", request_key="k", payload=b"data", fetched_at=NOW)
    # Simulate a crash: a stray .tmp file survives.
    stray = raw.root / "s" / "x" / "crash.json.tmp"
    stray.write_bytes(b"partial")
    ok, problems = raw.verify_all()
    assert ok is False
    assert any("temporary" in p for p in problems)


def test_raw_index_lists_captures_with_checksums(tmp_path: Path) -> None:
    raw = RawStore(tmp_path / "raw")
    raw.store(source_id="s", series_id="x", request_key="k", payload=b"data", fetched_at=NOW)
    index = raw.index()
    assert index["count"] == 1
    assert len(index["captures"][0]["sha256"]) == 64


def test_capture_fingerprint_is_stable(tmp_path: Path) -> None:
    raw = RawStore(tmp_path / "raw")
    capture = raw.store(source_id="s", series_id="x", request_key="k", payload=b"d", fetched_at=NOW)
    assert capture_fingerprint(capture) == capture_fingerprint(capture)
    assert len(capture_fingerprint(capture)) == 64
