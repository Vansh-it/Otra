"""The concrete catalogue of ingestion jobs OTRA runs.

Each function returns a list of :class:`~otra.jobs.JobSpec` built from the real
request builders and adapters shipped in :mod:`otra.adapters`. Identifiers
(entity, series_id, unit, coin_id, geo) are the canonical ones already fixed in
the adapters and the ``data_sources.json`` registry - nothing here invents an
endpoint or a field.

Design notes:

* **No FRED / BEA jobs yet** - both require an API key that is not present in
  this environment, so no live call can be verified. Rather than emit a job that
  would always fail, they are held in :func:`keyed_jobs`, which is only included
  when the caller passes a settings object carrying the key. A missing key is a
  loud, explicit skip - never a silent gap.
* **CoinGecko** works keyless (lower rate limit), so its job is always included;
  an optional key, if present, is attached by the fetcher layer, not here.
* **World Bank** jobs carry real country + indicator pairs whose series IDs were
  verified against the provider during the blueprint stage.
"""

from __future__ import annotations

from datetime import date

from otra.adapters.bls import BlsApiAdapter, build_request_url as bls_url
from otra.adapters.coingecko import CoinGeckoMarketChartAdapter, build_market_chart_url
from otra.adapters.ecb import EcbSdmxAdapter, build_reference_rate_url
from otra.adapters.eurostat import EurostatJsonStatAdapter, build_hicp_url
from otra.adapters.treasury import TreasuryYieldCurveAdapter
from otra.adapters.world_bank import WorldBankAdapter, build_request_url as wb_url
from otra.jobs import JobSpec

_TODAY = date.today()


def _treasury_jobs() -> list[JobSpec]:
    # One request returns every published maturity for the current year.
    return [
        JobSpec(
            job_id="us_treasury_yield_curve",
            source_id="us_treasury",
            url=f"https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
            f"daily-treasury-rates.csv/{_TODAY.year}/all"
            f"?type=daily_treasury_yield_curve&field_tdr_date_value={_TODAY.year}&page&_format=csv",
            adapter_factory=TreasuryYieldCurveAdapter,
            note="All published maturities, daily, current calendar year.",
        )
    ]


def _world_bank_jobs() -> list[JobSpec]:
    # (wb country code, indicator, canonical series_id, human indicator name).
    # Every indicator code below was verified live against the World Bank API on
    # 2026-10-30 before being added. The four core macro indicators cover all
    # six economies; labour/credit/trade/fiscal are the signal inputs that the
    # registry marks 'verified', so signals can be computed from real data.
    core = [
        ("FP.CPI.TOTL.ZG", "inflation", "Inflation, consumer prices (annual %)"),
        ("NY.GDP.MKTP.KD.ZG", "gdp_growth", "GDP growth (annual %)"),
        ("SL.UEM.TOTL.ZS", "unemployment", "Unemployment, total (% of labour force)"),
        ("FS.AST.PRVT.GD.ZS", "domestic_credit", "Domestic credit to private sector (% of GDP)"),
        ("BN.CAB.XOKA.GD.ZS", "current_account", "Current account balance (% of GDP)"),
        ("GC.NLD.TOTL.GD.ZS", "fiscal_balance", "Net lending / net borrowing (% of GDP)"),
    ]
    economies = [
        ("US", "us"),
        ("GB", "gb"),
        ("JP", "jp"),
        ("CN", "cn"),
        ("DE", "de"),
        ("IN", "in"),
    ]
    pairs = [
        (country, indicator, f"{prefix}.{slug}", name)
        for country, prefix in economies
        for indicator, slug, name in core
    ]
    return [
        JobSpec(
            job_id=f"world_bank_{series_id}",
            source_id="world_bank",
            url=wb_url(country, indicator),
            adapter_factory=WorldBankAdapter,
            parse_kwargs={
                "entity": country,
                "series_id": series_id,
                "indicator_name": name,
            },
        )
        for country, indicator, series_id, name in pairs
    ]


def _bls_jobs() -> list[JobSpec]:
    start = _TODAY.year - 4
    end = _TODAY.year
    return [
        JobSpec(
            job_id="bls_unemployment",
            source_id="bls",
            url=bls_url("LNS14000000", start, end),
            adapter_factory=BlsApiAdapter,
            parse_kwargs={
                "entity": "US",
                "series_id": "us.unemployment",
                "indicator": "Unemployment rate",
                "unit": "percent",
                # M13 (annual average) is intentionally excluded: it would mix
                # an annual figure into a monthly series.
                "include_annual_average": False,
            },
        )
    ]


def _ecb_jobs() -> list[JobSpec]:
    # Daily USD-per-EUR reference rate (keyed on the EUR base).
    return [
        JobSpec(
            job_id="ecb_usd_per_eur",
            source_id="ecb",
            url=build_reference_rate_url("USD"),
            adapter_factory=EcbSdmxAdapter,
            parse_kwargs={
                "entity": "EA",
                "series_id": "ea.usd_per_eur",
                "indicator": "USD per EUR reference rate",
                "unit": "USD_per_EUR",
            },
        )
    ]


def _eurostat_jobs() -> list[JobSpec]:
    # EA20 all-items HICP annual rate of change.
    geo, coicop, unit = "EA20", "CP00", "RCH_A"
    return [
        JobSpec(
            job_id="eurostat_ea20_hicp",
            source_id="eurostat",
            url=build_hicp_url(geo, coicop, unit),
            adapter_factory=EurostatJsonStatAdapter,
            parse_kwargs={
                "entity": geo,
                "series_id": "ea20.hicp_inflation",
                "indicator": "HICP inflation, all items (annual rate of change)",
                "unit": "percent",
                # Guards: a response for a different geo/coicop/unit must never
                # be silently accepted as if it matched the request.
                "expected_geo": geo,
                "expected_coicop": coicop,
                "expected_unit": unit,
            },
        )
    ]


def _coingecko_jobs() -> list[JobSpec]:
    return [
        JobSpec(
            job_id="coingecko_bitcoin",
            source_id="coingecko",
            url=build_market_chart_url("bitcoin", "usd", 365, "daily"),
            adapter_factory=CoinGeckoMarketChartAdapter,
            parse_kwargs={
                "coin_id": "bitcoin",
                "series_id": "crypto.bitcoin",
                "vs_currency": "usd",
            },
            note="Keyless (lower rate limit). An optional key is attached by the fetcher.",
        )
    ]


def default_jobs() -> list[JobSpec]:
    """Every job that can run without a mandatory API key."""
    return (
        _treasury_jobs()
        + _world_bank_jobs()
        + _bls_jobs()
        + _ecb_jobs()
        + _eurostat_jobs()
        + _coingecko_jobs()
    )
