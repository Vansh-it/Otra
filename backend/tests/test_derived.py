"""Tests for the derived snapshot payload (signals, yield curve, freshness)."""

from __future__ import annotations

from datetime import date, datetime, timezone
from types import SimpleNamespace

import pytest

from otra.derived import (
    build_freshness,
    build_signals,
    build_yield_curve,
    finite,
    signal_series_ids,
)
from otra.observations import (
    Frequency,
    Observation,
    ObservationStatus,
    SeriesDescriptor,
    ValidationStatus,
)


def obs(
    series_id: str,
    period_end: date,
    value: float | None,
    *,
    unit: str = "%",
    frequency: Frequency = Frequency.MONTHLY,
    source: str = "test_source",
) -> Observation:
    return Observation(
        series_id=series_id,
        entity="US",
        indicator="test",
        metric="level",
        period_start=period_end,
        period_end=period_end,
        value=value,
        unit=unit,
        frequency=frequency,
        status=ObservationStatus.FINAL,
        validation=ValidationStatus.VALIDATED,
        available_at=period_end,
        retrieved_at=datetime.now(timezone.utc),
        source_id=source,
        source_series_id="TEST",
        provenance_url="https://example.org/data",
        raw_checksum="a" * 64,
    )


class FakeStore:
    def __init__(self, data: dict[str, list[Observation]]):
        self._data = data

    def read_series(self, series_id: str) -> list[Observation]:
        return self._data.get(series_id, [])

    def series_descriptors(self) -> list[SeriesDescriptor]:
        return [
            SeriesDescriptor(
                series_id=series_id,
                name=series_id,
                entity="US",
                indicator="test",
                unit=rows[0].unit if rows else "%",
                frequency=rows[0].frequency if rows else Frequency.MONTHLY,
                source_id="test_source",
                source_series_id="TEST",
            )
            for series_id, rows in self._data.items()
        ]


def registry(*rules: SimpleNamespace) -> SimpleNamespace:
    return SimpleNamespace(metrics=SimpleNamespace(signals=list(rules)))


def rule(**kwargs) -> SimpleNamespace:
    base = dict(
        id="s1",
        name="Signal",
        economy="united-states",
        indicator="labour",
        threshold=4.0,
        operator="above",
        unit="%",
        caveat="c",
    )
    base.update(kwargs)
    return SimpleNamespace(**base)


# -- mapping ---------------------------------------------------------------


def test_eurozone_inflation_maps_to_eurostat_series() -> None:
    assert signal_series_ids("eurozone", "inflation") == ["ea20.hicp_inflation"]


def test_unmapped_economy_dimension_yields_no_series() -> None:
    # No Eurozone-wide growth series is ingested; Germany is not a proxy.
    assert signal_series_ids("eurozone", "growth") == []


def test_unknown_indicator_is_not_guessed() -> None:
    assert signal_series_ids("united-states", "housing") == []


def test_us_inflation_uses_monthly_cpi() -> None:
    # The annual World Bank figure is still published, but a monthly CPI now
    # exists, so the US inflation signal reads the monthly series.
    assert signal_series_ids("united-states", "inflation") == ["us.cpi_yoy"]


def test_us_real_rate_uses_monthly_aligned_legs() -> None:
    """Both legs must share a period end, or the reading can never update.

    A daily policy rate aligns with a monthly price index only when the two
    dates coincide, which is why the real-rate signal reads the monthly fed
    funds average rather than DFF.
    """
    assert signal_series_ids("united-states", "real") == [
        "us.policy_rate_monthly",
        "us.cpi_yoy",
    ]


# -- signals ---------------------------------------------------------------


def test_active_signal_reports_duration_and_percentile() -> None:
    store = FakeStore(
        {"us.unemployment": [obs("us.unemployment", date(2026, 1, 31), 3.9),
                             obs("us.unemployment", date(2026, 2, 31 - 3), 4.4)]}
    )
    payload = build_signals(store, registry(rule()))[0]
    assert payload["available"] is True
    assert payload["value"] == pytest.approx(4.4)
    assert payload["status"] == "Active"
    assert payload["duration"] == 1
    assert payload["observedAt"] == "2026-02-28"
    assert payload["sources"] == ["test_source"]


def test_missing_series_is_unavailable_not_zero() -> None:
    payload = build_signals(FakeStore({}), registry(rule()))[0]
    assert payload["available"] is False
    assert payload["value"] is None
    assert payload["status"] == "Unavailable"


def test_gaps_do_not_become_values() -> None:
    store = FakeStore(
        {
            "us.unemployment": [
                obs("us.unemployment", date(2026, 1, 31), 4.5),
                obs("us.unemployment", date(2026, 2, 28), None),
            ]
        }
    )
    payload = build_signals(store, registry(rule()))[0]
    assert payload["value"] == pytest.approx(4.5)
    assert payload["observedAt"] == "2026-01-31"


def test_real_rate_signal_requires_both_legs() -> None:
    store = FakeStore(
        {
            "us.policy_rate_monthly": [obs("us.policy_rate_monthly", date(2026, 1, 31), 4.0)],
            "us.cpi_yoy": [obs("us.cpi_yoy", date(2026, 1, 31), 3.0)],
        }
    )
    payload = build_signals(store, registry(rule(indicator="real", threshold=1.0)))[0]
    assert payload["available"] is True
    assert payload["value"] == pytest.approx(1.0)
    assert payload["status"] == "Watch"  # strictly above 1.0 is Active


def test_real_rate_signal_is_dated_by_the_aligned_period() -> None:
    """A newer policy print must not date a reading whose price leg is older.

    The real rate is only observable in periods both legs cover, so when CPI
    lags the policy series the reading is observed at the last matched month,
    not at the newest policy observation.
    """
    store = FakeStore(
        {
            "us.policy_rate_monthly": [
                obs("us.policy_rate_monthly", date(2025, 12, 31), 4.0),
                obs("us.policy_rate_monthly", date(2026, 10, 31), 3.5),
            ],
            "us.cpi_yoy": [obs("us.cpi_yoy", date(2025, 12, 31), 3.0)],
        }
    )
    payload = build_signals(store, registry(rule(indicator="real", threshold=1.0)))[0]
    assert payload["value"] == pytest.approx(1.0)
    assert payload["observedAt"] == "2025-12-31"


# -- yield curve -----------------------------------------------------------


def test_curve_spreads_and_inversion() -> None:
    store = FakeStore(
        {
            "yc.us.10y": [obs("yc.us.10y", date(2026, 10, 28), 4.20, frequency=Frequency.DAILY)],
            "yc.us.2y": [obs("yc.us.2y", date(2026, 10, 28), 3.90, frequency=Frequency.DAILY)],
            "yc.us.3m": [obs("yc.us.3m", date(2026, 10, 28), 4.50, frequency=Frequency.DAILY)],
        }
    )
    curve = build_yield_curve(store)
    assert curve["available"] is True
    assert curve["asOf"] == "2026-10-28"
    assert curve["spread10y2y"] == pytest.approx(0.3)
    assert curve["spread10y3m"] == pytest.approx(-0.3)
    assert curve["classification"] == "Inverted"


def test_curve_omits_missing_tenors() -> None:
    store = FakeStore(
        {
            "yc.us.10y": [obs("yc.us.10y", date(2026, 10, 28), 4.2, frequency=Frequency.DAILY)],
            "yc.us.2y": [obs("yc.us.2y", date(2026, 10, 28), None, frequency=Frequency.DAILY)],
        }
    )
    curve = build_yield_curve(store)
    # Only one tenor has a value: insufficient for a curve, and the gap is
    # never filled from a neighbouring date or maturity.
    assert curve["available"] is False
    assert curve["classification"] == "Unavailable"


def test_curve_uses_most_recent_date_with_enough_tenors() -> None:
    store = FakeStore(
        {
            "yc.us.10y": [
                obs("yc.us.10y", date(2026, 10, 27), 4.1, frequency=Frequency.DAILY),
                obs("yc.us.10y", date(2026, 10, 28), 4.2, frequency=Frequency.DAILY),
            ],
            "yc.us.2y": [
                obs("yc.us.2y", date(2026, 10, 27), 3.8, frequency=Frequency.DAILY),
                obs("yc.us.2y", date(2026, 10, 28), 3.9, frequency=Frequency.DAILY),
            ],
            "yc.us.3m": [
                obs("yc.us.3m", date(2026, 10, 27), 4.4, frequency=Frequency.DAILY),
                obs("yc.us.3m", date(2026, 10, 28), 4.5, frequency=Frequency.DAILY),
            ],
        }
    )
    curve = build_yield_curve(store)
    assert curve["asOf"] == "2026-10-28"


# -- freshness / helpers ---------------------------------------------------


def test_freshness_reports_latest_period_and_availability() -> None:
    store = FakeStore(
        {
            "us.inflation": [
                obs("us.inflation", date(2024, 12, 31), 2.9, frequency=Frequency.ANNUAL),
                obs("us.inflation", date(2025, 12, 31), 3.1, frequency=Frequency.ANNUAL),
            ],
            "us.empty": [obs("us.empty", date(2025, 12, 31), None)],
        }
    )
    payload = build_freshness(store)
    by_id = {entry["id"]: entry for entry in payload["series"]}
    assert by_id["us.inflation"]["latestPeriod"] == "2025-12-31"
    assert by_id["us.inflation"]["observations"] == 2
    assert by_id["us.inflation"]["status"] == "available"
    assert by_id["us.empty"]["status"] == "unavailable"


@pytest.mark.parametrize("value", [float("nan"), float("inf"), "x", None])
def test_non_finite_values_are_not_published(value: object) -> None:
    assert finite(value) is None


def test_finite_preserves_real_numbers() -> None:
    assert finite("4.25") == pytest.approx(4.25)
    assert finite(0) == 0.0
