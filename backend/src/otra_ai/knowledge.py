"""OTRA's internal knowledge index.

The Brain used to search only the published numerical snapshot plus a one-line
summary per historical dossier. That is why "Explain 2008 crisis." returned the
*aftermath* dossier: the ranking counted token overlap, the 2008 dossier's body
was never indexed, and a document could win on a shared year alone.

This module indexes the actual OTRA material — every historical dossier in full,
the OTRA Times archive and live edition, the source registry and the published
series and signals — into heading-level chunks and ranks them with:

* BM25 lexical relevance over the chunk text,
* a title/phrase boost,
* curated event aliases (the GFC is also "2008 crisis", "subprime", "Lehman"),
* year and entity matching that only *amplifies* a topical match,
* a document-type prior,
* a section prior driven by what the question asks for,
* a penalty for aftermath-only records when the question asks about causes.

The index is rebuilt when a source file changes, so newly published dossiers,
stories and snapshots become searchable without a restart. No embedding service
is required: lexical retrieval works on its own, and the alias layer supplies the
semantic bridging that pure keyword search would miss.
"""

from __future__ import annotations

import json
import math
import re
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

BACKEND_ROOT = Path(__file__).resolve().parents[2]
HISTORY_CONFIG = BACKEND_ROOT / "config" / "historical_events.json"
SOURCE_CONFIG = BACKEND_ROOT / "config" / "data_sources.json"
TIMES_DIR = BACKEND_ROOT / "snapshots" / "times"
SNAPSHOT_PATH = BACKEND_ROOT / "snapshots" / "snapshot.json"

_STOP = set(
    """
    the a an and or of for to in on at by with from as is are was were be been being this that
    these those it its about into over under what when where which who whom how why does do did
    can could would should may might will just latest current today recent please tell show give
    me my we our you your i there here have has had more most much many than then also very
    explain explained describe discuss overview summary brief detail details
    """.split()
)

#: Curated aliases per dossier. A question phrased the way people actually phrase
#: it must reach the dossier even when it shares no title words with it.
EVENT_ALIASES: dict[str, tuple[str, ...]] = {
    "gold-standard-boom": ("gold standard", "classical gold standard", "pre-fed era"),
    "panic-1907": ("panic of 1907", "1907 panic", "knickerbocker"),
    "fed-founding": ("federal reserve act", "founding of the fed", "1913 fed"),
    "wwi-finance": ("world war one finance", "ww1 financing", "liberty bonds"),
    "spanish-flu": ("1918 flu", "spanish influenza", "1918 pandemic"),
    "postwar-slump": ("1919 depression", "post war slump", "postwar deflation"),
    "weimar-hyperinflation": ("weimar", "german hyperinflation", "1923 hyperinflation"),
    "roaring-twenties": ("roaring twenties", "1920s boom", "credit boom 1920s"),
    "great-depression": (
        "great depression",
        "1929 crash",
        "1929",
        "stock market crash of 1929",
        "depression of the 1930s",
        "1930s depression",
        "wall street crash",
    ),
    "new-deal": ("new deal", "glass steagall", "fdic creation", "banking reform 1933"),
    "wwii-finance": ("world war two finance", "ww2 financing", "war bonds"),
    "bretton-woods": ("bretton woods", "1944 conference", "fixed exchange rate system"),
    "postwar-reconstruction": ("1946 recession", "postwar reconstruction", "conversion to peacetime"),
    "marshall-plan-boom": ("marshall plan", "postwar boom", "1950s expansion"),
    "golden-age": ("bretton woods golden age", "1960s growth", "postwar golden age"),
    "great-inflation": (
        "great inflation",
        "1970s inflation",
        "1970s stagflation",
        "seventies inflation",
        "inflation of the 1970s",
        "1970s inflation era",
    ),
    "nixon-shock": ("nixon shock", "gold window", "1971 dollar devaluation"),
    "oil-shock": (
        "oil shock",
        "1973 oil crisis",
        "opec embargo",
        "oil embargo",
        "energy crisis 1973",
        "oil price shock",
    ),
    "stagflation-1970s": ("stagflation", "1970s stagflation", "misery index era"),
    "volcker-shock": ("volcker shock", "volcker disinflation", "1980s disinflation", "paul volcker"),
    "latin-america-debt": ("latin american debt crisis", "1982 debt crisis", "lost decade"),
    "great-moderation": ("great moderation", "1980s 1990s stability"),
    "black-monday": ("black monday", "1987 crash", "october 1987"),
    "japan-bubble": (
        "japan bubble",
        "japanese bubble",
        "japan balance sheet recession",
        "lost decade japan",
        "nikkei bubble",
    ),
    "asian-crisis": ("asian financial crisis", "1997 asian crisis", "asian currency crisis", "tom yum"),
    "russia-ltcm": ("ltcm", "long term capital management", "russia default 1998", "ruble crisis"),
    "euro-launch": ("euro launch", "1999 market peak", "euro introduction"),
    "dot-com": ("dot com", "dotcom bubble", "dot-com crash", "2000 bubble", "tech bubble 2000"),
    "china-wto-boom": ("china wto", "chinas wto accession", "global savings glut"),
    "global-financial-crisis": (
        "2008 crisis",
        "2008 financial crisis",
        "global financial crisis",
        "gfc",
        "subprime mortgage crisis",
        "subprime crisis",
        "subprime",
        "mortgage crisis",
        "credit crisis",
        "credit crunch",
        "lehman brothers",
        "lehman",
        "2007 2009",
        "2007-2009",
        "financial crisis of 2008",
        "global crisis 2008",
        "banking collapse 2008",
        "mortgage backed securities",
        "securitization crisis",
        "wall street bailout",
        "tarp",
    ),
    "eurozone-debt": (
        "eurozone debt crisis",
        "euro crisis",
        "sovereign debt crisis europe",
        "greek debt crisis",
        "euro area crisis",
    ),
    "post-gfc-expansion": (
        "low rate expansion",
        "post crisis expansion",
        "quantitative easing era",
        "zero lower bound era",
        "2013 2019 expansion",
    ),
    "covid-crash": (
        "pandemic crash",
        "pandemic market crash",
        "covid crash",
        "covid 19 crash",
        "coronavirus market crash",
        "march 2020 crash",
        "pandemic shock",
        "covid recession",
    ),
    "reopening-boom": ("reopening boom", "supply chain bottlenecks", "2021 inflation"),
    "inflation-cycle": (
        "2022 inflation",
        "rate reset",
        "inflation and rate reset",
        "post pandemic inflation",
        "2022 2023 rate hikes",
    ),
    "banking-stress": (
        "2023 banking stress",
        "svb collapse",
        "silicon valley bank",
        "regional bank crisis 2023",
        "credit suisse collapse",
    ),
}

#: The year people actually use as the event's name. A year alone is a weak
#: signal, so it is only ever an alias for the event that defines it.
YEAR_ALIASES: dict[str, tuple[str, ...]] = {
    "great-depression": ("1929",),
    "black-monday": ("1987",),
    "asian-crisis": ("1997",),
    "dot-com": ("2000",),
    "global-financial-crisis": ("2008",),
    "covid-crash": ("2020",),
}

#: Concepts that identify a dossier's subject without naming the event.
CONCEPT_ALIASES: dict[str, tuple[str, ...]] = {
    "global-financial-crisis": (
        "housing credit",
        "leverage",
        "short term wholesale funding",
        "counterparty",
        "systemic contagion",
        "securitization",
        "securitisation",
        "shadow banking",
    ),
    "great-depression": ("bank failures", "gold standard", "deflationary spiral"),
    "great-inflation": ("wage price spiral", "accommodative policy", "supply shocks"),
}

#: What each dossier section is good at answering.
SECTION_ASPECTS: dict[str, frozenset[str]] = {
    "summary": frozenset({"cause", "what", "overview", "impact"}),
    "background": frozenset({"cause", "context", "what"}),
    "timeline": frozenset({"timeline", "what", "cause"}),
    "market_reaction": frozenset({"market", "impact", "timeline"}),
    "economic_impact": frozenset({"impact", "market", "what"}),
    "policy_response": frozenset({"policy", "response", "impact"}),
    "aftermath": frozenset({"impact", "aftermath", "compare"}),
    "sources": frozenset({"source", "method"}),
}

_ASPECT_PATTERNS: tuple[tuple[str, str], ...] = (
    (r"\b(caus|caused|why|lead to|led to|trigger|origin|root|driver|reason)", "cause"),
    (r"\b(compare|comparison|differ|similar|versus|vs\b|contrast)", "compare"),
    (r"\b(impact|effect|consequence|outcome|fallout|damage|cost)", "impact"),
    (r"\b(policy|response|government|central bank|bailout|stimulus|rescue|intervention)", "policy"),
    (r"\b(timeline|sequence|chronolog|how did it unfold|unfolded|spread|transmission)", "timeline"),
    (r"\b(market|equit|bond|yield|price|stock|volatil)", "market"),
    (r"\b(aftermath|legacy|lesson|recovery|watch|risk)", "aftermath"),
    (r"\b(source|methodology|evidence|data provenance)", "source"),
)

_KIND_PRIOR = {
    "historical_dossier": 1.20,
    "times_archive_year": 0.95,
    "times_story": 1.0,
    "methodology": 0.55,
    "source_registry": 0.40,
}

#: How the document-type prior shifts with what the question is after.
_INTENT_PRIOR: dict[str, dict[str, float]] = {
    "current": {
        "times_story": 1.6,
        "historical_dossier": 0.45,
        "times_archive_year": 0.20,
        "source_registry": 0.35,
    },
    "data": {
        "historical_dossier": 0.55,
        "times_story": 0.70,
        "times_archive_year": 0.30,
        "source_registry": 0.30,
    },
    "historical": {},
    "general": {},
}

#: Phrasings a keyword alias cannot capture. Each rule is explicit and
#: auditable rather than a hidden guess.
_QUERY_RULES: tuple[tuple[re.Pattern[str], str, float], ...] = (
    (
        re.compile(r"\bbank(?:ing|s)?\b[\w\s,]{0,40}\b(?:collaps|failed|failure|panic|runs?|meltdown)", re.I),
        "global-financial-crisis",
        14.0,
    ),
    (
        re.compile(r"\b(?:financial|credit)\s+system\b[\w\s,]{0,30}\b(?:collaps|meltdown|contagion|froze)", re.I),
        "global-financial-crisis",
        8.0,
    ),
    (
        re.compile(r"\b(?:banks?|lenders?)\s+(?:stopped|lost trust|distrust)", re.I),
        "global-financial-crisis",
        6.0,
    ),
    (
        re.compile(r"\b(?:hyperinflation|currency collapse)\b", re.I),
        "weimar-hyperinflation",
        6.0,
    ),
    (
        re.compile(r"\b(?:tulip|south sea|mississippi bubble)\b", re.I),
        "roaring-twenties",
        2.0,
    ),
)

_NUMBER_YEAR = re.compile(r"\b(1[89]\d{2}|20\d{2})\b")


def clean_text(value: Any, limit: int = 4000) -> str:
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", " ", str(value or ""))
    text = re.sub(r"<[^>]{1,200}>", " ", text)
    return re.sub(r"\s+", " ", text).strip()[:limit]


def tokenize(text: str) -> list[str]:
    return [
        token
        for token in re.findall(r"[a-z0-9]+", (text or "").lower())
        if len(token) >= 3 and token not in _STOP
    ]


def token_set(text: str) -> set[str]:
    return set(tokenize(text))


def years_in(text: str) -> set[int]:
    return {int(value) for value in _NUMBER_YEAR.findall(text or "")}


def aspects_in(question: str) -> set[str]:
    found: set[str] = set()
    lowered = (question or "").lower()
    for pattern, aspect in _ASPECT_PATTERNS:
        if re.search(pattern, lowered):
            found.add(aspect)
    return found or {"what", "overview"}


@dataclass(frozen=True)
class Chunk:
    heading: str
    text: str
    tokens: tuple[str, ...]
    length: int


@dataclass
class Document:
    doc_id: str
    kind: str
    title: str
    url: str
    publisher: str = "OTRA"
    published: str | None = None
    period: tuple[str, str] | None = None
    entities: tuple[str, ...] = ()
    aliases: tuple[str, ...] = ()
    source_names: tuple[str, ...] = ()
    facts: dict[str, Any] = field(default_factory=dict)
    chunks: tuple[Chunk, ...] = ()

    @property
    def year(self) -> int | None:
        if self.period and self.period[0][:4].isdigit():
            return int(self.period[0][:4])
        if self.published and self.published[:4].isdigit():
            return int(self.published[:4])
        return None


@dataclass(frozen=True)
class Hit:
    document: Document
    chunk: Chunk
    score: float
    matched: tuple[str, ...]
    aspects: tuple[str, ...]
    #: Why this document matched: an explicit alias, its title, or only its
    #: body text. A body-only match is a weak signal and must not, on its own,
    #: make the Brain believe OTRA has an answer.
    basis: str = "body"


def _chunk(heading: str, text: str) -> Chunk | None:
    body = clean_text(text, 2400)
    if len(body) < 24:
        return None
    tokens = tuple(tokenize(body))
    if not tokens:
        return None
    return Chunk(heading=heading, text=body, tokens=tokens, length=len(tokens))


def _event_documents(payload: dict[str, Any]) -> list[Document]:
    documents: list[Document] = []
    for event in payload.get("events") or []:
        if not isinstance(event, dict):
            continue
        event_id = clean_text(event.get("id"), 80)
        title = clean_text(event.get("title"), 240)
        if not event_id or not title:
            continue
        start = clean_text(event.get("start"), 24) or None
        end = clean_text(event.get("end"), 24) or None
        chunks: list[Chunk] = []
        summary = clean_text(event.get("summary"), 900)
        if summary:
            parts = [summary]
            background = clean_text(event.get("background"), 1400)
            if background:
                parts.append(background)
            chunks.append(
                Chunk(
                    heading="summary",
                    text=" ".join(parts),
                    tokens=tuple(tokenize(" ".join(parts))),
                    length=len(tokenize(" ".join(parts))),
                )
            )
        else:
            background = clean_text(event.get("background"), 1400)
            if background:
                chunk = _chunk("background", background)
                if chunk:
                    chunks.append(chunk)
        timeline_rows = []
        for item in event.get("timeline") or []:
            if not isinstance(item, dict):
                continue
            date = clean_text(item.get("date"), 24)
            label = clean_text(item.get("event"), 320)
            if label:
                timeline_rows.append(f"{date}: {label}" if date else label)
        for heading, key, limit in (
            ("timeline", " ".join(timeline_rows), 2000),
            ("market_reaction", event.get("marketReaction"), 1400),
            ("economic_impact", event.get("economicImpact"), 1400),
            ("policy_response", event.get("policyResponse"), 1400),
            ("aftermath", event.get("aftermath"), 1400),
        ):
            body = clean_text(key, limit)
            if body:
                chunk = _chunk(heading, body)
                if chunk:
                    chunks.append(chunk)
        source_names = tuple(
            clean_text(source.get("name"), 160)
            for source in event.get("sources") or []
            if isinstance(source, dict) and source.get("name")
        )
        facts = {
            "event_type": clean_text(event.get("type"), 40),
            "severity": clean_text(event.get("severity"), 30),
            "region": clean_text(event.get("region"), 40),
            "start": start,
            "end": end,
            "related_series": [str(item) for item in event.get("relatedSeries") or []][:8],
            "related_events": [str(item) for item in event.get("relatedEvents") or []][:8],
            "sources": [
                {
                    "name": clean_text(source.get("name"), 160),
                    "url": clean_text(source.get("url"), 300),
                }
                for source in event.get("sources") or []
                if isinstance(source, dict)
            ][:6],
        }
        aliases = (
            YEAR_ALIASES.get(event_id, ())
            + EVENT_ALIASES.get(event_id, ())
            + CONCEPT_ALIASES.get(event_id, ())
        )
        documents.append(
            Document(
                doc_id=f"dossier:{event_id}",
                kind="historical_dossier",
                title=title,
                url=f"/history/{event_id}",
                published=start,
                period=(start, end) if start and end else None,
                entities=(title, f"{start[:4]}-{end[:4]}" if start and end else ""),
                aliases=aliases,
                source_names=source_names,
                facts=facts,
                chunks=tuple(chunks),
            )
        )
    return documents


def _times_documents(payload: dict[str, Any]) -> list[Document]:
    documents: list[Document] = []
    for year in payload.get("years") or []:
        if not isinstance(year, dict):
            continue
        number = year.get("year")
        if not isinstance(number, int):
            continue
        title = clean_text(year.get("headline"), 240) or f"The OTRA Times archive, {number}"
        parts = [clean_text(year.get("overview"), 2400)]
        for section in year.get("sections") or []:
            if not isinstance(section, dict):
                continue
            heading = clean_text(section.get("title"), 120)
            paragraphs = " ".join(
                clean_text(item, 900) for item in section.get("paragraphs") or []
            )
            if paragraphs:
                parts.append(f"{heading}: {paragraphs}" if heading else paragraphs)
        body = " ".join(part for part in parts if part)
        chunk = _chunk("archive", body or title)
        if not chunk:
            continue
        documents.append(
            Document(
                doc_id=f"times-year:{number}",
                kind="times_archive_year",
                title=f"OTRA Times archive — {title}",
                url=f"/times/archive/{number}",
                published=f"{number}-01-01",
                period=(f"{number}-01-01", f"{number}-12-31"),
                entities=(title, str(number)),
                source_names=("The OTRA Times archive",),
                facts={"year": number, "coverage": clean_text(year.get("coverage"), 40)},
                chunks=(chunk,),
            )
        )
    return documents


def _story_documents(payload: dict[str, Any]) -> list[Document]:
    documents: list[Document] = []
    for story in payload.get("stories") or []:
        if not isinstance(story, dict):
            continue
        slug = clean_text(story.get("slug"), 120)
        headline = clean_text(story.get("headline"), 240)
        if not slug or not headline:
            continue
        body = " ".join(
            clean_text(part, 1600)
            for part in (
                story.get("deck"),
                story.get("summary"),
                story.get("whatHappened"),
                story.get("whyItMatters"),
                story.get("context"),
                " ".join(clean_text(item, 700) for item in story.get("paragraphs") or []),
            )
            if part
        )
        chunk = _chunk("story", body or headline)
        if not chunk:
            continue
        published = clean_text(story.get("publishedAt"), 40) or None
        documents.append(
            Document(
                doc_id=f"times-story:{slug}",
                kind="times_story",
                title=headline,
                url=f"/times/story/{slug}",
                published=published,
                entities=(clean_text(story.get("sectionTitle"), 80),),
                source_names=tuple(
                    clean_text(source.get("name"), 120)
                    for source in story.get("sources") or []
                    if isinstance(source, dict) and source.get("name")
                ),
                facts={"section": clean_text(story.get("sectionTitle"), 80)},
                chunks=(chunk,),
            )
        )
    return documents


def _source_documents(payload: dict[str, Any]) -> list[Document]:
    documents: list[Document] = []
    for source in payload.get("sources") or []:
        if not isinstance(source, dict):
            continue
        source_id = clean_text(source.get("id"), 80)
        name = clean_text(source.get("name"), 200)
        if not source_id or not name:
            continue
        body = " ".join(
            part
            for part in (
                name,
                clean_text(source.get("publisher"), 200),
                clean_text(source.get("description"), 700),
                clean_text(source.get("methodology"), 700),
                clean_text(source.get("notes"), 500),
            )
            if part
        )
        chunk = _chunk("methodology", body)
        if not chunk:
            continue
        documents.append(
            Document(
                doc_id=f"source:{source_id}",
                kind="source_registry",
                title=f"Source and methodology — {name}",
                url=f"/sources#{source_id}",
                publisher=clean_text(source.get("publisher"), 200) or "OTRA",
                entities=(name,),
                source_names=(name,),
                chunks=(chunk,),
            )
        )
    return documents


def _read_json(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


class KnowledgeIndex:
    """Chunk-level index over OTRA's own material, refreshed on file change."""

    def __init__(self, *, history: Path = HISTORY_CONFIG) -> None:
        self.history_path = history
        self._lock = threading.Lock()
        self._stamp: tuple[Any, ...] | None = None
        self._documents: list[Document] = []
        self._df: dict[str, int] = {}
        self._avg_length: float = 1.0
        self._chunk_count: int = 0

    # --- building -------------------------------------------------------
    def _sources(self) -> list[tuple[Path, str]]:
        return [
            (self.history_path, "history"),
            (SOURCE_CONFIG, "sources"),
            (TIMES_DIR / "history.json", "times_years"),
            (TIMES_DIR / "latest.json", "times_stories"),
        ]

    def _signature(self) -> tuple[Any, ...]:
        signature: list[Any] = []
        for path, _kind in self._sources():
            try:
                stat = path.stat()
            except OSError:
                signature.append((str(path), None, None))
                continue
            signature.append((str(path), stat.st_mtime_ns, stat.st_size))
        return tuple(signature)

    def ensure_loaded(self) -> None:
        signature = self._signature()
        if signature == self._stamp:
            return
        with self._lock:
            if signature == self._stamp:
                return
            documents: list[Document] = []
            for path, kind in self._sources():
                payload = _read_json(path)
                if not payload:
                    continue
                if kind == "history":
                    documents.extend(_event_documents(payload))
                elif kind == "sources":
                    documents.extend(_source_documents(payload))
                elif kind == "times_years":
                    documents.extend(_times_documents(payload))
                elif kind == "times_stories":
                    documents.extend(_story_documents(payload))
            # Stable identifiers, no duplicate records.
            deduped: dict[str, Document] = {}
            for document in documents:
                existing = deduped.get(document.doc_id)
                if existing is None or len(document.chunks) > len(existing.chunks):
                    deduped[document.doc_id] = document
            self._documents = [deduped[key] for key in sorted(deduped)]
            self._stamp = signature
            self._reindex()

    def _reindex(self) -> None:
        df: dict[str, int] = {}
        total = 0
        chunks = 0
        for document in self._documents:
            for chunk in document.chunks:
                chunks += 1
                total += chunk.length
                # Document frequency is per chunk, which is the unit BM25 scores.
                for token in set(chunk.tokens):
                    df[token] = df.get(token, 0) + 1
        self._df = df
        self._chunk_count = chunks
        self._avg_length = (total / chunks) if chunks else 1.0

    # --- inspection -----------------------------------------------------
    @property
    def documents(self) -> list[Document]:
        self.ensure_loaded()
        return list(self._documents)

    def document(self, doc_id: str) -> Document | None:
        self.ensure_loaded()
        for document in self._documents:
            if document.doc_id == doc_id:
                return document
        return None

    def stats(self) -> dict[str, Any]:
        self.ensure_loaded()
        by_kind: dict[str, int] = {}
        for document in self._documents:
            by_kind[document.kind] = by_kind.get(document.kind, 0) + 1
        return {
            "documents": len(self._documents),
            "chunks": self._chunk_count,
            "vocabulary": len(self._df),
            "byKind": by_kind,
        }

    # --- retrieval ------------------------------------------------------
    def _idf(self, token: str) -> float:
        df = self._df.get(token, 0)
        if not df:
            return 0.0
        return math.log(1.0 + (self._chunk_count - df + 0.5) / (df + 0.5))

    def _bm25(self, chunk: Chunk, query_tokens: list[str]) -> tuple[float, list[str]]:
        if not chunk.tokens:
            return 0.0, []
        counts: dict[str, int] = {}
        for token in chunk.tokens:
            counts[token] = counts.get(token, 0) + 1
        k1, b = 1.4, 0.72
        score = 0.0
        matched: list[str] = []
        for token in query_tokens:
            tf = counts.get(token, 0)
            if not tf:
                continue
            idf = self._idf(token)
            if idf <= 0:
                continue
            norm = 1.0 - b + b * (chunk.length / max(1.0, self._avg_length))
            score += idf * (tf * (k1 + 1.0)) / (tf + k1 * norm)
            matched.append(token)
        return score, matched

    @staticmethod
    def _alias_score(document: Document, lowered: str, tokens: set[str]) -> tuple[float, list[str]]:
        score = 0.0
        matched: list[str] = []
        for alias in document.aliases:
            phrase = alias.lower()
            if not phrase:
                continue
            if " " in phrase:
                if phrase in lowered:
                    weight = 9.0 if len(phrase) >= 8 else 7.0
                    score += weight
                    matched.append(alias)
            else:
                if phrase in tokens:
                    score += 5.0
                    matched.append(alias)
        return score, matched

    @staticmethod
    def _year_score(document: Document, question_years: set[int], topical: float) -> float:
        """A shared year amplifies a topical hit; it never creates one."""
        if topical <= 0 or not question_years:
            return 0.0
        if document.period:
            try:
                start = int(document.period[0][:4])
                end = int(document.period[1][:4])
            except (ValueError, TypeError):
                return 0.0
            for year in question_years:
                if start <= year <= end:
                    return 2.2
                if abs(year - start) <= 1 or abs(year - end) <= 1:
                    return 1.1
        elif document.year and document.year in question_years:
            return 1.4
        return 0.0

    def search(
        self,
        question: str,
        *,
        limit: int = 6,
        per_document: int = 1,
        extra_terms: Iterable[str] = (),
        intent: str = "general",
    ) -> list[Hit]:
        self.ensure_loaded()
        lowered = (question or "").lower()
        query_tokens = tokenize(f"{question} {' '.join(extra_terms)}")
        if not query_tokens and not lowered.strip():
            return []
        tokens = set(query_tokens)
        wanted_years = years_in(question)
        aspects = aspects_in(question)
        intent_prior = _INTENT_PRIOR.get(intent, {})
        rule_boosts: dict[str, float] = {}
        for pattern, event_id, weight in _QUERY_RULES:
            if pattern.search(question or ""):
                rule_boosts[f"dossier:{event_id}"] = max(
                    rule_boosts.get(f"dossier:{event_id}", 0.0), weight
                )

        scored: list[Hit] = []
        for document in self._documents:
            title_tokens = token_set(document.title)
            title_overlap = len(title_tokens & tokens)
            alias_score, alias_matched = self._alias_score(document, lowered, tokens)
            alias_score += rule_boosts.get(document.doc_id, 0.0)
            best: Hit | None = None
            for chunk in document.chunks:
                lexical, matched = self._bm25(chunk, query_tokens)
                if lexical <= 0 and alias_score <= 0:
                    continue
                # One incidental shared word is not evidence. A document must
                # bring an alias, a title word or at least two content words.
                if (
                    alias_score <= 0
                    and title_overlap == 0
                    and len(set(matched)) < 2
                ):
                    continue
                score = lexical
                score += 1.35 * len(title_tokens & set(chunk.tokens) & tokens)
                score += 0.9 * title_overlap
                if title_overlap >= 2:
                    score += 1.0
                score += alias_score
                topical = lexical + alias_score + title_overlap
                score += self._year_score(document, wanted_years, topical)
                score *= _KIND_PRIOR.get(document.kind, 0.7)
                score *= intent_prior.get(document.kind, 1.0)
                section_aspects = SECTION_ASPECTS.get(chunk.heading, frozenset())
                if section_aspects & aspects:
                    score *= 1.25
                # A record about what happened *after* the event should not
                # answer a question about the event's causes.
                if "cause" in aspects and "after" in document.title.lower() and "compare" not in aspects:
                    score *= 0.55
                if score <= 0:
                    continue
                basis = (
                    "alias"
                    if alias_score > 0
                    else ("title" if title_overlap > 0 else "body")
                )
                hit = Hit(
                    document=document,
                    chunk=chunk,
                    score=score,
                    matched=tuple(dict.fromkeys([*alias_matched, *matched])),
                    aspects=tuple(sorted(section_aspects & aspects)),
                    basis=basis,
                )
                if best is None or hit.score > best.score:
                    best = hit
            if best is not None:
                scored.append(best)
                if per_document > 1:
                    scored.extend(self._siblings(best, query_tokens, aspects, per_document))

        scored.sort(key=lambda hit: (-hit.score, hit.document.doc_id, hit.chunk.heading))
        unique: list[Hit] = []
        seen: dict[str, int] = {}
        for hit in scored:
            count = seen.get(hit.document.doc_id, 0)
            if count >= per_document:
                continue
            seen[hit.document.doc_id] = count + 1
            unique.append(hit)
            if len(unique) >= limit:
                break
        return unique

    def _siblings(
        self, best: Hit, query_tokens: list[str], aspects: set[str], per_document: int
    ) -> list[Hit]:
        rows: list[Hit] = []
        for chunk in best.document.chunks:
            if chunk is best.chunk:
                continue
            lexical, matched = self._bm25(chunk, query_tokens)
            if lexical <= 0:
                continue
            section_aspects = SECTION_ASPECTS.get(chunk.heading, frozenset())
            if not (section_aspects & aspects):
                continue
            rows.append(
                Hit(
                    document=best.document,
                    chunk=chunk,
                    score=best.score * 0.55 + lexical,
                    matched=tuple(matched),
                    aspects=tuple(sorted(section_aspects & aspects)),
                    basis=best.basis,
                )
            )
        rows.sort(key=lambda hit: -hit.score)
        return rows[: max(0, per_document - 1)]

    # --- convenience ----------------------------------------------------
    def best_event(self, question: str) -> Document | None:
        for hit in self.search(question, limit=4):
            if hit.document.kind == "historical_dossier":
                return hit.document
        return None

    def known_entities(self, question: str, limit: int = 6) -> list[str]:
        """Canonical event titles and years named (or implied) by a question."""
        found: list[str] = []
        lowered = (question or "").lower()
        tokens = token_set(question)
        for document in self.documents:
            if document.kind != "historical_dossier":
                continue
            if any(
                (alias.lower() in lowered) if " " in alias else (alias.lower() in tokens)
                for alias in document.aliases
            ):
                found.append(document.title)
            if len(found) >= limit:
                break
        return found
