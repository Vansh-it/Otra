"""External research layer tests.

Providers are exercised through a stub transport, so no test needs a network.
The live behaviour of each endpoint was verified separately; these tests pin the
contract: discovery, classification, extraction, ranking, failure handling and
the outbound-fetch policy.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

import httpx
import pytest

from otra.config import Settings as PipelineSettings
from otra.http import Fetcher, FetchError, FetchRejected
from otra_ai.settings import AISettings
from otra_ai.web import (
    CrossrefProvider,
    FederalReserveHistoryProvider,
    GdeltProvider,
    OpenAlexProvider,
    ProviderOutcome,
    Query,
    SearchResult,
    WebResearcher,
    best_passages,
    build_queries,
    classify_source,
    extract_metadata,
    html_to_text,
)

SETTINGS = AISettings(_env_file=None, ai_research_page_fetches=2)


@dataclass
class StubResult:
    body: str
    url: str = "https://example.com/"

    def text(self, encoding: str = "utf-8") -> str:
        return self.body


class StubFetcher:
    """Minimal stand-in for :class:`otra.http.Fetcher`."""

    def __init__(self, pages: dict[str, str] | None = None, *, fail: bool = False) -> None:
        self.pages = pages or {}
        self.fail = fail
        self.calls: list[str] = []

    def get(self, url: str, **kwargs: object) -> StubResult:
        self.calls.append(url)
        if self.fail:
            raise FetchError("stub failure")
        for key, body in self.pages.items():
            if key in url:
                return StubResult(body, url)
        raise FetchError(f"no stub page for {url}")

    def get_document(self, url: str, **kwargs: object) -> StubResult:
        return self.get(url, **kwargs)

    def close(self) -> None:
        return None


SITEMAP = """<?xml version="1.0" encoding="UTF-8"?>
<urlset>
  <url><loc>https://www.federalreservehistory.org/essays/subprime-mortgage-crisis</loc></url>
  <url><loc>https://www.federalreservehistory.org/essays/great-recession-of-200709</loc></url>
  <url><loc>https://www.federalreservehistory.org/essays/great-depression</loc></url>
  <url><loc>https://www.federalreservehistory.org/essays/asian-financial-crisis</loc></url>
  <url><loc>https://www.federalreservehistory.org/essays/savings-and-loan-crisis</loc></url>
  <url><loc>https://www.federalreservehistory.org/essays/great-inflation</loc></url>
  <url><loc>https://www.federalreservehistory.org/essays/about-the-site</loc></url>
</urlset>"""


def federal_reserve_fetcher() -> StubFetcher:
    return StubFetcher({"sitemap.xml": SITEMAP})


# --------------------------------------------------------------------------
# Text handling
# --------------------------------------------------------------------------


def test_html_to_text_keeps_prose_and_drops_chrome() -> None:
    raw = """
    <html><head><style>.x{color:red}</style><script>alert(1)</script></head>
    <body><nav>Home | Markets</nav>
    <article><h1>Subprime mortgage crisis</h1>
    <p>Lending standards loosened during a housing boom.</p>
    <p>Loans were pooled into securities whose risk was hard to assess.</p></article>
    <footer>Copyright</footer></body></html>
    """
    text = html_to_text(raw)
    assert "Lending standards loosened" in text
    assert "hard to assess" in text
    assert "alert(1)" not in text
    assert "color:red" not in text
    assert "Copyright" not in text
    assert "Home | Markets" not in text


def test_extract_metadata_reads_title_publisher_and_date() -> None:
    raw = """
    <html><head>
      <title>Subprime Mortgage Crisis | Federal Reserve History</title>
      <meta property="og:site_name" content="Federal Reserve History">
      <meta property="article:published_time" content="2020-11-13T00:00:00Z">
    </head><body><p>Text</p></body></html>
    """
    meta = extract_metadata(raw, "https://www.federalreservehistory.org/essays/subprime-mortgage-crisis")
    assert meta["title"].startswith("Subprime Mortgage Crisis")
    assert meta["publisher"] == "Federal Reserve History"
    assert meta["published"] == "2020-11-13"
    assert meta["host"] == "www.federalreservehistory.org"


def test_best_passages_prefers_the_relevant_paragraph() -> None:
    text = "\n".join(
        [
            "The museum is open from ten in the morning until six in the evening every weekday.",
            "Securitisation pooled thousands of subprime mortgages into instruments whose risk was opaque.",
            "Visitors are asked to leave large bags at the cloakroom before entering the gallery.",
        ]
    )
    passages = best_passages(text, "subprime mortgages securitisation risk", limit=1)
    assert passages and "Securitisation" in passages[0]


def test_source_classification_uses_the_host() -> None:
    assert classify_source("https://www.federalreservehistory.org/essays/great-depression") == 1
    assert classify_source("https://doi.org/10.1000/xyz") == 2
    assert classify_source("https://en.wikipedia.org/wiki/Crisis") == 4


# --------------------------------------------------------------------------
# Query generation
# --------------------------------------------------------------------------


def test_historical_questions_get_historical_queries() -> None:
    queries = build_queries(
        "Why did the 2008 financial crisis happen?",
        entities=["The global financial crisis"],
        years=[2007, 2008, 2009],
        aliases=("2008 crisis", "subprime mortgage crisis"),
        max_queries=3,
    )
    assert queries
    assert all(not query.current for query in queries)
    assert any("causes" in query.text for query in queries)
    assert any("2007" in query.text for query in queries)
    assert queries[0].aliases == ("2008 crisis", "subprime mortgage crisis")


def test_current_questions_get_current_queries() -> None:
    queries = build_queries(
        "What are the latest major developments in central-bank policy?",
        current=True,
        max_queries=3,
    )
    assert queries
    assert all(query.current for query in queries)
    assert any("latest" in query.text for query in queries)


def test_comparison_generates_one_query_per_subject() -> None:
    queries = build_queries(
        "Compare 1929 and 2008.",
        entities=["The Great Depression", "The global financial crisis"],
        years=[1929, 2008],
        max_queries=3,
    )
    joined = " | ".join(query.text.lower() for query in queries)
    assert "depression" in joined
    assert "financial crisis" in joined


# --------------------------------------------------------------------------
# Providers
# --------------------------------------------------------------------------


def test_federal_reserve_provider_ignores_generic_word_matches(tmp_path) -> None:
    provider = FederalReserveHistoryProvider(
        federal_reserve_fetcher(),  # type: ignore[arg-type]
        disk_cache=tmp_path / "sitemap.xml",
    )
    provider.__class__._cache = None  # type: ignore[attr-defined]
    query = Query(
        text="global financial crisis 2007-2009",
        years=(2007, 2008, 2009),
        aliases=("2008 crisis", "subprime mortgage crisis", "gfc"),
    )
    results = asyncio.run(provider.search(query, limit=5))
    urls = " ".join(result.url for result in results)
    assert "subprime-mortgage-crisis" in urls
    assert "asian-financial-crisis" not in urls
    assert "savings-and-loan-crisis" not in urls
    assert all(result.tier == 1 for result in results)


def test_openalex_provider_rebuilds_abstracts() -> None:
    payload = (
        '{"results": [{"id": "https://openalex.org/W1", "title": "Causes of the 2008 crisis",'
        ' "publication_year": 2011, "publication_date": "2011-05-01", "doi": "https://doi.org/10.1/x",'
        ' "abstract_inverted_index": {"Housing": [0], "credit": [1], "expanded.": [2]},'
        ' "primary_location": {"source": {"display_name": "Journal of Finance"}}}]}'
    )
    fetcher = StubFetcher({"api.openalex.org": payload})
    provider = OpenAlexProvider(fetcher)  # type: ignore[arg-type]
    query = Query(text="causes of the 2008 crisis")
    results = asyncio.run(provider.search(query, limit=3))
    assert results
    assert results[0].snippet.startswith("Housing credit expanded")
    assert results[0].publisher == "Journal of Finance"
    assert results[0].tier == 2
    assert results[0].published == "2011-05-01"


def test_gdelt_provider_declines_pre_2017_queries() -> None:
    fetcher = StubFetcher({})
    provider = GdeltProvider(fetcher)  # type: ignore[arg-type]
    results = asyncio.run(provider.search(Query(text="subprime", years=(2008,)), limit=3))
    assert results == []
    assert fetcher.calls == []


def test_crossref_provider_classifies_papers_as_research() -> None:
    payload = (
        '{"message": {"items": [{"title": ["Securitization and the crisis"], "DOI": "10.1/abc",'
        ' "issued": {"date-parts": [[2014, 10, 3]]}, "container-title": ["Journal of Risk"]}]}}'
    )
    provider = CrossrefProvider(StubFetcher({"api.crossref.org": payload}))  # type: ignore[arg-type]
    results = asyncio.run(provider.search(Query(text="securitization crisis"), limit=2))
    assert results and results[0].url == "https://doi.org/10.1/abc"
    assert results[0].tier == 2
    assert results[0].published == "2014-01-01"


# --------------------------------------------------------------------------
# Orchestration
# --------------------------------------------------------------------------


def test_web_researcher_fetches_pages_and_marks_verification(tmp_path) -> None:
    page = (
        "<html><head><title>Subprime Mortgage Crisis</title>"
        '<meta property="og:site_name" content="Federal Reserve History"></head>'
        "<body><article><p>The 2007-10 crisis stemmed in part from an expansion of mortgages to "
        "high-risk borrowers, whose loans were bundled into mortgage-backed securities.</p>"
        "<p>When house prices fell, losses spread through the financial system.</p>"
        "</article></body></html>"
    )
    fetcher = StubFetcher(
        {
            "sitemap.xml": SITEMAP,
            "subprime-mortgage-crisis": page,
        }
    )
    provider = FederalReserveHistoryProvider(
        fetcher,  # type: ignore[arg-type]
        disk_cache=tmp_path / "sitemap.xml",
    )
    provider.__class__._cache = None  # type: ignore[attr-defined]
    researcher = WebResearcher(
        SETTINGS,
        fetcher=fetcher,  # type: ignore[arg-type]
        providers=[provider],
        page_cache_dir=tmp_path / "pages",
    )

    async def run() -> tuple[list[SearchResult], list[ProviderOutcome]]:
        return await researcher.research(
            [Query(text="subprime mortgage crisis", years=(2007, 2008), aliases=("subprime",))],
            focus="subprime mortgage crisis causes",
            max_sources=3,
            timeout_seconds=10.0,
        )

    results, outcomes = asyncio.run(run())
    assert results
    assert results[0].fetched is True
    evidence = results[0].as_evidence()
    assert evidence["verification"] == "full-text"
    assert evidence["official"] is True
    assert "mortgage-backed securities" in evidence["excerpt"]
    assert outcomes and outcomes[0].ok


def test_provider_failure_is_reported_not_raised(tmp_path) -> None:
    broken = FederalReserveHistoryProvider(
        StubFetcher(fail=True),  # type: ignore[arg-type]
        disk_cache=tmp_path / "sitemap.xml",
    )
    broken.__class__._cache = None  # type: ignore[attr-defined]
    researcher = WebResearcher(SETTINGS, fetcher=StubFetcher(), providers=[broken])  # type: ignore[arg-type]
    results, outcomes = asyncio.run(
        researcher.research(
            [Query(text="subprime mortgage crisis")],
            focus="subprime",
            max_sources=2,
            timeout_seconds=5.0,
        )
    )
    assert results == []
    assert outcomes
    assert outcomes[0].ok is False


def test_tier_one_outranks_journalism_at_similar_relevance() -> None:
    researcher = WebResearcher(SETTINGS, fetcher=StubFetcher(), providers=[])  # type: ignore[arg-type]
    focus = "subprime mortgage crisis causes"
    official = SearchResult(
        title="Subprime mortgage crisis",
        url="https://www.federalreservehistory.org/essays/subprime-mortgage-crisis",
        publisher="Federal Reserve History",
        tier=1,
        provider="federalreservehistory",
        snippet="The subprime mortgage crisis and its causes.",
    )
    news = SearchResult(
        title="Subprime mortgage crisis: what caused it",
        url="https://news.example.com/story",
        publisher="News",
        tier=3,
        provider="gdelt",
        snippet="The subprime mortgage crisis and its causes.",
    )
    ranked = researcher._finalise(
        [news, official], max_sources=2, focus=focus, current=False
    )
    assert ranked[0].tier == 1


# --------------------------------------------------------------------------
# Outbound fetch policy for documents
# --------------------------------------------------------------------------


def document_settings() -> PipelineSettings:
    return PipelineSettings(
        otra_env="test",
        http_timeout_seconds=5.0,
        http_retries=0,
        http_backoff_seconds=0.0,
        http_max_bytes=200_000,
        allow_insecure_urls=True,
        http_host_min_interval_seconds=0.0,
    )


def test_get_document_accepts_html_but_plain_get_does_not() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=b"<html><body><p>Hello research</p></body></html>",
            headers={"content-type": "text/html; charset=utf-8"},
        )

    with Fetcher(document_settings(), transport=httpx.MockTransport(handler)) as fetcher:
        result = fetcher.get_document("http://example.com/page")
        assert "Hello research" in result.text()
        with pytest.raises(FetchError):
            fetcher.get("http://example.com/page")


def test_get_document_follows_a_safe_redirect_and_revalidates_each_hop() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/start":
            return httpx.Response(302, headers={"location": "http://example.com/next"})
        return httpx.Response(
            200, content=b"<p>final</p>", headers={"content-type": "text/html"}
        )

    with Fetcher(document_settings(), transport=httpx.MockTransport(handler)) as fetcher:
        result = fetcher.get_document("http://example.com/start")
        assert "final" in result.text()


def test_get_document_refuses_a_redirect_to_a_private_address() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "http://127.0.0.1/secret"})

    with Fetcher(document_settings(), transport=httpx.MockTransport(handler)) as fetcher:
        with pytest.raises(FetchRejected):
            fetcher.get_document("http://example.com/start")


def test_get_document_refuses_binary_and_unexpected_types() -> None:
    def pdf(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, content=b"%PDF-1.7", headers={"content-type": "application/pdf"}
        )

    with Fetcher(document_settings(), transport=httpx.MockTransport(pdf)) as fetcher:
        with pytest.raises(FetchError):
            fetcher.get_document("http://example.com/paper.pdf")

    def json_response(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, content=b"{}", headers={"content-type": "application/json"}
        )

    with Fetcher(document_settings(), transport=httpx.MockTransport(json_response)) as fetcher:
        with pytest.raises(FetchError):
            fetcher.get_document("http://example.com/api")


def test_get_document_is_size_capped() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, content=b"x" * 5000, headers={"content-type": "text/html"}
        )

    with Fetcher(document_settings(), transport=httpx.MockTransport(handler)) as fetcher:
        with pytest.raises(FetchError):
            fetcher.get_document("http://example.com/huge", max_bytes=1000)
