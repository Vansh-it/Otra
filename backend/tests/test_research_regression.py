"""The ten mandatory research regression cases.

They run against the real OTRA knowledge index and the real published snapshot.
Only the external layer is stubbed, so these tests are deterministic and need no
network; the live endpoints are covered separately by ``tests/live_research.py``.
"""

from __future__ import annotations

import asyncio
from typing import Any

from otra_ai.knowledge import KnowledgeIndex
from otra_ai.research import (
    ResearchBundle,
    ResearchService,
    no_evidence_answer,
    research_messages,
    validate_research_answer,
)
from otra_ai.settings import AISettings
from otra_ai.snapshot import SnapshotView
from otra_ai.web import ProviderOutcome, SearchResult

SETTINGS = AISettings(
    _env_file=None,
    ai_enabled=True,
    ai_research_enabled=True,
    ai_research_max_sources=6,
    ai_research_max_queries=3,
)


def external_row(
    title: str = "Subprime Mortgage Crisis",
    url: str = "https://www.federalreservehistory.org/essays/subprime-mortgage-crisis",
    tier: int = 1,
    published: str | None = "2020-11-13",
    text: str = (
        "The 2007-10 crisis stemmed in part from an expansion of mortgages to high-risk "
        "borrowers. Losses on mortgage-backed securities undermined short-term wholesale "
        "funding and confidence in counterparties."
    ),
) -> SearchResult:
    return SearchResult(
        title=title,
        url=url,
        publisher="Federal Reserve History" if tier == 1 else "News",
        tier=tier,
        provider="federalreservehistory" if tier == 1 else "gdelt",
        published=published,
        passages=(text,),
        fetched=True,
        score=6.0,
    )


class StubWeb:
    """An external layer that returns fixed evidence."""

    def __init__(self, rows: list[SearchResult] | None = None) -> None:
        self.rows = rows if rows is not None else [external_row()]
        self.queries: list[Any] = []

    async def research(
        self, queries: list[Any], *, focus: str, max_sources: int, timeout_seconds: float, current: bool
    ) -> tuple[list[SearchResult], list[ProviderOutcome]]:
        self.queries = list(queries)
        return self.rows[:max_sources], [ProviderOutcome("federalreservehistory", True, len(self.rows))]

    async def aclose(self) -> None:
        return None


class FailingWeb:
    async def research(self, *args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("provider exploded")

    async def aclose(self) -> None:
        return None


class EmptyWeb:
    async def research(
        self, queries: list[Any], *, focus: str, max_sources: int, timeout_seconds: float, current: bool
    ) -> tuple[list[SearchResult], list[ProviderOutcome]]:
        return [], [
            ProviderOutcome("federalreservehistory", True, 0),
            ProviderOutcome("openalex", False, 0, error="timeout"),
        ]

    async def aclose(self) -> None:
        return None


class BrokenKnowledge(KnowledgeIndex):
    def search(self, *args: Any, **kwargs: Any) -> Any:  # type: ignore[override]
        raise RuntimeError("index unavailable")


def service(web: Any = None, knowledge: KnowledgeIndex | None = None) -> ResearchService:
    return ResearchService(
        SnapshotView(),
        SETTINGS,
        knowledge=knowledge or KnowledgeIndex(),
        web=web or StubWeb(),
    )


def gather(svc: ResearchService, question: str, history: list[dict[str, str]] | None = None) -> ResearchBundle:
    return asyncio.run(svc.gather(question, history or []))


def internal_titles(bundle: ResearchBundle) -> list[str]:
    return [str(item.get("title")) for item in bundle.internal]


def internal_urls(bundle: ResearchBundle) -> list[str]:
    return [str(item.get("url")) for item in bundle.internal]


# --- Test 1: the Global Financial Crisis ---------------------------------


def test_1_explain_2008_crisis_retrieves_the_crisis_dossier_not_the_aftermath() -> None:
    bundle = gather(service(), "Explain the 2008 financial crisis.")
    urls = internal_urls(bundle)
    assert urls, "internal retrieval returned nothing"
    assert urls[0] == "/history/global-financial-crisis"
    assert "The global financial crisis" in internal_titles(bundle)
    # The low-rate expansion may appear only as supplementary context.
    if any("low-rate expansion" in title.lower() for title in internal_titles(bundle)):
        assert internal_titles(bundle).index("The global financial crisis") < next(
            index
            for index, title in enumerate(internal_titles(bundle))
            if "low-rate expansion" in title.lower()
        )
    assert bundle.external_attempted is True
    assert bundle.has_external is True
    assert bundle.external_status == "used"
    assert bundle.internal[0]["freshness"]["status"] == "historical"
    # The dossier body, not a one-line summary, reaches the model.
    excerpt = bundle.internal[0]["excerpt"].lower()
    assert "mortgage" in excerpt and ("funding" in excerpt or "leverage" in excerpt)


def test_1_answer_that_denies_otra_has_the_explanation_is_impossible_to_ground() -> None:
    bundle = gather(service(), "Explain the 2008 financial crisis.")
    assert bundle.has_internal
    assert bundle.internal[0]["url"] == "/history/global-financial-crisis"
    good = (
        "The global financial crisis began as a housing credit problem and became a crisis of "
        "funding and trust [O1]. Mortgage losses undermined short-term wholesale funding [E1]."
    )
    assert validate_research_answer(good, bundle) == []


# --- Test 2: causes -------------------------------------------------------


def test_2_causes_reach_the_drivers_recorded_in_the_dossier() -> None:
    bundle = gather(service(), "Why did the 2008 financial crisis happen?")
    assert internal_urls(bundle)[0] == "/history/global-financial-crisis"
    excerpt = " ".join(item["excerpt"] for item in bundle.internal).lower()
    for term in ("mortgage", "securit", "leverage", "funding"):
        assert term in excerpt, term
    assert bundle.external_attempted is True
    assert any(query.aspect in ("causes", "general") for query in bundle.plan.queries)


# --- Test 3: historical comparison ----------------------------------------


def test_3_comparison_retrieves_both_dossiers() -> None:
    bundle = gather(service(), "Compare 1929 and 2008.")
    urls = internal_urls(bundle)
    assert "/history/great-depression" in urls
    assert "/history/global-financial-crisis" in urls
    assert bundle.external_attempted is True
    assert bundle.plan.comparison_intent is True


# --- Test 4: 1970s inflation ----------------------------------------------


def test_4_inflation_era_retrieves_the_great_inflation_and_the_oil_shock() -> None:
    bundle = gather(service(), "What caused the 1970s inflation era?")
    urls = internal_urls(bundle)
    assert "/history/great-inflation" in urls
    # Followed through OTRA's own event graph as related context.
    assert "/history/oil-shock" in urls
    assert bundle.external_attempted is True


# --- Test 5: pandemic -----------------------------------------------------


def test_5_pandemic_question_retrieves_the_pandemic_dossier() -> None:
    bundle = gather(service(), "What caused the pandemic market crash?")
    assert internal_urls(bundle)[0] == "/history/covid-crash"
    assert bundle.external_attempted is True


# --- Test 6: current central-bank policy ----------------------------------


def test_6_current_question_searches_current_sources_and_labels_dates() -> None:
    bundle = gather(
        service(web=StubWeb([external_row(title="ECB holds rates", tier=3, published="2026-11-28")])),
        "What are the latest major developments in global central-bank policy?",
    )
    assert bundle.plan.current_intent is True
    assert bundle.plan.historical_intent is False
    assert bundle.external_attempted is True
    assert bundle.external
    assert bundle.external[0]["freshness"]["status"] == "current"
    # Current queries only; a historical window must not be requested here.
    assert all(query.current for query in bundle.plan.queries)
    dating = research_messages(bundle, [])[-1]["content"]
    assert "2026-11-28" in dating


# --- Test 7: OTRA's own data ----------------------------------------------


def test_7_internal_data_question_uses_the_published_series_and_its_date() -> None:
    bundle = gather(service(), "What does OTRA's current US inflation data show?")
    series = [item for item in bundle.internal if item.get("type") == "series"]
    assert series, "no OTRA series retrieved"
    assert series[0]["seriesId"] == "us.cpi_yoy"
    assert series[0]["publishedAt"], "the observation date must be present"
    assert series[0]["freshness"]["status"] in ("current", "delayed")
    assert series[0]["sources"]
    assert bundle.internal[0]["type"] == "series"
    assert bundle.chart is not None
    assert bundle.chart["latestDate"] == series[0]["publishedAt"]


# --- Test 8: no evidence anywhere -----------------------------------------


def test_8_no_evidence_is_disclosed_not_invented() -> None:
    bundle = gather(
        service(web=EmptyWeb()),
        "What was the coupon on the 1847 Ottoman railway bond?",
    )
    assert bundle.has_internal is False
    assert bundle.has_external is False
    assert bundle.external_attempted is True
    assert bundle.external_status in ("failed", "no_results")
    assert bundle.coverage["gaps"], "the bundle must record what could not be found"
    messages = research_messages(bundle, [])
    assert "Do not attribute anything to OTRA" in messages[-1]["content"]
    fabricated = "The coupon was 7.5 percent [O4]."
    problems = validate_research_answer(fabricated, bundle)
    assert any("citation does not exist" in problem for problem in problems)

    # The Brain answers this case without a model call, so the limitation cannot
    # drift into invented prose.
    limitation = no_evidence_answer(bundle)
    assert limitation.startswith("# Research limitation")
    assert "no answer is given" in limitation
    assert "[O" not in limitation and "[E" not in limitation


# --- Test 9: external provider failure ------------------------------------


def test_9_external_failure_still_answers_from_otra_and_discloses_it() -> None:
    bundle = gather(service(web=FailingWeb()), "Explain the 2008 financial crisis.")
    assert bundle.has_internal is True
    assert bundle.external == []
    assert bundle.external_attempted is True
    assert bundle.external_status == "failed"
    assert bundle.external_error == "external_research_unavailable"
    assert any("External research was attempted" in note for note in bundle.notes)
    messages = research_messages(bundle, [])
    assert "imply a web search succeeded" in messages[-1]["content"].lower()
    answer = "The crisis began as a housing credit problem [O1]."
    assert validate_research_answer(answer, bundle) == []


# --- Test 10: internal index failure --------------------------------------


def test_10_internal_failure_still_uses_external_and_forbids_otra_citations() -> None:
    bundle = gather(service(knowledge=BrokenKnowledge()), "Explain the 2008 financial crisis.")
    assert bundle.has_internal is False
    assert bundle.internal_error == "internal_index_unavailable"
    assert bundle.has_external is True
    assert bundle.external_attempted is True
    assert any("No OTRA citation may be used" in note for note in bundle.notes)
    fabricated = "OTRA's dossier says the crisis began in 2007 [O1]. " + " ".join(
        ["This paragraph adds neutral explanation without new figures."] * 12
    )
    problems = validate_research_answer(fabricated, bundle)
    assert any("citation does not exist" in problem for problem in problems)
    grounded = "The crisis began as a housing credit problem [E1]. " + " ".join(
        ["This paragraph adds neutral explanation without new figures."] * 12
    )
    assert validate_research_answer(grounded, bundle) == []


# --- follow-up context -----------------------------------------------------


def test_follow_up_keeps_the_research_topic() -> None:
    history = [
        {"role": "user", "content": "Explain the 2008 financial crisis."},
        {"role": "assistant", "content": "It began as a housing credit problem [O1]."},
    ]
    bundle = gather(service(), "What role did securitization play?", history)
    assert bundle.plan.carryover
    assert "2008" in bundle.plan.carryover
    assert internal_urls(bundle)[0] == "/history/global-financial-crisis"


def test_comparison_follow_up_reaches_both_events() -> None:
    history = [
        {"role": "user", "content": "Explain the 2008 financial crisis."},
        {"role": "assistant", "content": "It began as a housing credit problem [O1]."},
    ]
    bundle = gather(service(), "Compare it with 1929.", history)
    urls = internal_urls(bundle)
    assert "/history/great-depression" in urls
    assert "/history/global-financial-crisis" in urls
