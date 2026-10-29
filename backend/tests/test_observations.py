"""Canonical observation schema tests.

Focused on the invariants the product depends on: missing is never zero,
provenance is mandatory for sourced data, and illustrative data can never be
mixed into a sourced series.
"""

from __future__ import annotations

from datetime import date, datetime, timezone

import pytest
from pydantic import ValidationError

from otra.observations import (
    SCHEMA_VERSION,
    Frequency,
    Observation,
    ObservationStatus,
    SeriesDescriptor,
    ValidationStatus,
    assert_same_schema_version,
    summarise,
    validate_collection,
)

NOW = datetime(2026, 10, 29, 12, 0, tzinfo=timezone.utc)
SHA = "a" * 64


def make_obs(**overrides: object) -> Observation:
    base: dict[str, object] = {
        "series_id": "mkt.us10y",
        "entity": "US",
        "indicator": "us10y",
        "metric": "level",
        "period_start": date(2026, 9, 1),
        "period_end": date(2026, 9, 30),
        "value": 4.12,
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
    }
    base.update(overrides)
    return Observation.model_validate(base)


def make_illustrative(**overrides: object) -> Observation:
    base: dict[str, object] = {
        "series_id": "mkt.sp-500",
        "entity": "US",
        "indicator": "sp-500",
        "period_start": date(2026, 9, 1),
        "period_end": date(2026, 9, 30),
        "value": 5100.0,
        "unit": "index",
        "frequency": Frequency.MONTHLY,
        "status": ObservationStatus.ILLUSTRATIVE,
        "available_at": date(2026, 10, 1),
        "retrieved_at": NOW,
        "notes": "Synthetic reference data; not a measured observation.",
    }
    base.update(overrides)
    return Observation.model_validate(base)


# --------------------------------------------------------------------------
# Missing data is never zero
# --------------------------------------------------------------------------


def test_missing_value_is_none_not_zero() -> None:
    obs = make_obs(value=None)
    assert obs.value is None
    assert obs.is_missing is True
    assert obs.value != 0


def test_zero_is_a_legitimate_distinct_value() -> None:
    obs = make_obs(value=0.0)
    assert obs.value == 0.0
    assert obs.is_missing is False


def test_missing_and_zero_are_distinct_records() -> None:
    """The two must never be conflated - that is how zero-substitution happens."""
    missing = make_obs(value=None, period_start=date(2026, 8, 1), period_end=date(2026, 8, 31))
    zero = make_obs(value=0.0)
    assert missing.is_missing is True
    assert zero.is_missing is False
    assert missing.value != zero.value


# --------------------------------------------------------------------------
# Provenance is mandatory for sourced data
# --------------------------------------------------------------------------


def test_sourced_observation_requires_provenance() -> None:
    with pytest.raises(ValidationError, match="provenance"):
        make_obs(raw_checksum=None)


def test_sourced_observation_requires_source_ids() -> None:
    with pytest.raises(ValidationError, match="source_id"):
        make_obs(source_id=None, source_series_id=None)


def test_sourced_observation_requires_retrieved_at_tz() -> None:
    with pytest.raises(ValidationError, match="timezone-aware"):
        make_obs(retrieved_at=datetime(2026, 10, 29, 12, 0))


def test_checksum_must_be_sha256_hex() -> None:
    with pytest.raises(ValidationError, match="sha256"):
        make_obs(raw_checksum="not-a-checksum")


def test_full_provenance_is_accepted() -> None:
    obs = make_obs()
    assert obs.is_sourced is True
    assert obs.source_id == "us_treasury"
    assert obs.raw_checksum == SHA


# --------------------------------------------------------------------------
# Illustrative data is quarantined
# --------------------------------------------------------------------------


def test_illustrative_needs_a_disclosure_note() -> None:
    with pytest.raises(ValidationError, match="disclosure note"):
        make_illustrative(notes=None)


def test_illustrative_needs_no_provenance() -> None:
    obs = make_illustrative()
    assert obs.is_sourced is False
    assert obs.source_id is None


def test_illustrative_and_sourced_cannot_share_a_series() -> None:
    # Same unit and frequency, so the status rule (not an earlier check) is what fires.
    with pytest.raises(ValueError, match="mixes illustrative and sourced"):
        validate_collection(
            [
                make_obs(series_id="X"),
                make_illustrative(series_id="X", unit="%"),
            ]
        )


def test_duplicate_periods_are_rejected() -> None:
    with pytest.raises(ValueError, match="duplicate period"):
        validate_collection(
            [
                make_obs(),
                make_obs(value=4.2),
            ]
        )


def test_mixed_units_are_rejected() -> None:
    with pytest.raises(ValueError, match="mixes units"):
        validate_collection(
            [
                make_obs(),
                make_obs(unit="index", period_start=date(2026, 7, 1), period_end=date(2026, 7, 31)),
            ]
        )


def test_mixed_frequencies_are_rejected() -> None:
    with pytest.raises(ValueError, match="mixes frequencies"):
        validate_collection(
            [
                make_obs(),
                make_obs(
                    frequency=Frequency.QUARTERLY,
                    period_start=date(2026, 7, 1),
                    period_end=date(2026, 9, 30),
                ),
            ]
        )


# --------------------------------------------------------------------------
# Period sanity
# --------------------------------------------------------------------------


def test_period_end_must_not_precede_start() -> None:
    with pytest.raises(ValidationError, match="before period_start"):
        make_obs(period_start=date(2026, 9, 30), period_end=date(2026, 9, 1))


def test_available_at_must_not_precede_period_end() -> None:
    with pytest.raises(ValidationError, match="precedes period_end"):
        make_obs(available_at=date(2026, 9, 1))


def test_available_at_equal_to_period_end_is_allowed() -> None:
    obs = make_obs(available_at=date(2026, 9, 30))
    assert obs.available_at == obs.period_end


# --------------------------------------------------------------------------
# Period labels and summarisation
# --------------------------------------------------------------------------


def test_period_labels_match_frequency() -> None:
    assert make_obs().period_label == "2026-09"
    quarterly = make_obs(
        period_start=date(2026, 7, 1), period_end=date(2026, 9, 30), frequency=Frequency.QUARTERLY
    )
    assert quarterly.period_label == "2026-Q3"
    annual = make_obs(
        period_start=date(2026, 1, 1),
        period_end=date(2026, 12, 31),
        frequency=Frequency.ANNUAL,
        # 2026 annual data cannot be available before its period ends.
        available_at=date(2027, 2, 1),
    )
    assert annual.period_label == "2026"


def test_summarise_counts_missing_separately() -> None:
    summary = summarise([make_obs(), make_obs(value=None, period_start=date(2026, 8, 1), period_end=date(2026, 8, 31))])
    assert summary["observations"] == 2
    assert summary["missing_values"] == 1
    assert summary["sourced"] == 2
    assert summary["illustrative"] == 0
    assert summary["schema_version"] == SCHEMA_VERSION


def test_summarise_never_leaks_values() -> None:
    """Summaries go into logs and manifests; they must not carry measured values."""
    import json

    payload = json.dumps(summarise([make_obs(value=999.99)]))
    assert "999" not in payload


# --------------------------------------------------------------------------
# Schema versioning
# --------------------------------------------------------------------------


def test_schema_version_is_enforced_on_read() -> None:
    assert_same_schema_version({"schema_version": SCHEMA_VERSION})


def test_wrong_schema_version_is_rejected() -> None:
    with pytest.raises(ValueError, match="schema_version"):
        assert_same_schema_version({"schema_version": SCHEMA_VERSION + 1})


def test_missing_schema_version_is_rejected() -> None:
    with pytest.raises(ValueError, match="schema_version"):
        assert_same_schema_version({})


# --------------------------------------------------------------------------
# Series descriptors
# --------------------------------------------------------------------------


def test_series_descriptor_requires_series_id_when_source_set() -> None:
    with pytest.raises(ValidationError, match="source_series_id"):
        SeriesDescriptor(
            series_id="mkt.us10y",
            name="US 10-year Treasury",
            entity="US",
            indicator="us10y",
            unit="%",
            frequency=Frequency.MONTHLY,
            source_id="us_treasury",
        )


def test_series_descriptor_accepts_sourced_pair() -> None:
    d = SeriesDescriptor(
        series_id="mkt.us10y",
        name="US 10-year Treasury",
        entity="US",
        indicator="us10y",
        unit="%",
        frequency=Frequency.MONTHLY,
        source_id="us_treasury",
        source_series_id="10 Yr",
    )
    assert d.source_id == "us_treasury"


def test_unknown_fields_are_rejected() -> None:
    with pytest.raises(ValidationError):
        make_obs(surprise="field")  # type: ignore[call-arg]


def test_observation_is_immutable() -> None:
    obs = make_obs()
    with pytest.raises(ValidationError):
        obs.value = 1.0  # type: ignore[misc]
