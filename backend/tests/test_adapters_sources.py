"""Tests for the BLS, ECB, CoinGecko and Eurostat adapters.

All fixtures are real provider payloads captured over TLS on 2026-10-29. No
network access. The recurring property under test: a provider-reported missing
value becomes ``None``, never ``0`` - including the genuine BLS October 2025
gap caused by the 2025 lapse in appropriations.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from otra.adapters.base import AdapterError
from otra.adapters.bls import BlsApiAdapter, build_request_url as bls_url
from otra.adapters.coingecko import (
    CoinGeckoMarketChartAdapter,
    build_market_chart_url,
)
from otra.adapters.ecb import EcbSdmxAdapter, build_reference_rate_url
from otra.adapters.eurostat import (
    EurostatJsonStatAdapter,
    build_hicp_url,
    _parse_time_code,
)
from otra.observations import Frequency

FIXTURES = Path(__file__).parent / "fixtures"
NOW = datetime(2026, 10, 29, 12, 0, tzinfo=timezone.utc)
SHA = "d" * 64


def load(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


# ==========================================================================
# BLS
# ==========================================================================


@pytest.fixture(scope="module")
def bls_result():
    return BlsApiAdapter().parse(
        load("bls_unemployment.json"),
        retrieved_at=NOW,
        raw_checksum=SHA,
        provenance_url="https://api.bls.gov/",
        entity="United States",
        series_id="econ.united-states.labour",
        indicator="Unemployment",
        unit="%",
    )


def test_bls_parses_every_month(bls_result) -> None:
    # 33 monthly rows; no M13 annual averages in this payload.
    assert len(bls_result.observations) == 33
    assert all(o.frequency is Frequency.MONTHLY for o in bls_result.observations)


def test_bls_latest_value_matches_fixture(bls_result) -> None:
    sep_2026 = [
        o
        for o in bls_result.observations
        if o.period_end == date(2026, 9, 30)
    ]
    assert len(sep_2026) == 1
    assert sep_2026[0].value == pytest.approx(4.2)


def test_bls_missing_month_is_none_not_zero(bls_result) -> None:
    """Oct 2025 was unavailable (2025 lapse in appropriations) in the real data."""
    oct_2025 = [
        o for o in bls_result.observations if o.period_end == date(2025, 10, 31)
    ]
    assert len(oct_2025) == 1
    assert oct_2025[0].value is None
    assert oct_2025[0].is_missing is True


def test_bls_missing_and_zero_are_distinct(bls_result) -> None:
    missing = [o for o in bls_result.observations if o.is_missing]
    assert len(missing) == 1
    assert missing[0].period_end == date(2025, 10, 31)
    # No observation in this series is a real zero; the distinction holds.
    assert all(o.value is None or o.value != 0 for o in bls_result.observations)


def test_bls_series_id_read_from_payload(bls_result) -> None:
    assert {o.source_series_id for o in bls_result.observations} == {"LNS14000000"}


def test_bls_monthly_periods_are_correct(bls_result) -> None:
    jan_2026 = [o for o in bls_result.observations if o.period_end == date(2026, 1, 31)]
    assert len(jan_2026) == 1
    assert jan_2026[0].period_start == date(2026, 1, 1)


def test_bls_descriptor_declares_attribution(bls_result) -> None:
    (descriptor,) = bls_result.descriptors
    assert descriptor.attribution == "U.S. Bureau of Labor Statistics"
    assert descriptor.source_series_id == "LNS14000000"


def test_bls_skips_annual_average_by_default() -> None:
    payload = json.dumps(
        {
            "status": "REQUEST_SUCCEEDED",
            "Results": {
                "series": [
                    {
                        "seriesID": "X",
                        "data": [
                            {"year": "2025", "period": "M13", "value": "4.2"},
                            {"year": "2025", "period": "M06", "value": "4.1"},
                        ],
                    }
                ]
            },
        }
    ).encode("utf-8")
    result = BlsApiAdapter().parse(
        payload,
        retrieved_at=NOW,
        raw_checksum=SHA,
        provenance_url="u",
        entity="e",
        series_id="s",
        indicator="n",
        unit="%",
    )
    assert len(result.observations) == 1
    assert result.observations[0].frequency is Frequency.MONTHLY


def test_bls_includes_annual_average_when_asked() -> None:
    payload = json.dumps(
        {
            "status": "REQUEST_SUCCEEDED",
            "Results": {
                "series": [
                    {
                        "seriesID": "X",
                        "data": [
                            {"year": "2025", "period": "M13", "value": "4.2"},
                            {"year": "2025", "period": "M06", "value": "4.1"},
                        ],
                    }
                ]
            },
        }
    ).encode("utf-8")
    result = BlsApiAdapter().parse(
        payload,
        retrieved_at=NOW,
        raw_checksum=SHA,
        provenance_url="u",
        entity="e",
        series_id="s",
        indicator="n",
        unit="%",
        include_annual_average=True,
    )
    by_freq = {o.frequency for o in result.observations}
    assert by_freq == {Frequency.MONTHLY, Frequency.ANNUAL}
    annual = [o for o in result.observations if o.frequency is Frequency.ANNUAL]
    assert annual[0].series_id == "s.annual"
    assert annual[0].period_start == date(2025, 1, 1)


def test_bls_rejects_failed_status() -> None:
    payload = json.dumps(
        {"status": "REQUEST_FAILED", "message": ["bad series"], "Results": {}}
    ).encode("utf-8")
    with pytest.raises(AdapterError, match="did not succeed"):
        BlsApiAdapter().parse(
            payload,
            retrieved_at=NOW,
            raw_checksum=SHA,
            provenance_url="u",
            entity="e",
            series_id="s",
            indicator="n",
            unit="%",
        )


def test_bls_rejects_multiple_series() -> None:
    payload = json.dumps(
        {
            "status": "REQUEST_SUCCEEDED",
            "Results": {"series": [{"seriesID": "A", "data": []}, {"seriesID": "B", "data": []}]},
        }
    ).encode("utf-8")
    with pytest.raises(AdapterError, match="one at a time"):
        BlsApiAdapter().parse(
            payload,
            retrieved_at=NOW,
            raw_checksum=SHA,
            provenance_url="u",
            entity="e",
            series_id="s",
            indicator="n",
            unit="%",
        )


def test_bls_rejects_missing_series_id() -> None:
    payload = json.dumps(
        {"status": "REQUEST_SUCCEEDED", "Results": {"series": [{"data": []}]}}
    ).encode("utf-8")
    with pytest.raises(AdapterError, match="seriesID"):
        BlsApiAdapter().parse(
            payload,
            retrieved_at=NOW,
            raw_checksum=SHA,
            provenance_url="u",
            entity="e",
            series_id="s",
            indicator="n",
            unit="%",
        )


def test_bls_request_url_shape() -> None:
    url = bls_url("LNS14000000", 2024, 2026)
    assert url.startswith("https://api.bls.gov/publicAPI/v2/timeseries/data/LNS14000000")
    assert "startyear=2024" in url and "endyear=2026" in url


# ==========================================================================
# ECB
# ==========================================================================


@pytest.fixture(scope="module")
def ecb_result():
    return EcbSdmxAdapter().parse(
        load("ecb_usd_eur.csv"),
        retrieved_at=NOW,
        raw_checksum=SHA,
        provenance_url="https://data-api.ecb.europa.eu/",
        entity="United States",
        series_id="econ.united-states.currency",
        indicator="Currency index",
        unit="USD per EUR",
    )


def test_ecb_parses_real_rows(ecb_result) -> None:
    assert len(ecb_result.observations) == 10


def test_ecb_latest_value_matches_fixture(ecb_result) -> None:
    latest = [o for o in ecb_result.observations if o.period_end == date(2026, 10, 28)]
    assert len(latest) == 1
    assert latest[0].value == pytest.approx(1.1133)


def test_ecb_daily_frequency(ecb_result) -> None:
    assert all(o.frequency is Frequency.DAILY for o in ecb_result.observations)
    assert all(o.period_start == o.period_end for o in ecb_result.observations)


def test_ecb_key_read_from_payload(ecb_result) -> None:
    assert {o.source_series_id for o in ecb_result.observations} == {
        "EXR.D.USD.EUR.SP00.A"
    }


def test_ecb_dates_sorted_ascending(ecb_result) -> None:
    ends = [o.period_end for o in ecb_result.observations]
    assert ends == sorted(ends)


def test_ecb_empty_value_is_none() -> None:
    payload = (
        "KEY,FREQ,TIME_PERIOD,OBS_VALUE\n"
        "EXR.D.USD.EUR.SP00.A,D,2026-10-28,1.1133\n"
        "EXR.D.USD.EUR.SP00.A,D,2026-10-27,\n"
    ).encode("utf-8")
    result = EcbSdmxAdapter().parse(
        payload,
        retrieved_at=NOW,
        raw_checksum=SHA,
        provenance_url="u",
        entity="e",
        series_id="s",
        indicator="n",
        unit="u",
    )
    values = {o.period_end: o.value for o in result.observations}
    assert values[date(2026, 10, 28)] == pytest.approx(1.1133)
    assert values[date(2026, 10, 27)] is None


def test_ecb_rejects_missing_required_columns() -> None:
    payload = b"KEY,FREQ,TIME_PERIOD\nX,D,2026-10-28\n"
    with pytest.raises(AdapterError, match="missing required columns"):
        EcbSdmxAdapter().parse(
            payload,
            retrieved_at=NOW,
            raw_checksum=SHA,
            provenance_url="u",
            entity="e",
            series_id="s",
            indicator="n",
            unit="u",
        )


def test_ecb_rejects_unsupported_freq() -> None:
    payload = b"KEY,FREQ,TIME_PERIOD,OBS_VALUE\nX,W,2026-W43,1.0\n"
    with pytest.raises(AdapterError, match="unsupported FREQ"):
        EcbSdmxAdapter().parse(
            payload,
            retrieved_at=NOW,
            raw_checksum=SHA,
            provenance_url="u",
            entity="e",
            series_id="s",
            indicator="n",
            unit="u",
        )


def test_ecb_monthly_freq_produces_month_period() -> None:
    payload = b"KEY,FREQ,TIME_PERIOD,OBS_VALUE\nX,M,2026-09,1.5\n"
    result = EcbSdmxAdapter().parse(
        payload,
        retrieved_at=NOW,
        raw_checksum=SHA,
        provenance_url="u",
        entity="e",
        series_id="s",
        indicator="n",
        unit="u",
    )
    (obs,) = result.observations
    assert obs.frequency is Frequency.MONTHLY
    assert obs.period_start == date(2026, 9, 1)
    assert obs.period_end == date(2026, 9, 30)


def test_ecb_request_url_shape() -> None:
    url = build_reference_rate_url("USD", last_n_obs=250)
    assert "EXR/D.USD.EUR.SP00.A" in url
    assert "format=csvdata" in url
    assert "lastNObs=250" in url


# ==========================================================================
# CoinGecko
# ==========================================================================


@pytest.fixture(scope="module")
def cg_result():
    return CoinGeckoMarketChartAdapter().parse(
        load("coingecko_bitcoin.json"),
        retrieved_at=NOW,
        raw_checksum=SHA,
        provenance_url="https://api.coingecko.com/",
        coin_id="bitcoin",
        series_id="mkt.bitcoin",
    )


def test_coingecko_parses_prices(cg_result) -> None:
    assert len(cg_result.observations) > 0
    assert all(o.series_id == "mkt.bitcoin" for o in cg_result.observations)


def test_coingecko_first_value_matches_fixture(cg_result) -> None:
    first = cg_result.observations[0]
    assert first.value == pytest.approx(83640.10160067653)


def test_coingecko_timestamps_become_utc_dates(cg_result) -> None:
    # 1790726400000 ms == 2026-09-30T00:00:00Z (verified, not assumed).
    assert cg_result.observations[0].period_start == date(2026, 9, 30)


def test_coingecko_periods_are_unique_and_sorted(cg_result) -> None:
    ends = [o.period_end for o in cg_result.observations]
    assert ends == sorted(ends)
    assert len(set(ends)) == len(ends)


def test_coingecko_daily_frequency(cg_result) -> None:
    assert all(o.frequency is Frequency.DAILY for o in cg_result.observations)


def test_coingecko_unit_is_currency(cg_result) -> None:
    assert {o.unit for o in cg_result.observations} == {"USD"}


def test_coingecko_rejects_seconds_instead_of_millis() -> None:
    payload = json.dumps({"prices": [[1790726400, 100.0]]}).encode("utf-8")
    with pytest.raises(AdapterError, match="seconds"):
        CoinGeckoMarketChartAdapter().parse(
            payload,
            retrieved_at=NOW,
            raw_checksum=SHA,
            provenance_url="u",
            coin_id="bitcoin",
            series_id="s",
        )


def test_coingecko_rejects_negative_price() -> None:
    payload = json.dumps({"prices": [[1790726400000, -1.0]]}).encode("utf-8")
    with pytest.raises(AdapterError, match="negative"):
        CoinGeckoMarketChartAdapter().parse(
            payload,
            retrieved_at=NOW,
            raw_checksum=SHA,
            provenance_url="u",
            coin_id="bitcoin",
            series_id="s",
        )


def test_coingecko_rejects_wrong_arity() -> None:
    payload = json.dumps({"prices": [[1790726400000]]}).encode("utf-8")
    with pytest.raises(AdapterError, match="timestamp, price"):
        CoinGeckoMarketChartAdapter().parse(
            payload,
            retrieved_at=NOW,
            raw_checksum=SHA,
            provenance_url="u",
            coin_id="bitcoin",
            series_id="s",
        )


def test_coingecko_rejects_missing_prices() -> None:
    with pytest.raises(AdapterError, match="missing 'prices'"):
        CoinGeckoMarketChartAdapter().parse(
            b"{}",
            retrieved_at=NOW,
            raw_checksum=SHA,
            provenance_url="u",
            coin_id="bitcoin",
            series_id="s",
        )


def test_coingecko_rejects_empty_prices() -> None:
    with pytest.raises(AdapterError, match="empty"):
        CoinGeckoMarketChartAdapter().parse(
            b'{"prices": []}',
            retrieved_at=NOW,
            raw_checksum=SHA,
            provenance_url="u",
            coin_id="bitcoin",
            series_id="s",
        )


def test_coingecko_same_day_entries_keep_last() -> None:
    payload = json.dumps(
        {"prices": [[1790726400000, 100.0], [1790726400000, 200.0]]}
    ).encode("utf-8")
    result = CoinGeckoMarketChartAdapter().parse(
        payload,
        retrieved_at=NOW,
        raw_checksum=SHA,
        provenance_url="u",
        coin_id="bitcoin",
        series_id="s",
    )
    assert len(result.observations) == 1
    assert result.observations[0].value == pytest.approx(200.0)


def test_coingecko_url_shape() -> None:
    url = build_market_chart_url("bitcoin", days=30)
    assert "/coins/bitcoin/market_chart" in url
    assert "vs_currency=usd" in url
    assert "interval=daily" in url


# ==========================================================================
# Eurostat (JSON-stat 2.0)
# ==========================================================================


def make_eurostat(values: dict, time_codes: list[str]) -> bytes:
    """Minimal JSON-stat 2.0 doc with one value per time code."""
    size = len(time_codes)
    return json.dumps(
        {
            "version": "2.0",
            "class": "dataset",
            "label": "test",
            "value": values,
            "id": ["freq", "unit", "coicop", "geo", "time"],
            "size": [1, 1, 1, 1, size],
            "dimension": {
                "freq": {"category": {"index": {"M": 0}}},
                "unit": {"category": {"index": {"RCH_A": 0}}},
                "coicop": {"category": {"index": {"CP00": 0}}},
                "geo": {"category": {"index": {"EA20": 0}}},
                "time": {
                    "category": {
                        "index": {code: i for i, code in enumerate(time_codes)}
                    }
                },
            },
            "extension": {"id": "PRC_HICP_MANR"},
        }
    ).encode("utf-8")


@pytest.fixture(scope="module")
def eurostat_result():
    return EurostatJsonStatAdapter().parse(
        load("eurostat_hicp_ea20.json"),
        retrieved_at=NOW,
        raw_checksum=SHA,
        provenance_url="https://ec.europa.eu/eurostat/",
        entity="Eurozone",
        series_id="econ.eurozone.inflation",
        indicator="Consumer inflation",
        unit="% YoY",
        expected_geo="EA20",
        expected_coicop="CP00",
        expected_unit="RCH_A",
    )


def test_eurostat_parses_real_fixture(eurostat_result) -> None:
    assert len(eurostat_result.observations) == 4


def test_eurostat_values_match_fixture(eurostat_result) -> None:
    by_period = {o.period_end: o.value for o in eurostat_result.observations}
    assert by_period[date(2025, 9, 30)] == pytest.approx(2.2)
    assert by_period[date(2025, 12, 31)] == pytest.approx(2.0)


def test_eurostat_monthly_periods(eurostat_result) -> None:
    assert all(o.frequency is Frequency.MONTHLY for o in eurostat_result.observations)
    sep = [o for o in eurostat_result.observations if o.period_end == date(2025, 9, 30)]
    assert sep[0].period_start == date(2025, 9, 1)


def test_eurostat_series_id_from_extension(eurostat_result) -> None:
    assert {o.source_series_id for o in eurostat_result.observations} == {
        "PRC_HICP_MANR"
    }


def test_eurostat_gap_is_none_not_zero() -> None:
    """A flat index absent from 'value' is a real gap."""
    payload = make_eurostat({"0": 2.2, "2": 2.0}, ["2025-09", "2025-10", "2025-11"])
    result = EurostatJsonStatAdapter().parse(
        payload,
        retrieved_at=NOW,
        raw_checksum=SHA,
        provenance_url="u",
        entity="e",
        series_id="s",
        indicator="n",
        unit="u",
        expected_geo="EA20",
        expected_coicop="CP00",
    )
    by_period = {o.period_end: o.value for o in result.observations}
    assert by_period[date(2025, 9, 30)] == pytest.approx(2.2)
    assert by_period[date(2025, 10, 31)] is None  # the gap
    assert by_period[date(2025, 11, 30)] == pytest.approx(2.0)
    assert result.gaps == 1


def test_eurostat_rejects_wrong_geo() -> None:
    payload = make_eurostat({"0": 2.2}, ["2025-09"])
    with pytest.raises(AdapterError, match="geo"):
        EurostatJsonStatAdapter().parse(
            payload,
            retrieved_at=NOW,
            raw_checksum=SHA,
            provenance_url="u",
            entity="e",
            series_id="s",
            indicator="n",
            unit="u",
            expected_geo="DE",
            expected_coicop="CP00",
        )


def test_eurostat_rejects_wrong_coicop() -> None:
    payload = make_eurostat({"0": 2.2}, ["2025-09"])
    with pytest.raises(AdapterError, match="coicop"):
        EurostatJsonStatAdapter().parse(
            payload,
            retrieved_at=NOW,
            raw_checksum=SHA,
            provenance_url="u",
            entity="e",
            series_id="s",
            indicator="n",
            unit="u",
            expected_geo="EA20",
            expected_coicop="CP01",
        )


def test_eurostat_size_id_mismatch_rejected() -> None:
    payload = json.dumps(
        {
            "value": {"0": 1.0},
            "id": ["freq", "time"],
            "size": [1, 1, 1],
            "dimension": {},
        }
    ).encode("utf-8")
    with pytest.raises(AdapterError, match="matching 'id'"):
        EurostatJsonStatAdapter().parse(
            payload,
            retrieved_at=NOW,
            raw_checksum=SHA,
            provenance_url="u",
            entity="e",
            series_id="s",
            indicator="n",
            unit="u",
            expected_geo="EA20",
            expected_coicop="CP00",
        )


def test_eurostat_missing_time_dimension_rejected() -> None:
    payload = json.dumps(
        {
            "value": {"0": 1.0},
            "id": ["freq"],
            "size": [1],
            "dimension": {"freq": {"category": {"index": {"M": 0}}}},
        }
    ).encode("utf-8")
    with pytest.raises(AdapterError, match="time"):
        EurostatJsonStatAdapter().parse(
            payload,
            retrieved_at=NOW,
            raw_checksum=SHA,
            provenance_url="u",
            entity="e",
            series_id="s",
            indicator="n",
            unit="u",
            expected_geo="EA20",
            expected_coicop="CP00",
        )


def test_eurostat_time_code_parsing() -> None:
    assert _parse_time_code("2025") == (
        date(2025, 1, 1),
        date(2025, 12, 31),
        Frequency.ANNUAL,
    )
    assert _parse_time_code("2025-Q3") == (
        date(2025, 7, 1),
        date(2025, 9, 30),
        Frequency.QUARTERLY,
    )
    assert _parse_time_code("2025-09") == (
        date(2025, 9, 1),
        date(2025, 9, 30),
        Frequency.MONTHLY,
    )


def test_eurostat_unsupported_time_code_rejected() -> None:
    with pytest.raises(AdapterError, match="unsupported time code"):
        _parse_time_code("2025-M09")


def test_eurostat_url_shape() -> None:
    url = build_hicp_url("EA20")
    assert "prc_hicp_manr" in url
    assert "geo=EA20" in url
    assert "format=JSON" in url
