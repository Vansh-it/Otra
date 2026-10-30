"""Snapshot publisher tests.

Prove the three guarantees the publisher makes: month-end alignment with no
invented data, frontend-exact output shape, and tamper-evident atomic
publication. Uses a real ObservationStore so the tests exercise the actual
translation path rather than a stub.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from otra.observations import (
    Frequency,
    Observation,
    ObservationStatus,
    SeriesDescriptor,
    ValidationStatus,
)
from otra.snapshot import (
    align_to_month_ends,
    build_series,
    month_end,
    point_status,
    snapshot_checksum,
    verify_snapshot,
    write_snapshot,
)
from otra.store import ObservationStore

NOW = datetime(2026, 10, 30, tzinfo=timezone.utc)


def _obs(
    series_id: str,
    period: date,
    value: float | None,
    *,
    status: ObservationStatus = ObservationStatus.FINAL,
    validation: ValidationStatus = ValidationStatus.VALIDATED,
    source_id: str = "world_bank",
    frequency: Frequency = Frequency.ANNUAL,
    unit: str = "%",
) -> Observation:
    return Observation(
        series_id=series_id,
        entity="US",
        indicator="gdp_growth",
        metric="level",
        period_start=period,
        period_end=period,
        value=value,
        unit=unit,
        frequency=frequency,
        status=status,
        validation=validation,
        available_at=period,
        retrieved_at=NOW,
        source_id=source_id,
        source_series_id="NY.GDP.MKTP.KD.ZG",
        provenance_url="https://api.worldbank.org/",
        raw_checksum="0" * 64,
    )


def _descriptor(series_id: str, name: str, unit: str, frequency: Frequency) -> SeriesDescriptor:
    return SeriesDescriptor(
        series_id=series_id,
        name=name,
        entity="US",
        indicator="gdp_growth",
        unit=unit,
        frequency=frequency,
        source_id="world_bank",
        source_series_id="NY.GDP.MKTP.KD.ZG",
    )


@pytest.fixture()
def store(tmp_path: Path) -> ObservationStore:
    with ObservationStore(tmp_path / "otra.duckdb") as s:
        yield s


# -- month-end helpers ----------------------------------------------------


def test_month_end_of_leap_february() -> None:
    assert month_end(date(2024, 2, 10)) == date(2024, 2, 29)


def test_month_end_of_december() -> None:
    assert month_end(date(2024, 12, 5)) == date(2024, 12, 31)


def test_align_collapses_year_to_single_month_end() -> None:
    # A mid-month observation aligns to its own month's end, not December.
    aligned = align_to_month_ends([(date(2024, 6, 15), 3.5)])
    assert aligned == [(date(2024, 6, 30), 3.5)]


def test_align_later_period_wins_within_month() -> None:
    # The most recent observation in a month replaces earlier ones.
    aligned = align_to_month_ends(
        [(date(2024, 1, 5), 1.0), (date(2024, 1, 20), 2.0), (date(2024, 2, 1), 3.0)]
    )
    assert aligned == [(date(2024, 1, 31), 2.0), (date(2024, 2, 29), 3.0)]


def test_align_preserves_gaps_as_none() -> None:
    aligned = align_to_month_ends([(date(2024, 3, 1), None)])
    assert aligned == [(date(2024, 3, 31), None)]


def test_align_rejects_unknown_method() -> None:
    with pytest.raises(ValueError):
        align_to_month_ends([(date(2024, 1, 1), 1.0)], how="mean")


# -- status mapping -------------------------------------------------------


def test_final_validated_maps_to_revised() -> None:
    assert point_status(status="final", validation="validated") == "revised"


@pytest.mark.parametrize(
    ("status", "validation"),
    [
        ("provisional", "validated"),
        ("final", "pending"),
        ("illustrative", "validated"),
        ("provisional", "pending"),
    ],
)
def test_unsettled_maps_to_illustrative(status: str, validation: str) -> None:
    assert point_status(status=status, validation=validation) == "illustrative"


# -- build_series ---------------------------------------------------------


def test_build_series_month_end_dating() -> None:
    # June 30 is already a month-end, so it is preserved; a mid-month period
    # would be aligned to its own month's end.
    obs = [_obs("gdp", date(2024, 6, 15), 3.5), _obs("gdp", date(2025, 6, 10), 2.9)]
    payload = build_series("gdp", obs, label="GDP growth", unit="%")
    assert payload["frequency"] == "monthly"
    assert payload["nativeFrequency"] == "annual"
    assert [p["date"] for p in payload["points"]] == ["2024-06-30", "2025-06-30"]
    assert payload["status"] == "available"


def test_build_series_drops_gaps_without_zero_fill() -> None:
    obs = [
        _obs("gdp", date(2024, 6, 30), 3.5),
        _obs("gdp", date(2025, 6, 30), None),  # genuine gap
    ]
    payload = build_series("gdp", obs, label="GDP growth", unit="%")
    # The gap month is absent, not published as 0.
    assert [p["date"] for p in payload["points"]] == ["2024-06-30"]


def test_build_series_all_gaps_is_unavailable() -> None:
    obs = [_obs("gdp", date(2024, 6, 30), None)]
    payload = build_series("gdp", obs, label="GDP growth", unit="%")
    assert payload["points"] == []
    assert payload["status"] == "unavailable"


def test_build_series_status_and_source_per_point() -> None:
    obs = [
        _obs("gdp", date(2024, 6, 30), 3.5, validation=ValidationStatus.PENDING),
        _obs("gdp", date(2025, 6, 30), 2.9),
    ]
    payload = build_series("gdp", obs, label="GDP growth", unit="%")
    statuses = {p["date"]: p["status"] for p in payload["points"]}
    assert statuses["2024-06-30"] == "illustrative"
    assert statuses["2025-06-30"] == "revised"
    assert all(p["sourceId"] == "world_bank" for p in payload["points"])


def test_build_series_only_takes_matching_series() -> None:
    obs = [
        _obs("gdp", date(2024, 6, 30), 3.5),
        _obs("inflation", date(2024, 6, 30), 4.0),
    ]
    payload = build_series("gdp", obs, label="GDP growth", unit="%")
    assert all(p["value"] == 3.5 for p in payload["points"])


def test_build_series_withholds_incomplete_month() -> None:
    """A daily print in an unfinished month must not be dated in the future.

    Aligning 29 October to 31 October would publish a point dated after the day
    it was observed, so the month is withheld until it ends.
    """
    obs = [
        _obs("btc", date(2026, 9, 30), 60_000.0, frequency=Frequency.DAILY),
        _obs("btc", date(2026, 10, 29), 61_000.0, frequency=Frequency.DAILY),
    ]
    payload = build_series(
        "btc", obs, label="Bitcoin", unit="USD", publish_through=date(2026, 10, 30)
    )
    assert [p["date"] for p in payload["points"]] == ["2026-09-30"]
    assert all(p["date"] <= "2026-10-30" for p in payload["points"])


def test_build_series_publishes_month_on_its_last_day() -> None:
    obs = [_obs("btc", date(2026, 10, 30), 61_000.0, frequency=Frequency.DAILY)]
    payload = build_series(
        "btc", obs, label="Bitcoin", unit="USD", publish_through=date(2026, 10, 31)
    )
    assert [p["date"] for p in payload["points"]] == ["2026-10-31"]


# -- end-to-end through a real store --------------------------------------


def test_snapshot_roundtrip_and_verify(store: ObservationStore) -> None:
    store.upsert_series([_descriptor("gdp", "GDP growth", "%", Frequency.ANNUAL)])
    store.upsert([_obs("gdp", date(2024, 6, 30), 3.5), _obs("gdp", date(2025, 6, 30), 2.9)])

    from otra.snapshot import build_snapshot

    snapshot = build_snapshot(store)
    assert snapshot["schema_version"] == "1"
    assert snapshot["frequency"] == "monthly"
    gdp = next(s for s in snapshot["series"] if s["id"] == "gdp")
    assert [p["date"] for p in gdp["points"]] == ["2024-06-30", "2025-06-30"]

    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        written = write_snapshot(snapshot, tmp)
        assert written.name == "snapshot.json"
        ok, problems = verify_snapshot(tmp)
        assert ok, problems
        # Tamper: edit the file -> checksum must catch it.
        path = Path(tmp) / "snapshot.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["series"][0]["points"][0]["value"] = 999
        path.write_text(json.dumps(data), encoding="utf-8")
        ok2, problems2 = verify_snapshot(tmp)
        assert not ok2
        assert any("mismatch" in p for p in problems2)


def test_snapshot_checksum_is_stable(store: ObservationStore) -> None:
    import tempfile

    snapshot = {"schema_version": "1", "generated_at": "x", "frequency": "monthly", "series": []}
    with tempfile.TemporaryDirectory() as tmp:
        write_snapshot(snapshot, tmp)
        first = snapshot_checksum(tmp)
        second = snapshot_checksum(tmp)
        assert first == second
        assert len(first) == 64


def test_verify_reports_missing_manifest(store: ObservationStore) -> None:
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "snapshot.json").write_text("{}", encoding="utf-8")
        ok, problems = verify_snapshot(tmp)
        assert not ok
        assert any("manifest" in p for p in problems)
