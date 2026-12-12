"""Evidence validation, prompt and plan tests.

External retrieval is disabled here so nothing touches the network. The
two-source regression cases live in ``test_research_regression.py``.
"""

from __future__ import annotations

import asyncio

from otra_ai.research import (
    RESEARCH_SYSTEM_PROMPT,
    ResearchBundle,
    ResearchPlan,
    ResearchService,
    research_messages,
    validate_research_answer,
)
from otra_ai.settings import AISettings
from otra_ai.snapshot import SnapshotView

SETTINGS = AISettings(_env_file=None, ai_enabled=True, ai_research_enabled=False)
PLAN_SETTINGS = AISettings(_env_file=None, ai_enabled=True, ai_research_enabled=True)

INTERNAL = {
    "ref": "O1",
    "type": "series",
    "title": "US CPI inflation",
    "seriesId": "us.cpi_yoy",
    "publishedAt": "2026-09-30",
    "value": 3.71725,
    "unit": "% YoY",
    "publisher": "OTRA published snapshot",
    "url": "/research?series=us.cpi_yoy",
    "excerpt": "US CPI inflation latest observation 2026-09-30: 3.71725",
}
EXTERNAL = {
    "ref": "E1",
    "type": "official",
    "kind": "official-release",
    "title": "Federal Reserve statement",
    "publisher": "Federal Reserve",
    "url": "https://www.federalreserve.gov/newsevents/pressreleases/x.htm",
    "publishedAt": "2026-11-12",
    "official": True,
    "excerpt": "The Committee decided to maintain the target range.",
}


def plan(*, needs_external: bool = False, news: bool = False) -> ResearchPlan:
    return ResearchPlan(
        question="What is the latest inflation reading?",
        retrieval_query="What is the latest inflation reading?",
        intent="current" if needs_external else "data",
        current_intent=True,
        news_intent=news,
        data_intent=True,
        comparison_intent=False,
        historical_intent=False,
        snapshot_freshness={"status": "fresh", "generated_at": "2026-11-15T00:00:00+00:00"},
        internal_relevant=True,
        needs_external=needs_external,
        reason="test",
        region="united-states",
    )


def bundle(*, external: bool = False, news: bool = False) -> ResearchBundle:
    return ResearchBundle(
        plan=plan(needs_external=external or news, news=news),
        internal=[dict(INTERNAL)],
        external=[dict(EXTERNAL)] if external or news else [],
        snapshot_freshness={"status": "fresh", "generated_at": "2026-11-15T00:00:00+00:00"},
    )


def test_grounded_answer_with_citation_is_accepted() -> None:
    text = "US inflation stood at 3.71725 % YoY on 2026-09-30, according to OTRA's published series [O1]."
    assert validate_research_answer(text, bundle()) == []


def test_ungrounded_number_is_rejected() -> None:
    text = "US inflation was 9.12345 % YoY on 2026-09-30, according to OTRA [O1]."
    problems = validate_research_answer(text, bundle())
    assert any("ungrounded number" in problem for problem in problems)


def test_unknown_citation_is_rejected() -> None:
    text = "The published series shows inflation of 3.71725 % YoY [O9]."
    problems = validate_research_answer(text, bundle())
    assert any("[O9]" in problem for problem in problems)


def test_external_citation_without_external_evidence_is_rejected() -> None:
    text = "The central bank said inflation was 3.71725 % YoY [E1]."
    problems = validate_research_answer(text, bundle())
    assert any("external citation" in problem for problem in problems)


def test_claiming_a_web_search_without_evidence_is_rejected() -> None:
    text = "I searched the web and inflation was 3.71725 % YoY [O1]."
    problems = validate_research_answer(text, bundle())
    assert any("claims external research" in problem for problem in problems)


def test_external_evidence_can_be_cited_when_it_was_retrieved() -> None:
    text = "Inflation was 3.71725 % YoY, according to OTRA [O1]. The Federal Reserve maintained its target range [E1]."
    assert validate_research_answer(text, bundle(external=True)) == []


def test_long_answer_must_cite_otra_evidence_when_it_exists() -> None:
    filler = "This paragraph explains the mechanism in neutral language without any new figures. " * 15
    problems = validate_research_answer(filler, bundle())
    assert any("no OTRA source is cited" in problem for problem in problems)


def test_sources_expose_refs_metadata_and_official_flags() -> None:
    rows = bundle(external=True).sources()
    assert [row["ref"] for row in rows] == ["O1", "E1"]
    assert rows[0]["kind"] == "otra"
    assert rows[1]["kind"] == "external"
    assert rows[1]["official"] is True
    assert rows[1]["url"].startswith("https://")
    for row in rows:
        assert row["title"]
        assert row["publisher"]
        assert "verification" in row
        assert "freshness" in row


def test_prompt_carries_research_status_and_two_source_rules() -> None:
    messages = research_messages(bundle(external=True), [])
    assert messages[0]["content"] == RESEARCH_SYSTEM_PROMPT
    assert "OTRA_INTERNAL" in messages[0]["content"]
    assert "EXTERNAL_WEB" in messages[0]["content"]
    payload = messages[-1]["content"]
    assert "researchStatus" in payload
    assert '"externalStatus":"used"' in payload
    assert "[E1]" in payload or "E1" in payload


def test_internal_gather_finds_cpi_and_a_chart_without_network() -> None:
    service = ResearchService(SnapshotView(), SETTINGS)
    result = asyncio.run(service.gather("What is the latest US inflation reading?"))
    series = [item for item in result.internal if item.get("type") == "series"]
    assert any(item.get("seriesId") == "us.cpi_yoy" for item in series)
    assert result.chart is not None
    assert result.chart["seriesId"] in {item.get("seriesId") for item in series}
    assert len(result.chart["points"]) >= 4
    assert result.chart["source"]
    assert result.chart["latestDate"]


def test_external_research_is_disabled_by_configuration() -> None:
    service = ResearchService(SnapshotView(), SETTINGS)
    result = asyncio.run(service.gather("What did the Fed announce today?"))
    assert result.external == []
    assert result.external_attempted is False
    assert result.plan.reason == "research_disabled"
    assert result.external_status == "not_attempted"


def test_plan_separates_conceptual_current_and_internal_questions() -> None:
    service = ResearchService(SnapshotView(), PLAN_SETTINGS)
    conceptual = service.plan("What is a yield curve?")
    current = service.plan("What is the latest FOMC decision?")
    internal_only = service.plan("Explain the GFC using only OTRA")
    assert conceptual.current_intent is False
    # A question OTRA cannot answer internally goes to the web instead of being
    # refused; that is the point of the second source.
    assert conceptual.needs_external is True
    assert conceptual.reason == "no_internal_evidence"
    assert current.current_intent is True
    assert current.needs_external is True
    assert internal_only.needs_external is False
    assert internal_only.reason == "explicit_internal_only_request"


def test_non_research_small_talk_does_not_call_the_web() -> None:
    service = ResearchService(SnapshotView(), PLAN_SETTINGS)
    result = service.plan("thanks")
    assert result.needs_external is False
    assert result.reason == "trivial_question"
