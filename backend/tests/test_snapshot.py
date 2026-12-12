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
    primary_frequency,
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
    revision: int = 0,
    available_at: date | None = None,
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
        available_at=available_at or period,
        retrieved_at=NOW,
        source_id=source_id,
        source_series_id="NY.GDP.MKTP.KD.ZG",
        provenance_url="https://api.worldbank.org/",
        raw_checksum="0" * 64,
        revision=revision,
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


@pytest.mark.parametrize(
    ("status", "validation", "revision", "expected"),
    [
        # Settled, never revised -> observed. Being final is not being revised.
        ("final", "validated", 0, "observed"),
        ("final", "pending", 0, "observed"),
        # Settled and actually revised at least once -> revised.
        ("final", "validated", 1, "revised"),
        ("final", "pending", 2, "revised"),
        # Sourced but still subject to revision -> provisional, whatever the
        # validation flag says.
        ("provisional", "validated", 0, "provisional"),
        ("provisional", "pending", 0, "provisional"),
        ("provisional", "validated", 1, "provisional"),
        # Our own validation rejected it: not settled, so not observed.
        ("final", "failed", 0, "provisional"),
        # Synthetic data is never measured, whatever its validation says.
        ("illustrative", "validated", 0, "illustrative"),
        ("illustrative", "pending", 0, "illustrative"),
        ("illustrative", "failed", 0, "illustrative"),
    ],
)
def test_point_status_decision_table(
    status: str, validation: str, revision: int, expected: str
) -> None:
    assert point_status(status=status, validation=validation, revision=revision) == expected


def test_final_validated_is_observed_not_revised() -> None:
    # Regression: the previous mapping labelled every final+validated point
    # 'revised', so 100% of published points claimed to have been revised.
    assert point_status(status="final", validation="validated") == "observed"
    assert point_status(status="final", validation="validated", revision=1) == "revised"


def test_settled_data_only_reads_revised_when_it_was_revised() -> None:
    for revision in (0, 1, 4):
        expected = "revised" if revision else "observed"
        assert (
            point_status(status="final", validation="validated", revision=revision) == expected
        )


@pytest.mark.parametrize("status", ["provisional", "illustrative"])
def test_provisional_and_illustrative_are_never_observed(status: str) -> None:
    assert point_status(status=status, validation="validated") != "observed"


# -- build_series ---------------------------------------------------------


def test_build_series_month_end_dating() -> None:
    # June 30 is already a month-end, so it is preserved; a mid-month period
    # would be aligned to its own month's end.
    obs = [_obs("gdp", date(2024, 6, 15), 3.5), _obs("gdp", date(2025, 6, 10), 2.9)]
    payload = build_series("gdp", obs, label="GDP growth", unit="%")
    # The cadence is the provider's own (annual); the month-end grid the dates
    # sit on is published separately as `alignment`.
    assert payload["frequency"] == "annual"
    assert payload["alignment"] == "monthly"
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
        # Sourced but still subject to revision: must not read as settled.
        _obs("gdp", date(2024, 6, 30), 3.5, status=ObservationStatus.PROVISIONAL),
        _obs("gdp", date(2025, 6, 30), 2.9),
    ]
    payload = build_series("gdp", obs, label="GDP growth", unit="%")
    statuses = {p["date"]: p["status"] for p in payload["points"]}
    assert statuses["2024-06-30"] == "provisional"
    assert statuses["2025-06-30"] == "observed"
    assert all(p["sourceId"] == "world_bank" for p in payload["points"])


# -- point provenance -----------------------------------------------------


def test_point_metadata_comes_from_the_row_that_won_the_month() -> None:
    """Value, availableAt, sourceId, status and revision describe one row.

    Two observations share January 2026: an earlier provisional print from one
    provider and a later revised print from another. The published value is the
    later one, so every other field must come from that same later row.
    """
    earlier = _obs(
        "btc",
        date(2025, 12, 5),
        100.0,
        status=ObservationStatus.PROVISIONAL,
        source_id="alpha_feed",
        frequency=Frequency.DAILY,
        available_at=date(2026, 1, 10),
    )
    later = _obs(
        "btc",
        date(2025, 12, 27),
        120.0,
        source_id="beta_feed",
        frequency=Frequency.DAILY,
        revision=3,
        available_at=date(2026, 1, 25),
    )
    payload = build_series(
        "btc", [earlier, later], label="Bitcoin", unit="USD", publish_through=date(2025, 12, 31)
    )
    [point] = payload["points"]
    assert point["value"] == 120.0
    assert point["sourceId"] == "beta_feed"
    assert point["status"] == "revised"
    assert point["revision"] == 3
    # availableAt is the later of the winning row's own availability and the
    # month-end anchor - never the losing row's 10 January.
    assert point["availableAt"] == "2026-01-25"


def test_gap_after_a_real_value_keeps_value_and_metadata_together() -> None:
    """A later gap in the same month must not regress value or provenance."""
    real = _obs(
        "oil",
        date(2026, 2, 3),
        71.5,
        source_id="fred",
        frequency=Frequency.DAILY,
        available_at=date(2026, 2, 4),
    )
    gap = _obs(
        "oil",
        date(2026, 2, 26),
        None,
        source_id="other",
        frequency=Frequency.DAILY,
        available_at=date(2026, 2, 27),
    )
    payload = build_series(
        "oil", [real, gap], label="Oil", unit="USD", publish_through=date(2026, 2, 28)
    )
    [point] = payload["points"]
    assert point["value"] == 71.5
    assert point["sourceId"] == "fred"
    assert point["status"] == "observed"
    assert point["revision"] == 0


def test_first_row_metadata_is_never_used_for_a_later_value() -> None:
    """Regression for the value/metadata mismatch: the first row of a month
    carries provider A, the published value comes from the second row of
    provider B."""
    first = _obs(
        "fx",
        date(2026, 3, 2),
        1.10,
        source_id="first_source",
        frequency=Frequency.DAILY,
        available_at=date(2026, 3, 3),
    )
    second = _obs(
        "fx",
        date(2026, 3, 29),
        1.20,
        source_id="second_source",
        frequency=Frequency.DAILY,
        available_at=date(2026, 3, 30),
        revision=1,
    )
    payload = build_series(
        "fx", [first, second], label="FX", unit="index", publish_through=date(2026, 3, 31)
    )
    [point] = payload["points"]
    assert (point["value"], point["sourceId"], point["revision"]) == (1.20, "second_source", 1)


def test_missing_value_month_publishes_nothing_but_keeps_neighbours() -> None:
    obs = [
        _obs("gdp", date(2024, 5, 31), 3.0),
        _obs("gdp", date(2024, 6, 30), None),
        _obs("gdp", date(2024, 7, 31), 3.2),
    ]
    payload = build_series("gdp", obs, label="GDP growth", unit="%")
    assert [p["date"] for p in payload["points"]] == ["2024-05-31", "2024-07-31"]
    assert all(p["value"] is not None for p in payload["points"])


def test_mixed_statuses_publish_per_point_states() -> None:
    obs = [
        _obs("gdp", date(2023, 12, 31), 2.0, revision=2),
        _obs("gdp", date(2024, 12, 31), 2.5, status=ObservationStatus.PROVISIONAL),
        _obs("gdp", date(2025, 12, 31), 3.0),
    ]
    payload = build_series("gdp", obs, label="GDP growth", unit="%")
    statuses = {p["date"]: p["status"] for p in payload["points"]}
    assert statuses == {
        "2023-12-31": "revised",
        "2024-12-31": "provisional",
        "2025-12-31": "observed",
    }
    revisions = {p["date"]: p["revision"] for p in payload["points"]}
    assert revisions == {"2023-12-31": 2, "2024-12-31": 0, "2025-12-31": 0}


# -- native frequency vs. alignment ---------------------------------------


def test_daily_series_declares_daily_frequency() -> None:
    obs = [
        _obs("btc", date(2026, 8, 31), 60_000.0, frequency=Frequency.DAILY),
        _obs("btc", date(2026, 9, 30), 61_000.0, frequency=Frequency.DAILY),
    ]
    payload = build_series("btc", obs, label="Bitcoin", unit="USD")
    assert payload["frequency"] == "daily"
    assert payload["nativeFrequency"] == "daily"
    assert payload["alignment"] == "monthly"


def test_monthly_series_declares_monthly_frequency() -> None:
    obs = [_obs("cpi", date(2026, 8, 31), 3.1, frequency=Frequency.MONTHLY, unit="% YoY")]
    payload = build_series("cpi", obs, label="CPI", unit="% YoY")
    assert payload["frequency"] == "monthly"
    assert payload["alignment"] == "monthly"


def test_mixed_cadence_series_headline_is_the_most_common_native_cadence() -> None:
    # Five annual prints plus one monthly print: the series reads annual, and
    # nativeFrequency discloses both cadences.
    obs = [_obs("gdp", date(year, 12, 31), 2.0 + year - 2020) for year in range(2020, 2025)]
    obs.append(_obs("gdp", date(2025, 6, 30), 2.4, frequency=Frequency.MONTHLY))
    payload = build_series("gdp", obs, label="GDP", unit="%")
    assert payload["frequency"] == "annual"
    assert payload["nativeFrequency"] == ["annual", "monthly"]
    assert payload["alignment"] == "monthly"


def test_primary_frequency_prefers_the_most_common_then_the_finest() -> None:
    assert primary_frequency({"annual": 10, "monthly": 1}) == "annual"
    # A tie goes to the finer cadence, never to a coarser one.
    assert primary_frequency({"annual": 5, "monthly": 5}) == "monthly"
    # An unpublished series declares no cadence; the default matches the grid.
    assert primary_frequency({}) == "monthly"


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
    # Top-level `frequency` is the point-date grid; `alignment` says the same
    # thing explicitly. Neither claims a series' native cadence.
    assert snapshot["frequency"] == "monthly"
    assert snapshot["alignment"] == "monthly"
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
