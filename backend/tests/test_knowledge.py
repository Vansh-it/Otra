"""Internal knowledge index tests.

Every query here is a real phrasing a reader would use. The index must reach the
right dossier without exact-title matching and without an embedding service.
"""

from __future__ import annotations

from otra_ai.knowledge import (
    KnowledgeIndex,
    aspects_in,
    tokenize,
    years_in,
)

INDEX = KnowledgeIndex()

GFC_PHRASINGS = (
    "Explain the 2008 crisis.",
    "Why did the 2008 financial crisis happen?",
    "What caused the global financial crisis?",
    "Explain the subprime mortgage crisis.",
    "What happened in 2007-2009?",
    "Why did Lehman Brothers collapse?",
    "How did the mortgage crisis spread globally?",
    "Explain the GFC.",
    "How did the banking system nearly collapse?",
)


def test_the_whole_otra_record_is_indexed_not_just_snapshots() -> None:
    stats = INDEX.stats()
    assert stats["documents"] >= 200
    assert stats["byKind"]["historical_dossier"] >= 30
    assert stats["byKind"]["times_archive_year"] >= 100
    assert stats["byKind"]["source_registry"] >= 1
    # Body sections, not only titles, are chunked.
    assert stats["chunks"] > stats["documents"]


def test_every_dossier_id_is_stable_and_unique() -> None:
    documents = INDEX.documents
    ids = [document.doc_id for document in documents]
    assert len(ids) == len(set(ids))
    dossier = INDEX.document("dossier:global-financial-crisis")
    assert dossier is not None
    assert dossier.url == "/history/global-financial-crisis"
    headings = {chunk.heading for chunk in dossier.chunks}
    assert {"summary", "timeline", "policy_response", "economic_impact"} <= headings


def test_all_common_phrasings_reach_the_gfc_dossier() -> None:
    for question in GFC_PHRASINGS:
        hits = INDEX.search(question, limit=4)
        assert hits, question
        assert hits[0].document.doc_id == "dossier:global-financial-crisis", (
            question,
            hits[0].document.doc_id,
        )


def test_aftermath_dossier_never_outranks_the_crisis_itself() -> None:
    hits = INDEX.search("Explain 2008 crisis.", limit=6)
    ids = [hit.document.doc_id for hit in hits]
    assert ids[0] == "dossier:global-financial-crisis"
    aftermath = [index for index, doc_id in enumerate(ids) if doc_id == "dossier:post-gfc-expansion"]
    if aftermath:
        assert aftermath[0] > 0


def test_a_shared_year_alone_does_not_return_a_document() -> None:
    # \"2020\" is a year, not a topic: the pandemic dossier is the answer, and a
    # dossier that merely spans that year must not surface on the year alone.
    hits = INDEX.search("What caused the pandemic market crash?", limit=5)
    assert hits[0].document.doc_id == "dossier:covid-crash"
    ids = [hit.document.doc_id for hit in hits]
    assert "dossier:gold-standard-boom" not in ids


def test_comparison_returns_both_dossiers() -> None:
    ids = [hit.document.doc_id for hit in INDEX.search("Compare 1929 and 2008.", limit=6)]
    assert "dossier:great-depression" in ids
    assert "dossier:global-financial-crisis" in ids


def test_inflation_era_returns_the_inflation_dossier() -> None:
    ids = [hit.document.doc_id for hit in INDEX.search("What caused the 1970s inflation era?", limit=5)]
    assert ids[0] == "dossier:great-inflation"


def test_current_intent_prefers_the_live_edition_over_historical_dossiers() -> None:
    hits = INDEX.search(
        "What are the latest major developments in global central-bank policy?",
        limit=5,
        intent="current",
    )
    assert hits
    assert hits[0].document.kind == "times_story"


def test_body_content_is_retrievable_not_only_metadata() -> None:
    hits = INDEX.search("Why did the 2008 crisis happen?", limit=3, per_document=2)
    gfc = [hit for hit in hits if hit.document.doc_id == "dossier:global-financial-crisis"]
    assert gfc
    text = " ".join(hit.chunk.text for hit in gfc).lower()
    assert "mortgage" in text or "leverage" in text or "funding" in text


def test_helpers_parse_years_and_intent() -> None:
    assert years_in("Compare 1929 and 2008") == {1929, 2008}
    assert "cause" in aspects_in("Why did it happen?")
    assert "compare" in aspects_in("Compare 1929 with 2008")
    assert "2008" in tokenize("The 2008 crisis")
