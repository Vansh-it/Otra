"""The concrete catalogue of ingestion jobs OTRA runs.

Each function returns a list of :class:`~otra.jobs.JobSpec` built from the real
request builders and adapters shipped in :mod:`otra.adapters`. Identifiers
(entity, series_id, unit, coin_id, geo) are the canonical ones already fixed in
the adapters and the ``data_sources.json`` registry - nothing here invents an
endpoint or a field.

Design notes
------------
* **Units are declared per job, not per adapter.** ``FS.AST.PRVT.GD.ZS`` is a
  *level* (% of GDP), so it is stored as ``<prefix>.credit_to_gdp`` with unit
  "% of GDP" - it is deliberately **not** mapped onto the frontend's
  "Private credit growth (% YoY)" dimension, because that would mislabel a
  level as a growth rate. The credit dimension therefore stays illustrative
  until a genuine credit-growth series is sourced.
* **Keyed sources are opt-in.** FRED jobs are only emitted when the caller
  passes settings containing ``FRED_API_KEY``. A missing key produces no job -
  never a job that silently skips and looks successful. BEA and GDELT have
  registry entries but no ingestion job yet (documented gaps, see
  ``BACKEND_01``): BEA needs a UserID and no frontend surface consumes it, and
  GDELT is news, which the numeric observation schema does not model.
* **CoinGecko** works keyless (lower rate limit), so its job is always included.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Mapping

from otra.adapters.bls import BlsApiAdapter, build_request_url as bls_url
from otra.adapters.coingecko import CoinGeckoMarketChartAdapter, build_market_chart_url
from otra.adapters.ecb import EcbSdmxAdapter, build_reference_rate_url
from otra.adapters.eurostat import EurostatJsonStatAdapter, build_hicp_url
from otra.adapters.fred import FredObservationsAdapter, build_observations_url as fred_url
from otra.adapters.treasury import TreasuryYieldCurveAdapter
from otra.adapters.world_bank import WorldBankAdapter, build_request_url as wb_url
from otra.jobs import JobSpec

_TODAY = date.today()


def _treasury_jobs() -> list[JobSpec]:
    # One request returns every published maturity for one calendar year.
    # The provider's CSV is per-year, so history comes from one job per year:
    # ten years of daily curve data, all from the official Treasury endpoint.
    # Every job writes the same canonical series ids (``yc.us.<tenor>`` and
    # ``mkt.us10y``); the store upserts by period, so the years simply stack.
    years = range(_TODAY.year - 9, _TODAY.year + 1)
    return [
        JobSpec(
            job_id=f"us_treasury_yield_curve_{year}",
            source_id="us_treasury",
            url=f"https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
            f"daily-treasury-rates.csv/{year}/all"
            f"?type=daily_treasury_yield_curve&field_tdr_date_value={year}&page&_format=csv",
            adapter_factory=TreasuryYieldCurveAdapter,
            content_types=("text/csv", "application/csv", "text/plain"),
            note=f"All published maturities, daily, calendar year {year}.",
        )
        for year in years
    ]


def _world_bank_jobs() -> list[JobSpec]:
    # (indicator code, series slug, human name, unit).
    # Every indicator code below was verified live against the World Bank API
    # (2026-10-30) before being added. Units match the provider's own metadata.
    core: list[tuple[str, str, str, str]] = [
        ("FP.CPI.TOTL.ZG", "inflation", "Inflation, consumer prices (annual %)", "%"),
        ("NY.GDP.MKTP.KD.ZG", "gdp_growth", "GDP growth (annual %)", "% YoY"),
        ("SL.UEM.TOTL.ZS", "unemployment", "Unemployment, total (% of labour force)", "%"),
        (
            "FS.AST.PRVT.GD.ZS",
            "credit_to_gdp",
            "Domestic credit to private sector (% of GDP)",
            "% of GDP",
        ),
        (
            "BN.CAB.XOKA.GD.ZS",
            "current_account",
            "Current account balance (% of GDP)",
            "% of GDP",
        ),
        (
            "GC.NLD.TOTL.GD.ZS",
            "fiscal_balance",
            "Net lending / net borrowing (% of GDP)",
            "% of GDP",
        ),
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
        (country, indicator, f"{prefix}.{slug}", name, unit)
        for country, prefix in economies
        for indicator, slug, name, unit in core
    ]
    return [
        JobSpec(
            job_id=f"world_bank_{series_id}",
            source_id="world_bank",
            url=wb_url(country, indicator),
            adapter_factory=WorldBankAdapter,
            content_types=("application/json", "text/json"),
            parse_kwargs={
                "entity": country,
                "series_id": series_id,
                "indicator_name": name,
                "unit": unit,
            },
        )
        for country, indicator, series_id, name, unit in pairs
    ]


def _bls_jobs() -> list[JobSpec]:
    # The keyless public BLS API returns at most **10 years** per series per
    # request, so the window is the widest range public access allows without
    # a registration key: the current calendar year plus the nine before it.
    # (A key would allow 20 years, but no credential is required for this job
    # and adding one is an owner decision - see OWNER_ACTION_CHECKLIST.)
    start = _TODAY.year - 9
    end = _TODAY.year
    return [
        JobSpec(
            job_id="bls_unemployment",
            source_id="bls",
            url=bls_url("LNS14000000", start, end),
            adapter_factory=BlsApiAdapter,
            content_types=("application/json",),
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
            content_types=("text/csv", "application/csv", "text/plain", "application/vnd.sdmx.data+csv"),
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
            content_types=("application/json",),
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
            content_types=("application/json",),
            parse_kwargs={
                "coin_id": "bitcoin",
                "series_id": "crypto.bitcoin",
                "vs_currency": "usd",
            },
            note="Keyless (lower rate limit). An optional key is attached by the fetcher.",
        )
    ]


#: FRED series the frontend can consume, with the contract each one satisfies.
#: ``series_id`` is OTRA's canonical id, ``code`` the provider's.
#: ``units`` is a documented FRED transformation (``pc1`` = percent change from
#: a year ago) applied by the provider, never by OTRA.
_FRED_SERIES: list[dict[str, str | None]] = [
    {
        "code": "DFF",
        "series_id": "us.policy_rate",
        "name": "Effective federal funds rate",
        "unit": "%",
        "frequency": "daily",
    },
    {
        "code": "DCOILWTICO",
        "series_id": "mkt.wti",
        "name": "Crude Oil Prices: West Texas Intermediate (WTI)",
        "unit": "USD/bbl",
        "frequency": "daily",
    },
    # NOTE: gold is intentionally absent. FRED discontinued the LBMA fixing
    # series (GOLDAMGBD228NLBM returns 400 "The series does not exist" as of
    # 2026-10-31) and LBMA's own JSON endpoint rejects programmatic clients
    # (403), so no permitted source is wired up. mkt.gold stays unavailable
    # and the frontend keeps its illustrative label - see data_sources.json.
    {
        "code": "DTWEXBGS",
        "series_id": "mkt.dxy",
        "name": "Nominal Broad U.S. Dollar Index",
        "unit": "index",
        "frequency": "daily",
    },
    {
        "code": "M2SL",
        "series_id": "us.m2_level",
        "name": "M2 money stock (seasonally adjusted)",
        "unit": "USD billions",
        "frequency": "monthly",
    },
    # Monthly fed funds average. The daily DFF series is the right input for a
    # policy-rate chart, but a daily leg can never align with a monthly price
    # index, so the real-rate signal uses this monthly average instead of
    # matching a single day by coincidence.
    {
        "code": "FEDFUNDS",
        "series_id": "us.policy_rate_monthly",
        "name": "Effective federal funds rate (monthly average)",
        "unit": "%",
        "frequency": "monthly",
    },
    # CPI-U, all items, seasonally adjusted, percent change from a year ago.
    # `units=pc1` is FRED's own documented transformation, so the published
    # figure keeps FRED's provenance rather than being recomputed locally from
    # an index and presented as an observation.
    {
        "code": "CPIAUCSL",
        "series_id": "us.cpi_yoy",
        "name": "CPI-U all items, % change from a year ago",
        "unit": "% YoY",
        "frequency": "monthly",
        "units": "pc1",
        "series_name": "CPI-U all items, percent change from a year ago (FRED pc1)",
    },
]


def keyed_jobs(settings: Mapping[str, Any] | None = None) -> list[JobSpec]:
    """Jobs that require a provider key, included only when the key is present."""
    env = dict(settings or {})
    key = str(env.get("fred_api_key") or "")
    if not key:
        return []
    jobs: list[JobSpec] = []
    for spec in _FRED_SERIES:
        code = str(spec["code"])
        parse_kwargs = {
            "entity": "US",
            "series_id": spec["series_id"],
            "indicator": code,
            "unit": spec["unit"],
            "frequency": spec["frequency"],
        }
        if spec.get("series_name"):
            parse_kwargs["series_name"] = spec["series_name"]
        jobs.append(
            JobSpec(
                job_id=f"fred_{code.lower()}",
                source_id="fred",
                url=fred_url(code, api_key=key, units=spec.get("units")),
                adapter_factory=FredObservationsAdapter,
                auth_env_var="FRED_API_KEY",
                content_types=("application/json",),
                parse_kwargs=parse_kwargs,
                note=f"{spec['name']} ({spec['unit']}, {spec['frequency']})",
            )
        )
    return jobs


def default_jobs(settings: Mapping[str, Any] | None = None) -> list[JobSpec]:
    """Every job that can run in this environment.

    Keyless jobs always run. Keyed jobs are appended when their credential is
    configured; an absent key omits the job entirely rather than queueing a
    failure, and the registry records the affected metrics as key-gated.
    """
    return (
        _treasury_jobs()
        + _world_bank_jobs()
        + _bls_jobs()
        + _ecb_jobs()
        + _eurostat_jobs()
        + _coingecko_jobs()
        + keyed_jobs(settings)
    )
