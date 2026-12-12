"""Adapter tests.

These run against **real provider payloads** captured on 2026-10-29 (see
``tests/fixtures/``), not hand-written samples, so they exercise the actual
parsing path. No network access.

The central property under test: a value the provider omits becomes ``None``,
never ``0`` and never an interpolation.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from otra.adapters.base import AdapterError, parse_optional_float
from otra.adapters.treasury import TreasuryYieldCurveAdapter, series_id_for
from otra.adapters.world_bank import WorldBankAdapter, build_request_url
from otra.observations import Frequency, ObservationStatus

FIXTURES = Path(__file__).parent / "fixtures"
NOW = datetime(2026, 10, 29, 12, 0, tzinfo=timezone.utc)
SHA = "c" * 64
URL = "https://home.treasury.gov/resource-center/data-chart-center/interest-rates"


def load(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


# --------------------------------------------------------------------------
# Value parsing: missing stays missing
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("", None),
        ("N/A", None),
        ("n/a", None),
        ("..", None),
        ("-", None),
        (None, None),
        (float("nan"), None),
        ("4.07", 4.07),
        (4.07, 4.07),
        (0, 0.0),  # a real zero must survive as zero
        ("0", 0.0),
        ("1,234.5", 1234.5),
    ],
)
def test_parse_optional_float_preserves_missing(raw: object, expected: float | None) -> None:
    assert parse_optional_float(raw) == expected


def test_parse_optional_float_rejects_garbage() -> None:
    with pytest.raises(AdapterError, match="unparseable"):
        parse_optional_float("not-a-number")


def test_parse_optional_float_rejects_boolean() -> None:
    with pytest.raises(AdapterError, match="boolean"):
        parse_optional_float(True)


def test_missing_and_zero_stay_distinct_through_parsing() -> None:
    missing = parse_optional_float("N/A")
    zero = parse_optional_float("0")
    # Missing is None; zero is a real measurement. They must never collapse.
    assert missing is None
    assert zero == 0.0
    assert missing != zero


# --------------------------------------------------------------------------
# Treasury adapter (real CSV fixture)
# --------------------------------------------------------------------------


@pytest.fixture(scope="module")
def treasury_result():
    adapter = TreasuryYieldCurveAdapter()
    return adapter.parse(
        load("treasury_yield_curve_2026.csv"),
        retrieved_at=NOW,
        raw_checksum=SHA,
        provenance_url=URL,
    )


def test_treasury_parses_expected_row_and_tenor_counts(treasury_result) -> None:
    # 12 data rows x 15 emitted series: 14 maturity columns, with the 10-year
    # published under both its market id and its curve id.
    assert len(treasury_result.observations) == 12 * 15
    assert len(treasury_result.descriptors) == 15


def test_treasury_ten_year_maps_to_market_series_id(treasury_result) -> None:
    """The 10-year column must land on the id the frontend already uses."""
    ten_year = [o for o in treasury_result.observations if o.series_id == "mkt.us10y"]
    assert len(treasury_result.observations) > 0
    assert len(ten_year) == 12
    assert {o.source_series_id for o in ten_year} == {"10 Yr"}


def test_treasury_ten_year_also_feeds_the_curve(treasury_result) -> None:
    """The curve's long end must exist, or 10Y spreads can never be computed."""
    curve_ten_year = [o for o in treasury_result.observations if o.series_id == "yc.us.10y"]
    assert len(curve_ten_year) == 12
    assert {o.source_series_id for o in curve_ten_year} == {"10 Yr"}


def test_treasury_other_tenors_use_yield_curve_ids(treasury_result) -> None:
    ids = {o.series_id for o in treasury_result.observations}
    assert "yc.us.2y" in ids
    assert "yc.us.30y" in ids
    assert "yc.us.1_5m" in ids
    assert "mkt.us10y" in ids


def test_treasury_first_row_values_match_fixture(treasury_result) -> None:
    """Assert against the real captured numbers, not a placeholder."""
    latest = [
        o
        for o in treasury_result.observations
        if o.series_id == "mkt.us10y" and o.period_end == date(2026, 10, 28)
    ]
    assert len(latest) == 1
    assert latest[0].value == 5.05


def test_treasury_dates_are_parsed_as_us_format(treasury_result) -> None:
    days = {o.period_end for o in treasury_result.observations}
    assert date(2026, 10, 28) in days
    assert date(2026, 10, 13) in days
    assert len(days) == 12


def test_treasury_daily_frequency_and_same_day_availability(treasury_result) -> None:
    for obs in treasury_result.observations:
        assert obs.frequency is Frequency.DAILY
        assert obs.period_start == obs.period_end
        # A same-day published rate cannot precede its own date.
        assert obs.available_at >= obs.period_end


def test_treasury_observations_carry_full_provenance(treasury_result) -> None:
    for obs in treasury_result.observations:
        assert obs.source_id == "us_treasury"
        assert obs.raw_checksum == SHA
        assert obs.provenance_url == URL
        assert obs.is_sourced is True


def test_treasury_descriptors_declare_attribution(treasury_result) -> None:
    for descriptor in treasury_result.descriptors:
        assert descriptor.attribution == "U.S. Department of the Treasury"
        assert descriptor.docs_url.startswith("https://")
        assert descriptor.source_id == "us_treasury"


def test_series_id_for_special_cases_ten_year() -> None:
    assert series_id_for("10y") == "mkt.us10y"
    assert series_id_for("2y") == "yc.us.2y"


# --------------------------------------------------------------------------
# Treasury: missing-data and malformed-input handling
# --------------------------------------------------------------------------


def test_treasury_blank_and_na_become_none_not_zero() -> None:
    payload = (
        'Date,"1 Mo","10 Yr"\n'
        "10/28/2026,N/A,\n"
        "10/27/2026,4.10,5.00\n"
    ).encode("utf-8")
    result = TreasuryYieldCurveAdapter().parse(
        payload, retrieved_at=NOW, raw_checksum=SHA, provenance_url=URL
    )
    by_key = {(o.series_id, o.period_end): o.value for o in result.observations}

    assert by_key[("yc.us.1m", date(2026, 10, 28))] is None
    assert by_key[("mkt.us10y", date(2026, 10, 28))] is None
    assert by_key[("yc.us.1m", date(2026, 10, 27))] == 4.10
    assert by_key[("mkt.us10y", date(2026, 10, 27))] == 5.00


def test_treasury_missing_is_not_counted_as_zero() -> None:
    payload = b'Date,"1 Mo"\n10/28/2026,\n'
    result = TreasuryYieldCurveAdapter().parse(
        payload, retrieved_at=NOW, raw_checksum=SHA, provenance_url=URL
    )
    (obs,) = result.observations
    assert obs.value is None
    assert obs.is_missing is True


def test_treasury_absent_column_produces_no_series() -> None:
    """A maturity missing from the header must not yield a fabricated series."""
    payload = b'Date,"1 Mo"\n10/28/2026,4.07\n'
    result = TreasuryYieldCurveAdapter().parse(
        payload, retrieved_at=NOW, raw_checksum=SHA, provenance_url=URL
    )
    ids = {o.series_id for o in result.observations}
    assert ids == {"yc.us.1m"}
    assert "mkt.us10y" not in ids


def test_treasury_rejects_header_without_date() -> None:
    payload = b'"Timestamp","1 Mo"\n10/28/2026,4.07\n'
    with pytest.raises(AdapterError, match="Date"):
        TreasuryYieldCurveAdapter().parse(
            payload, retrieved_at=NOW, raw_checksum=SHA, provenance_url=URL
        )


def test_treasury_rejects_empty_payload() -> None:
    with pytest.raises(AdapterError, match="empty"):
        TreasuryYieldCurveAdapter().parse(
            b"", retrieved_at=NOW, raw_checksum=SHA, provenance_url=URL
        )


def test_treasury_rejects_header_only() -> None:
    with pytest.raises(AdapterError, match="no data rows"):
        TreasuryYieldCurveAdapter().parse(
            b'Date,"1 Mo"\n', retrieved_at=NOW, raw_checksum=SHA, provenance_url=URL
        )


def test_treasury_rejects_unknown_maturities() -> None:
    with pytest.raises(AdapterError, match="no recognised maturity"):
        TreasuryYieldCurveAdapter().parse(
            b'Date,"Weird Column"\n10/28/2026,4.07\n',
            retrieved_at=NOW,
            raw_checksum=SHA,
            provenance_url=URL,
        )


def test_treasury_rejects_short_row() -> None:
    payload = b'Date,"1 Mo","10 Yr"\n10/28/2026,4.07\n'
    with pytest.raises(AdapterError, match="fields"):
        TreasuryYieldCurveAdapter().parse(
            payload, retrieved_at=NOW, raw_checksum=SHA, provenance_url=URL
        )


def test_treasury_skips_blank_trailing_lines() -> None:
    payload = b'Date,"1 Mo"\n10/28/2026,4.07\n\n'
    result = TreasuryYieldCurveAdapter().parse(
        payload, retrieved_at=NOW, raw_checksum=SHA, provenance_url=URL
    )
    assert len(result.observations) == 1


# --------------------------------------------------------------------------
# World Bank adapter (real JSON fixture)
# --------------------------------------------------------------------------


@pytest.fixture(scope="module")
def wb_result():
    adapter = WorldBankAdapter()
    return adapter.parse(
        load("worldbank_us_inflation.json"),
        retrieved_at=NOW,
        raw_checksum=SHA,
        provenance_url="https://api.worldbank.org/",
        entity="United States",
        series_id="econ.united-states.inflation",
        indicator_name="Consumer inflation",
    )


def test_world_bank_parses_real_fixture(wb_result) -> None:
    assert len(wb_result.observations) == 1
    (obs,) = wb_result.observations
    assert obs.series_id == "econ.united-states.inflation"
    assert obs.entity == "United States"


def test_world_bank_value_matches_fixture(wb_result) -> None:
    (obs,) = wb_result.observations
    assert obs.value == pytest.approx(2.94952520485207)


def test_world_bank_year_becomes_annual_period(wb_result) -> None:
    (obs,) = wb_result.observations
    assert obs.period_start == date(2024, 1, 1)
    assert obs.period_end == date(2024, 12, 31)
    assert obs.frequency is Frequency.ANNUAL


def test_world_bank_indicator_code_is_read_from_payload(wb_result) -> None:
    """The adapter must not trust a caller-supplied code over the payload."""
    (obs,) = wb_result.observations
    assert obs.source_series_id == "FP.CPI.TOTL.ZG"


def test_world_bank_descriptor_links_to_indicator(wb_result) -> None:
    (descriptor,) = wb_result.descriptors
    assert descriptor.source_series_id == "FP.CPI.TOTL.ZG"
    assert "FP.CPI.TOTL.ZG" in (descriptor.docs_url or "")
    assert descriptor.attribution == "World Bank Open Data"


def test_world_bank_null_value_is_none_not_zero() -> None:
    payload = json.dumps(
        [
            {"page": 1, "pages": 1, "per_page": 200, "total": 2, "lastupdated": "2026-10-08"},
            [
                {
                    "indicator": {"id": "FP.CPI.TOTL.ZG", "value": "x"},
                    "country": {"id": "US", "value": "United States"},
                    "countryiso3code": "USA",
                    "date": "2024",
                    "value": 2.9,
                    "obs_status": "",
                    "decimal": 1,
                },
                {
                    "indicator": {"id": "FP.CPI.TOTL.ZG", "value": "x"},
                    "country": {"id": "US", "value": "United States"},
                    "countryiso3code": "USA",
                    "date": "2023",
                    "value": None,
                    "obs_status": "",
                    "decimal": 1,
                },
            ],
        ]
    ).encode("utf-8")
    result = WorldBankAdapter().parse(
        payload,
        retrieved_at=NOW,
        raw_checksum=SHA,
        provenance_url="https://api.worldbank.org/",
        entity="United States",
        series_id="econ.united-states.inflation",
        indicator_name="Consumer inflation",
    )
    values = {o.period_start.year: o.value for o in result.observations}
    assert values[2024] == pytest.approx(2.9)
    assert values[2023] is None


def test_world_bank_empty_data_is_valid_not_an_error() -> None:
    """No observations is a real result, not a reason to invent rows."""
    payload = json.dumps([{"page": 0, "pages": 0, "total": 0}, []]).encode("utf-8")
    result = WorldBankAdapter().parse(
        payload,
        retrieved_at=NOW,
        raw_checksum=SHA,
        provenance_url="https://api.worldbank.org/",
        entity="X",
        series_id="s",
        indicator_name="n",
    )
    assert result.observations == []
    assert result.descriptors == []


def test_world_bank_null_data_section_is_treated_as_empty() -> None:
    payload = json.dumps([{"page": 1}, None]).encode("utf-8")
    result = WorldBankAdapter().parse(
        payload,
        retrieved_at=NOW,
        raw_checksum=SHA,
        provenance_url="https://api.worldbank.org/",
        entity="X",
        series_id="s",
        indicator_name="n",
    )
    assert result.observations == []


def test_world_bank_rejects_malformed_json() -> None:
    with pytest.raises(AdapterError, match="not valid JSON"):
        WorldBankAdapter().parse(
            b"not json",
            retrieved_at=NOW,
            raw_checksum=SHA,
            provenance_url="https://api.worldbank.org/",
            entity="X",
            series_id="s",
            indicator_name="n",
        )


def test_world_bank_rejects_wrong_envelope() -> None:
    with pytest.raises(AdapterError, match="metadata, data"):
        WorldBankAdapter().parse(
            b'{"unexpected": "shape"}',
            retrieved_at=NOW,
            raw_checksum=SHA,
            provenance_url="https://api.worldbank.org/",
            entity="X",
            series_id="s",
            indicator_name="n",
        )


def test_world_bank_rejects_mixed_indicators() -> None:
    payload = json.dumps(
        [
            {"page": 1},
            [
                {"indicator": {"id": "A"}, "date": "2024", "value": 1},
                {"indicator": {"id": "B"}, "date": "2024", "value": 2},
            ],
        ]
    ).encode("utf-8")
    with pytest.raises(AdapterError, match="mixes indicators"):
        WorldBankAdapter().parse(
            payload,
            retrieved_at=NOW,
            raw_checksum=SHA,
            provenance_url="https://api.worldbank.org/",
            entity="X",
            series_id="s",
            indicator_name="n",
        )


def test_world_bank_rejects_row_without_indicator_id() -> None:
    payload = json.dumps([{"page": 1}, [{"date": "2024", "value": 1}]]).encode("utf-8")
    with pytest.raises(AdapterError, match="indicator.id"):
        WorldBankAdapter().parse(
            payload,
            retrieved_at=NOW,
            raw_checksum=SHA,
            provenance_url="https://api.worldbank.org/",
            entity="X",
            series_id="s",
            indicator_name="n",
        )


def test_world_bank_rejects_unparseable_year() -> None:
    payload = json.dumps(
        [{"page": 1}, [{"indicator": {"id": "A"}, "date": "not-a-year", "value": 1}]]
    ).encode("utf-8")
    with pytest.raises(AdapterError, match="year"):
        WorldBankAdapter().parse(
            payload,
            retrieved_at=NOW,
            raw_checksum=SHA,
            provenance_url="https://api.worldbank.org/",
            entity="X",
            series_id="s",
            indicator_name="n",
        )


def test_world_bank_available_at_is_after_year_end(wb_result) -> None:
    (obs,) = wb_result.observations
    assert obs.available_at >= obs.period_end


# --------------------------------------------------------------------------
# Request URL construction
# --------------------------------------------------------------------------


def test_world_bank_request_url_shape() -> None:
    url = build_request_url("US", "FP.CPI.TOTL.ZG")
    assert url.startswith("https://api.worldbank.org/v2/country/US/indicator/FP.CPI.TOTL.ZG")
    assert "format=json" in url
    # The full 1960-present history must be requested in one page. `mrnev`
    # (most recent non-empty value only) would collapse a 66-year indicator
    # to a single published point, so it may never appear.
    assert "mrnev" not in url
    assert f"date=1960%3A{date.today().year}" in url


def test_world_bank_request_url_encodes_country_and_indicator() -> None:
    url = build_request_url("GB", "NY.GDP.MKTP.KD.ZG")
    assert "/country/GB/" in url
    assert "/indicator/NY.GDP.MKTP.KD.ZG" in url
