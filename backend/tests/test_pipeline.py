"""Pipeline tests: fetch -> raw capture -> parse -> store, end to end.

No network access. Every job is served its **real recorded provider payload**
(the same fixtures the adapter tests use) through ``httpx.MockTransport``, so
these tests prove the wiring - fetcher, raw capture, adapter kwargs, idempotent
store - against genuine bytes, without fabricating a single value.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import httpx
import pytest

from otra.catalog import default_jobs
from otra.config import Settings
from otra.http import Fetcher
from otra.jobs import JobSpec
from otra.pipeline import Pipeline
from otra.raw import RawStore
from otra.store import ObservationStore

FIXTURES = Path(__file__).parent / "fixtures"


def make_settings(**overrides: object) -> Settings:
    base: dict[str, object] = {
        "otra_env": "test",
        "http_timeout_seconds": 5.0,
        "http_retries": 0,
        "http_backoff_seconds": 0.0,
        "http_max_bytes": 1_000_000,
        "allow_insecure_urls": True,
    }
    base.update(overrides)
    return Settings(**base)  # type: ignore[arg-type]


def make_fetcher(handler, settings: Settings | None = None) -> Fetcher:
    return Fetcher(
        settings or make_settings(),
        transport=httpx.MockTransport(handler),
        sleep=lambda _s: None,
        rng=lambda: 0.5,
    )


def make_pipeline(handler, tmp_path: Path, settings: Settings | None = None) -> Pipeline:
    store = ObservationStore(tmp_path / "otra.duckdb")
    store.__enter__()  # open the connection for the test's lifetime
    return Pipeline(
        fetcher=make_fetcher(handler, settings),
        raw_store=RawStore(tmp_path / "raw"),
        store=store,
        settings={},
    )


def serve_fixture(name: str):
    body = (FIXTURES / name).read_bytes()
    content_type = "application/json" if name.endswith(".json") else "text/csv"

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=body, headers={"content-type": content_type})

    return handler


# --------------------------------------------------------------------------
# Job catalogue sanity
# --------------------------------------------------------------------------


def test_default_jobs_all_use_https() -> None:
    for job in default_jobs():
        assert job.url.startswith("https://"), job.job_id


def test_default_jobs_reference_known_source_ids() -> None:
    known = {
        "us_treasury",
        "world_bank",
        "bls",
        "ecb",
        "eurostat",
        "coingecko",
    }
    for job in default_jobs():
        assert job.source_id in known, job.job_id


def test_default_jobs_have_unique_ids() -> None:
    ids = [job.job_id for job in default_jobs()]
    assert len(ids) == len(set(ids))


# --------------------------------------------------------------------------
# End-to-end runs against real fixtures
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("job_id", "fixture", "expected_series", "min_obs"),
    [
        (
            f"us_treasury_yield_curve_{date.today().year}",
            "treasury_yield_curve_2026.csv",
            "mkt.us10y",
            1,
        ),
        ("world_bank_us.inflation", "worldbank_us_inflation.json", "us.inflation", 1),
        ("bls_unemployment", "bls_unemployment.json", "us.unemployment", 1),
        ("ecb_usd_per_eur", "ecb_usd_eur.csv", "ea.usd_per_eur", 1),
        ("eurostat_ea20_hicp", "eurostat_hicp_ea20.json", "ea20.hicp_inflation", 1),
        ("coingecko_bitcoin", "coingecko_bitcoin.json", "crypto.bitcoin", 1),
    ],
)
def test_single_job_end_to_end(
    tmp_path: Path, job_id: str, fixture: str, expected_series: str, min_obs: int
) -> None:
    job = next(j for j in default_jobs() if j.job_id == job_id)
    pipeline = make_pipeline(serve_fixture(fixture), tmp_path)

    report = pipeline.run([job])

    assert report.ok, report.as_dict()
    outcome = report.outcomes[0]
    assert outcome.observations >= min_obs
    # The canonical series we expect must be queryable from the store.
    stored = pipeline._store.read_series(expected_series)
    assert len(stored) >= min_obs
    # Every stored observation carries provenance back to the raw payload.
    for obs in stored:
        assert obs.raw_checksum == outcome.raw_sha256
        assert obs.provenance_url == job.url


def test_raw_capture_is_written_for_each_job(tmp_path: Path) -> None:
    job = next(j for j in default_jobs() if j.job_id == "world_bank_us.inflation")
    pipeline = make_pipeline(serve_fixture("worldbank_us_inflation.json"), tmp_path)

    pipeline.run([job])

    captures = list((tmp_path / "raw").rglob("*.json"))
    assert len(captures) == 1
    assert captures[0].stat().st_size > 0


def test_rerun_is_idempotent(tmp_path: Path) -> None:
    job = next(j for j in default_jobs() if j.job_id == "bls_unemployment")
    pipeline = make_pipeline(serve_fixture("bls_unemployment.json"), tmp_path)

    first = pipeline.run([job])
    count_after_first = pipeline._store.count()
    second = pipeline.run([job])
    count_after_second = pipeline._store.count()

    assert first.ok and second.ok
    assert count_after_second == count_after_first


# --------------------------------------------------------------------------
# History windows: depth is a documented choice, not an accident of defaults
# --------------------------------------------------------------------------


def test_history_windows_match_the_documented_limits() -> None:
    year = date.today().year
    jobs = {j.job_id: j for j in default_jobs()}

    # World Bank: the full 1960-present history in one page. `mrnev` would
    # collapse a 66-year indicator series to a single published point.
    world_bank = jobs["world_bank_us.gdp_growth"].url
    assert "mrnev" not in world_bank
    assert f"date=1960%3A{year}" in world_bank

    # BLS public (keyless) access returns at most 10 years per request; the
    # window is the widest range no credential can unlock.
    bls = jobs["bls_unemployment"].url
    assert f"startyear={year - 9}" in bls
    assert f"endyear={year}" in bls

    # Treasury publishes one CSV per calendar year, so depth is one job per
    # year for ten years - all writing the same canonical series ids.
    treasury_ids = sorted(j for j in jobs if j.startswith("us_treasury_yield_curve_"))
    assert treasury_ids == [f"us_treasury_yield_curve_{y}" for y in range(year - 9, year + 1)]

    # Eurostat: thirty years of monthly HICP, not two.
    assert "lastTimePeriod=360" in jobs["eurostat_ea20_hicp"].url


# --------------------------------------------------------------------------
# Failure isolation
# --------------------------------------------------------------------------


def test_one_failing_job_does_not_abort_the_rest(tmp_path: Path) -> None:
    treasury = next(
        j for j in default_jobs() if j.job_id == f"us_treasury_yield_curve_{date.today().year}"
    )
    wb = next(j for j in default_jobs() if j.job_id == "world_bank_us.inflation")
    # The treasury job is served a 500; the World Bank job still succeeds.
    wb_body = (FIXTURES / "worldbank_us_inflation.json").read_bytes()

    def handler(request: httpx.Request) -> httpx.Response:
        if "treasury" in str(request.url):
            return httpx.Response(500, content=b"boom")
        return httpx.Response(200, content=wb_body, headers={"content-type": "application/json"})

    pipeline = make_pipeline(handler, tmp_path)
    report = pipeline.run([treasury, wb])

    assert not report.ok  # one job failed
    assert len(report.failures) == 1
    assert report.failures[0].job_id == f"us_treasury_yield_curve_{date.today().year}"
    # The healthy job still landed its observations.
    assert pipeline._store.read_series("us.inflation")


def test_missing_api_key_fails_loudly(tmp_path: Path) -> None:
    job = JobSpec(
        job_id="fred_cpi",
        source_id="fred",
        url="https://api.stlouisfed.org/fred/series/observations?series_id=CPIAUCSL",
        adapter_factory=lambda: None,  # never reached; auth fails first
        auth_env_var="FRED_API_KEY",
    )
    # settings={} means no key present -> PermissionError, never a silent skip.
    pipeline = make_pipeline(lambda r: httpx.Response(200, content=b"{}"), tmp_path, make_settings())
    with pytest.raises(PermissionError, match="FRED_API_KEY"):
        pipeline.run_job(job)


def test_lowercase_settings_key_satisfies_uppercase_auth_var(tmp_path: Path) -> None:
    """The CLI injects ``Settings.model_dump()``, whose keys are lower-case.

    A configured ``fred_api_key`` must satisfy ``auth_env_var="FRED_API_KEY"``;
    otherwise a valid key is reported as missing and the FRED jobs fail.
    """
    store = ObservationStore(tmp_path / "otra.duckdb")
    store.__enter__()
    pipeline = Pipeline(
        fetcher=make_fetcher(serve_fixture("treasury_yield_curve_2026.csv")),
        raw_store=RawStore(tmp_path / "raw"),
        store=store,
        settings={"fred_api_key": "unit-test-key"},
    )
    assert pipeline._lookup_env("FRED_API_KEY") == "unit-test-key"
    assert pipeline._lookup_env("UNSET_VAR") is None


def test_non_https_job_is_refused(tmp_path: Path) -> None:
    job = JobSpec(
        job_id="insecure",
        source_id="ecb",
        url="http://data.ecb.europa.eu/service/data",
        adapter_factory=lambda: None,
    )
    pipeline = make_pipeline(lambda r: httpx.Response(200, content=b""), tmp_path)
    with pytest.raises(ValueError, match="HTTPS"):
        pipeline.run_job(job)
