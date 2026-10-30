"""Tests for the FRED adapter, using a recorded payload shape (no network)."""

from __future__ import annotations

import json
from datetime import date, datetime, timezone

import pytest

from otra.adapters.fred import FredObservationsAdapter, build_observations_url, period_bounds
from otra.observations import Frequency

RETRIEVED = datetime(2026, 10, 30, 12, 0, tzinfo=timezone.utc)
CHECKSUM = "b" * 64


def payload(rows: list[dict[str, str]]) -> bytes:
    return json.dumps({"realtime_start": "2026-10-30", "observations": rows}).encode()


def parse(rows, **kwargs):
    params = dict(
        entity="US",
        series_id="us.policy_rate",
        indicator="DFF",
        unit="%",
        frequency="daily",
    )
    params.update(kwargs)
    return FredObservationsAdapter().parse(
        payload(rows),
        retrieved_at=RETRIEVED,
        raw_checksum=CHECKSUM,
        provenance_url="https://api.stlouisfed.org/fred/series/observations?series_id=DFF",
        **params,
    )


def test_missing_token_becomes_none_never_zero() -> None:
    result = parse(
        [
            {"date": "2026-10-28", "value": "."},
            {"date": "2026-10-29", "value": "3.87"},
        ]
    )
    assert result.observations[0].value is None
    assert result.observations[1].value == pytest.approx(3.87)


def test_daily_observation_bounds_are_the_day() -> None:
    result = parse([{"date": "2026-10-29", "value": "3.87"}])
    row = result.observations[0]
    assert row.period_start == date(2026, 10, 29)
    assert row.period_end == date(2026, 10, 29)
    assert row.frequency is Frequency.DAILY
    assert row.source_id == "fred"
    assert row.raw_checksum == CHECKSUM


def test_monthly_bounds_cover_the_calendar_month() -> None:
    start, end = period_bounds(Frequency.MONTHLY, date(2026, 2, 1))
    assert (start, end) == (date(2026, 2, 1), date(2026, 2, 28))


def test_annual_bounds_cover_the_year() -> None:
    assert period_bounds(Frequency.ANNUAL, date(2026, 5, 4)) == (
        date(2026, 1, 1),
        date(2026, 12, 31),
    )


def test_empty_observations_is_an_error() -> None:
    with pytest.raises(ValueError, match="empty"):
        parse([])


def test_malformed_json_is_rejected() -> None:
    with pytest.raises(ValueError, match="not valid JSON"):
        FredObservationsAdapter().parse(
            b"<html>blocked</html>",
            retrieved_at=RETRIEVED,
            raw_checksum=CHECKSUM,
            provenance_url="https://api.stlouisfed.org/x",
            entity="US",
            series_id="us.policy_rate",
            indicator="DFF",
            unit="%",
            frequency="daily",
        )


def test_unparseable_value_is_rejected_not_dropped() -> None:
    with pytest.raises(ValueError, match="unparseable value"):
        parse([{"date": "2026-10-29", "value": "not-a-number"}])


def test_unknown_frequency_is_rejected() -> None:
    with pytest.raises(ValueError, match="frequency"):
        parse([{"date": "2026-10-29", "value": "1.0"}], frequency="hourly")


def test_url_requires_a_key_and_never_embeds_it_when_absent() -> None:
    with pytest.raises(ValueError, match="FRED_API_KEY"):
        build_observations_url("DFF", api_key="")
    url = build_observations_url("DFF", api_key="secret-value")
    assert url.startswith("https://api.stlouisfed.org/")
    assert "series_id=DFF" in url
