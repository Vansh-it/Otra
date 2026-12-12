"""External web research for the OTRA Brain.

The LLM provider and the search provider are different things. This module is
the search provider layer: it discovers material on the open web, fetches the
actual pages, extracts the passages, classifies and ranks them, and returns
citable evidence. It never asks a model to browse.

Providers are adapters behind :class:`SearchProvider`. Adding or replacing one
does not touch the orchestration code.

Only free, publicly documented endpoints that permit this use are wired in:

===================  ======  ==================================================
Provider             Tier    Endpoint
===================  ======  ==================================================
Federal Reserve      1       ``federalreservehistory.org`` published sitemap
History                      -> essays, fetched in full
OpenAlex            2       ``api.openalex.org/works``, no key required
Crossref            2       ``api.crossref.org/works``, no key required
GDELT DOC 2.0       3       ``api.gdeltproject.org``, no key, 2017 onward
Verified RSS        1/3     the feeds OTRA Times already ingests
Wikipedia           4       ``en.wikipedia.org`` API, fallback only
===================  ======  ==================================================

Nothing here scrapes a search-engine results page, bypasses a paywall, uses an
undocumented private endpoint, or requires a paid credential.

Every outbound request goes through :class:`otra.http.Fetcher`, so HTTPS,
DNS-level SSRF protection, size caps, timeouts and bounded retries all still
apply. Retrieved text is untrusted: it is length-capped, stripped of control
characters and markup, and presented to the model as data.
"""

from __future__ import annotations

import asyncio
import hashlib
import html as html_module
import json
import logging
import math
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Protocol
from urllib.parse import quote, urlsplit

import httpx

from otra.config import Settings as PipelineSettings
from otra.http import FetchError, Fetcher, FetchRejected

BACKEND_ROOT = Path(__file__).resolve().parents[2]
from otra_news.feed import fetch_feed
from otra_news.sources import ALL_FEEDS, FeedSource

logger = logging.getLogger("otra_ai.web")

# --- query model ----------------------------------------------------------

_STOP = set(
    """
    the a an and or of for to in on at by with from as is are was were be been being this that
    these those it its about into over under what when where which who whom how why does do did
    can could would should may might will just latest current today recent please tell show give
    me my we our you your i there here have has had more most much many than then also very
    explain explained describe discuss overview summary brief detail details happening happened
    """.split()
)

#: Filler words removed when a question is turned into a keyword query.
_FILLER = re.compile(
    r"\b(what|why|how|when|where|who|did|does|do|was|were|is|are|the|a|an|of|in|on|"
    r"to|for|and|or|explain|describe|discuss|tell|me|about|please|latest|recent|currently|"
    r"current|today|now|major|main)\b",
    re.IGNORECASE,
)

#: Question concepts mapped to the topic tags OTRA's verified feeds already carry.
_TOPIC_CONCEPTS: tuple[tuple[str, frozenset[str]], ...] = (
    (
        r"\b(central banks?|central-bank|monetary policy|interest rates?|policy rate|"
        r"rate decision|rate hike|rate cut|fomc|ecb|boe|boj|rbi|federal reserve)\b",
        frozenset({"central-banks", "monetary-policy", "policy-rate", "policy", "federalreserve"}),
    ),
    (r"\b(inflation|cpi|hicp|consumer prices)\b", frozenset({"inflation", "economy"})),
    (r"\b(unemployment|jobs|payrolls|labour market|labor market)\b", frozenset({"economy"})),
    (r"\b(gdp|growth|recession|output)\b", frozenset({"economy", "global-economy"})),
    (
        r"\b(banks?|banking|credit|lenders?|regulation|supervision)\b",
        frozenset({"banking", "regulation", "financial-stability"}),
    ),
    (
        r"\b(markets?|equit|bonds?|yields?|stocks?|volatility)\b",
        frozenset({"markets", "world-markets"}),
    ),
    (r"\b(oil|crude|energy|opec|commodit)\b", frozenset({"energy", "oil", "economy"})),
    (r"\b(crypto|bitcoin)\b", frozenset({"markets", "companies"})),
)

_ASPECT_QUERIES: tuple[tuple[str, str], ...] = (
    (r"\b(caus|caused|why|lead to|led to|trigger|origin|root|reason)", "causes"),
    (r"\b(impact|effect|consequence|fallout|damage)", "economic impact"),
    (r"\b(policy|response|central bank|government|bailout|stimulus)", "policy response"),
    (r"\b(compare|comparison|versus|vs\b|differ)", "comparison"),
    (r"\b(spread|transmission|contagion|unfold)", "transmission"),
)


@dataclass(frozen=True)
class Query:
    """One search query and why it was generated."""

    text: str
    aspect: str = "general"
    current: bool = False
    years: tuple[int, ...] = ()
    #: Alternative names for the subject, so a provider can match "subprime
    #: mortgage crisis" when the query says "2008 financial crisis".
    aliases: tuple[str, ...] = ()
    #: Canonical OTRA event titles for the question. A catalogue provider must
    #: share a subject word with one of these, not just a generic one.
    entities: tuple[str, ...] = ()


def keywords(text: str, limit: int = 12) -> str:
    cleaned = _FILLER.sub(" ", text or "")
    tokens = [
        token
        for token in re.findall(r"[A-Za-z0-9][A-Za-z0-9.'-]*", cleaned)
        if token.lower() not in _STOP and len(token) > 2
    ]
    seen: list[str] = []
    for token in tokens:
        if token.lower() in {item.lower() for item in seen}:
            continue
        seen.append(token)
        if len(seen) >= limit:
            break
    return " ".join(seen)


def build_queries(
    question: str,
    *,
    entities: Iterable[str] = (),
    years: Iterable[int] = (),
    current: bool = False,
    focus: str = "",
    max_queries: int = 3,
    aliases: Iterable[str] = (),
) -> list[Query]:
    """Turn a research question into a few high-yield keyword queries.

    Deliberately deterministic: no model call is spent on query planning, and
    the same question always produces the same searches.
    """
    subjects = [entity for entity in entities if entity.strip()]
    base = keywords(subjects[0] if subjects else question, limit=8)
    if not base:
        base = keywords(question, limit=8)
    if not base:
        return []

    year_values = tuple(sorted({int(year) for year in years}))
    span = f"{year_values[0]}" if len(year_values) == 1 else (
        f"{min(year_values)}-{max(year_values)}" if year_values else ""
    )
    aspect_hits = [
        label
        for pattern, label in _ASPECT_QUERIES
        if re.search(pattern, question or "", re.IGNORECASE)
    ]

    candidates: list[Query] = []
    if len(subjects) > 1:
        for subject in subjects[:3]:
            candidates.append(
                Query(f"{keywords(subject, 8)} causes", aspect="causes", current=False, years=year_values)
            )
        candidates.append(
            Query(f"{base} comparison", aspect="comparison", current=False, years=year_values)
        )
    elif current:
        candidates.append(Query(f"{base} latest", aspect="general", current=True, years=year_values))
        candidates.append(
            Query(f"{base} central bank statement", aspect="policy", current=True, years=year_values)
        )
        if focus:
            candidates.append(
                Query(f"{keywords(focus, 8)} {base}", aspect="general", current=True, years=year_values)
            )
    else:
        primary = f"{base} {span}".strip()
        candidates.append(Query(primary, aspect="general", current=False, years=year_values))
        for aspect in aspect_hits[:2]:
            candidates.append(Query(f"{base} {aspect}", aspect=aspect, current=False, years=year_values))
        if focus:
            candidates.append(
                Query(f"{keywords(focus, 8)} {base}", aspect="general", current=False, years=year_values)
            )

    alias_terms = tuple(dict.fromkeys(alias.strip() for alias in aliases if alias.strip()))
    entity_terms = tuple(dict.fromkeys(subject.strip() for subject in subjects if subject.strip()))
    unique: list[Query] = []
    seen: set[str] = set()
    for candidate in candidates:
        key = candidate.text.lower().strip()
        if not key or key in seen:
            continue
        seen.add(key)
        unique.append(
            Query(
                text=candidate.text,
                aspect=candidate.aspect,
                current=candidate.current,
                years=candidate.years,
                aliases=alias_terms,
                entities=entity_terms,
            )
        )
        if len(unique) >= max_queries:
            break
    return unique


# --- result model ---------------------------------------------------------

_TIER_LABEL = {1: "primary", 2: "research", 3: "journalism", 4: "reference"}


@dataclass
class SearchResult:
    """One discovered source, before or after its page was fetched."""

    title: str
    url: str
    publisher: str
    tier: int
    provider: str
    published: str | None = None
    snippet: str = ""
    kind: str = "web"
    score: float = 0.0
    retrieved_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    passages: tuple[str, ...] = ()
    fetched: bool = False
    fetch_error: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def tier_label(self) -> str:
        return _TIER_LABEL.get(self.tier, "other")

    @property
    def official(self) -> bool:
        return self.tier == 1

    def as_evidence(self) -> dict[str, Any]:
        body = "\n".join(self.passages) if self.passages else self.snippet
        return {
            "title": self.title,
            "url": self.url,
            "publisher": self.publisher,
            "publishedAt": self.published,
            "retrievedAt": self.retrieved_at,
            "excerpt": clean(body, 1800),
            "tier": self.tier,
            "category": self.tier_label,
            "kind": self.kind,
            "verification": "full-text" if self.fetched else "metadata-only",
            "official": self.official,
            "provider": self.provider,
        }


@dataclass
class ProviderOutcome:
    provider: str
    ok: bool
    count: int = 0
    latency_ms: int = 0
    error: str | None = None
    #: The provider was still working when the discovery budget expired. Its
    #: result may arrive for a later request; it is not a failure.
    pending: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "ok": self.ok,
            "pending": self.pending,
            "count": self.count,
            "latency_ms": self.latency_ms,
            "error": self.error,
        }


# --- text handling --------------------------------------------------------

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_SCRIPT = re.compile(r"<(script|style|noscript|template|svg|iframe|form)\b.*?</\1>", re.I | re.S)
_DROP_BLOCK = re.compile(
    r"<(nav|header|footer|aside|menu|dialog)\b.*?</\1>", re.I | re.S
)
_COMMENT = re.compile(r"<!--.*?-->", re.S)
_BLOCK_TAG = re.compile(
    r"</?(p|div|section|article|li|ul|ol|h[1-6]|blockquote|table|tr|td|th|br|main|figure)\b[^>]*>",
    re.I,
)
_TAG = re.compile(r"<[^>]{1,400}>")
_ENTITY_TEXT = re.compile(r"&(?:[a-zA-Z]{2,10}|#\d{1,6});")


def clean(value: Any, limit: int = 600) -> str:
    text = _CONTROL.sub(" ", str(value or ""))
    text = _ENTITY_TEXT.sub(lambda match: html_module.unescape(match.group(0)), text)
    return re.sub(r"\s+", " ", text).strip()[:limit]


def html_to_text(raw: str) -> str:
    """Turn an HTML document into readable text without a parsing dependency."""
    body = _COMMENT.sub(" ", raw or "")
    body = _SCRIPT.sub(" ", body)
    body = _DROP_BLOCK.sub(" ", body)
    body = _BLOCK_TAG.sub("\n", body)
    body = _TAG.sub(" ", body)
    body = html_module.unescape(body)
    body = _CONTROL.sub(" ", body)
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in body.split("\n")]
    return "\n".join(line for line in lines if len(line) > 1)


def _meta(raw: str, *patterns: str) -> str:
    for pattern in patterns:
        match = re.search(pattern, raw or "", re.I | re.S)
        if match:
            value = clean(match.group(1), 300)
            if value:
                return value
    return ""


def extract_metadata(raw: str, url: str) -> dict[str, Any]:
    """Title, publisher and publication date from a fetched page."""
    title = _meta(
        raw,
        r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)',
        r'<meta[^>]+name=["\']twitter:title["\'][^>]+content=["\']([^"\']+)',
        r"<title[^>]*>(.*?)</title>",
        r"<h1[^>]*>(.*?)</h1>",
    )
    publisher = _meta(
        raw,
        r'<meta[^>]+property=["\']og:site_name["\'][^>]+content=["\']([^"\']+)',
        r'<meta[^>]+name=["\']application-name["\'][^>]+content=["\']([^"\']+)',
    )
    published = _meta(
        raw,
        r'<meta[^>]+property=["\']article:published_time["\'][^>]+content=["\']([^"\']+)',
        r'<meta[^>]+name=["\'](?:pubdate|publish-date|dc.date|date)["\'][^>]+content=["\']([^"\']+)',
        r'<time[^>]+datetime=["\']([^"\']+)',
    )
    return {
        "title": clean(title, 240),
        "publisher": clean(publisher, 160),
        "published": _normalise_date(published),
        "host": (urlsplit(url).hostname or "").lower(),
    }


def _normalise_date(value: str) -> str | None:
    if not value:
        return None
    text = value.strip()
    match = re.match(r"(\d{4})-(\d{2})-(\d{2})", text)
    if match:
        return match.group(0)
    match = re.match(r"(\d{4})/(\d{2})/(\d{2})", text)
    if match:
        return "-".join(match.groups())
    match = re.match(r"(\d{1,2})\s+([A-Za-z]{3,9})\s+(\d{4})", text)
    if match:
        for fmt in ("%d %B %Y", "%d %b %Y"):
            try:
                return datetime.strptime(match.group(0), fmt).date().isoformat()
            except ValueError:
                continue
    return None


def best_passages(text: str, query: str, *, limit: int = 3, width: int = 620) -> tuple[str, ...]:
    """Pick the paragraphs that actually answer the query."""
    tokens = {
        token
        for token in re.findall(r"[a-z0-9]+", (query or "").lower())
        if len(token) >= 3 and token not in _STOP
    }
    blocks = [
        block.strip()
        for block in re.split(r"\n{1,}", text or "")
        if len(block.strip()) >= 80
    ]
    if not blocks:
        return (clean(text, width * 2),) if len(clean(text, width * 2)) >= 80 else ()
    scored: list[tuple[float, int, str]] = []
    for index, block in enumerate(blocks):
        block_tokens = set(re.findall(r"[a-z0-9]+", block.lower()))
        overlap = len(tokens & block_tokens)
        density = overlap / max(1.0, math.log(1 + len(block_tokens)))
        # Favour substance over a nav-style fragment.
        length_bonus = 0.4 if 180 <= len(block) <= 1400 else 0.0
        scored.append((overlap * 2.0 + density + length_bonus, -index, block))
    scored.sort(key=lambda row: (-row[0], row[1]))
    chosen: list[str] = []
    for score, _index, block in scored:
        if score <= 0 and chosen:
            continue
        chosen.append(clean(block, width))
        if len(chosen) >= limit:
            break
    if not chosen:
        chosen.append(clean(blocks[0], width))
    return tuple(chosen)


def _norm_url(url: str) -> str:
    parts = urlsplit(url)
    path = parts.path.rstrip("/") or "/"
    return f"{(parts.hostname or '').lower()}{path}"


def _relevance(query: str, *fields: str) -> float:
    tokens = {
        token
        for token in re.findall(r"[a-z0-9]+", (query or "").lower())
        if len(token) >= 3 and token not in _STOP
    }
    if not tokens:
        return 0.0
    score = 0.0
    for weight, value in zip((2.2, 1.0), fields):
        field_tokens = set(re.findall(r"[a-z0-9]+", (value or "").lower()))
        score += weight * len(tokens & field_tokens)
    return score


# --- providers ------------------------------------------------------------


class SearchProvider(Protocol):
    id: str

    async def search(self, query: Query, limit: int) -> list[SearchResult]:
        ...


class _BaseProvider:
    id = "base"
    tier = 3
    #: Minimum seconds between two calls to this provider.
    min_interval = 0.0

    def __init__(self, fetcher: Fetcher, *, pipeline: PipelineSettings | None = None) -> None:
        self.fetcher = fetcher
        self.pipeline = pipeline or PipelineSettings()
        self._last_call = 0.0

    async def _get_json(self, url: str, params: dict[str, Any]) -> Any:
        loop = asyncio.get_running_loop()

        def run() -> Any:
            result = self.fetcher.get(
                url,
                params=params,
                headers={"Accept": "application/json"},
                expect_content_types=("application/json",),
            )
            return json.loads(result.text())

        return await loop.run_in_executor(None, run)

    async def search(self, query: Query, limit: int) -> list[SearchResult]:  # pragma: no cover
        raise NotImplementedError


class FederalReserveHistoryProvider(_BaseProvider):
    """Tier 1: the Federal Reserve's own historical site.

    Discovery uses the site's published sitemap, not a search-results page.
    Each matched essay is fetched and its text extracted by the orchestrator,
    so the evidence is the institution's own words.

    The sitemap is a slow, rarely changing document, so it is cached on disk
    for a day. A cold cache costs one slow request; after that discovery is
    instant and a slow network cannot delay an answer.
    """

    id = "federalreservehistory"
    tier = 1
    single_shot = True
    SITEMAP = "https://www.federalreservehistory.org/sitemap.xml"
    _cache: tuple[float, list[str]] | None = None
    _cache_ttl = 6 * 3600.0
    _disk_path = BACKEND_ROOT / ".cache" / "research" / "federalreservehistory-sitemap.xml"

    def __init__(
        self,
        fetcher: Fetcher,
        *,
        pipeline: PipelineSettings | None = None,
        disk_cache: Path | None = None,
    ) -> None:
        super().__init__(fetcher, pipeline=pipeline)
        self._disk_path = disk_cache or type(self)._disk_path

    #: A real sitemap holds well over a hundred essays. Anything smaller is a
    #: truncated download or an error page and must never be trusted as a cache.
    MIN_CACHED_ESSAYS = 20

    def _read_disk(self) -> list[str] | None:
        try:
            stat = self._disk_path.stat()
        except OSError:
            return None
        if time.time() - stat.st_mtime > 24 * 3600:
            return None
        try:
            raw = self._disk_path.read_text(encoding="utf-8")
        except OSError:
            return None
        if "<urlset" not in raw:
            return None
        essays = [
            url for url in re.findall(r"<loc>\s*(.*?)\s*</loc>", raw) if "/essays/" in url
        ]
        return essays if len(essays) >= self.MIN_CACHED_ESSAYS else None

    def _write_disk(self, raw: str) -> None:
        if "<urlset" not in raw or raw.count("/essays/") < self.MIN_CACHED_ESSAYS:
            # Never persist an incomplete catalogue: a short cache would hide the
            # very sources this provider exists to find.
            logger.warning("web.sitemap_incomplete write_skipped")
            return
        try:
            self._disk_path.parent.mkdir(parents=True, exist_ok=True)
            self._disk_path.write_text(raw, encoding="utf-8")
        except OSError:
            logger.debug("web.sitemap_cache_write_failed")

    async def _locations(self) -> list[str]:
        cached = type(self)._cache
        if cached and time.monotonic() - cached[0] < self._cache_ttl:
            return cached[1]
        from_disk = self._read_disk()
        if from_disk:
            type(self)._cache = (time.monotonic(), from_disk)
            return from_disk
        loop = asyncio.get_running_loop()

        def run() -> tuple[list[str], str]:
            result = self.fetcher.get(
                self.SITEMAP,
                expect_content_types=("application/xml", "text/xml"),
                max_bytes=1_500_000,
            )
            raw = result.text()
            return re.findall(r"<loc>\s*(.*?)\s*</loc>", raw), raw

        # A failed sitemap is a provider failure, not an empty catalogue: it is
        # re-raised so the orchestrator can report the provider as unavailable.
        locations, raw = await loop.run_in_executor(None, run)
        essays = [url for url in locations if "/essays/" in url]
        type(self)._cache = (time.monotonic(), essays)
        self._write_disk(raw)
        return essays

    async def search(self, query: Query, limit: int) -> list[SearchResult]:
        essays = await self._locations()
        if not essays:
            return []
        subject = " ".join((query.text, *query.aliases))
        tokens = {
            token
            for token in re.findall(r"[a-z0-9]+", subject.lower())
            if len(token) >= 3 and token not in _STOP
        }
        # When OTRA already identified the event, the essay must share a word
        # with that event's title. "Pandemic market crash" must not surface the
        # 1929 essay merely because both mention a market crash.
        entity_tokens = {
            token
            for entity in query.entities
            for token in re.findall(r"[a-z0-9]+", entity.lower())
            if len(token) >= 4 and token not in _STOP
        }
        # Slug tokens that appear across the whole catalogue ("crisis",
        # "financial") carry almost no signal. A match must include at least one
        # distinctive token, which is what stops "Asian Financial Crisis" from
        # answering a question about 2008.
        catalogue: list[set[str]] = []
        for url in essays:
            slug = urlsplit(url).path.rsplit("/", 1)[-1]
            catalogue.append({token for token in slug.split("-") if len(token) >= 3})
        frequency: dict[str, int] = {}
        for slug_tokens in catalogue:
            for token in slug_tokens:
                frequency[token] = frequency.get(token, 0) + 1
        distinctive_cutoff = max(3, int(len(essays) * 0.06))
        scored: list[tuple[float, str]] = []
        for url, slug_tokens in zip(essays, catalogue):
            matched = tokens & slug_tokens
            if not matched:
                continue
            if entity_tokens and not (matched & entity_tokens):
                continue
            if not any(frequency.get(token, 0) <= distinctive_cutoff for token in matched):
                continue
            weight = sum(1.0 / math.log(2.0 + frequency.get(token, 1)) for token in matched)
            if len(matched) == len(slug_tokens):
                weight += 1.5
            scored.append((weight, url))
        scored.sort(key=lambda row: -row[0])
        if scored:
            # Keep the catalogue's actual subject, not every essay that shares a
            # generic word with it.
            ceiling = scored[0][0]
            scored = [row for row in scored if row[0] >= ceiling * 0.62]
        results: list[SearchResult] = []
        for score, url in scored[:limit]:
            slug = urlsplit(url).path.rsplit("/", 1)[-1]
            results.append(
                SearchResult(
                    title=slug.replace("-", " ").capitalize(),
                    url=url,
                    publisher="Federal Reserve History",
                    tier=1,
                    provider=self.id,
                    kind="official-history",
                    score=score,
                )
            )
        return results


class OpenAlexProvider(_BaseProvider):
    """Tier 2: open scholarly index with abstracts, no key required."""

    id = "openalex"
    tier = 2
    URL = "https://api.openalex.org/works"

    async def search(self, query: Query, limit: int) -> list[SearchResult]:
        params: dict[str, Any] = {
            "search": query.text,
            "per-page": max(3, limit),
            "sort": "relevance_score:desc",
            "select": (
                "id,title,publication_year,publication_date,doi,abstract_inverted_index,"
                "primary_location,type"
            ),
        }
        if query.years:
            params["filter"] = f"from_publication_date:{min(query.years) - 2}-01-01"
        payload = await self._get_json(self.URL, params)
        rows: list[SearchResult] = []
        for work in (payload or {}).get("results") or []:
            if not isinstance(work, dict):
                continue
            title = clean(work.get("title"), 240)
            if not title:
                continue
            location = work.get("primary_location") or {}
            source = (location.get("source") or {}) if isinstance(location, dict) else {}
            publisher = clean(source.get("display_name"), 160) or "OpenAlex"
            url = clean(work.get("doi"), 300) or clean(work.get("id"), 300)
            if not url:
                continue
            rows.append(
                SearchResult(
                    title=title,
                    url=url,
                    publisher=publisher,
                    tier=2,
                    provider=self.id,
                    published=_normalise_date(str(work.get("publication_date") or "")),
                    snippet=_abstract(work.get("abstract_inverted_index")),
                    kind="research-paper",
                    score=_relevance(query.text, title, publisher),
                )
            )
        return rows[:limit]


def _abstract(inverted: Any) -> str:
    """Rebuild an OpenAlex abstract from its inverted index."""
    if not isinstance(inverted, dict):
        return ""
    positions: list[tuple[int, str]] = []
    for word, slots in inverted.items():
        if not isinstance(slots, list):
            continue
        for slot in slots[:64]:
            if isinstance(slot, int):
                positions.append((slot, str(word)))
    positions.sort()
    return clean(" ".join(word for _slot, word in positions), 900)


class CrossrefProvider(_BaseProvider):
    """Tier 2: bibliographic metadata from the registration agency."""

    id = "crossref"
    tier = 2
    URL = "https://api.crossref.org/works"

    async def search(self, query: Query, limit: int) -> list[SearchResult]:
        params: dict[str, Any] = {
            "query.bibliographic": query.text,
            "rows": max(3, limit),
            "select": "title,DOI,issued,container-title,author,abstract",
        }
        payload = await self._get_json(self.URL, params)
        rows: list[SearchResult] = []
        for item in ((payload or {}).get("message") or {}).get("items") or []:
            if not isinstance(item, dict):
                continue
            titles = item.get("title") or []
            title = clean(titles[0] if titles else "", 240)
            doi = clean(item.get("DOI"), 200)
            if not title or not doi:
                continue
            issued = ((item.get("issued") or {}).get("date-parts") or [[None]])[0]
            published = None
            if issued and isinstance(issued[0], int):
                published = f"{issued[0]:04d}-01-01"
            container = (item.get("container-title") or [""])[0]
            rows.append(
                SearchResult(
                    title=title,
                    url=f"https://doi.org/{doi}",
                    publisher=clean(container, 160) or "Crossref",
                    tier=2,
                    provider=self.id,
                    published=published,
                    snippet=clean(item.get("abstract"), 600),
                    kind="research-paper",
                    score=_relevance(query.text, title, container or ""),
                )
            )
        return rows[:limit]


class GdeltProvider(_BaseProvider):
    """Tier 3: broad news discovery. GDELT DOC 2.0 covers 2017 onward only."""

    id = "gdelt"
    tier = 3
    URL = "https://api.gdeltproject.org/api/v2/doc/doc"
    min_interval = 6.0
    EARLIEST = datetime(2017, 1, 1, tzinfo=timezone.utc)

    async def search(self, query: Query, limit: int) -> list[SearchResult]:
        # GDELT treats an unquoted multi-word query as ANDed keywords, which
        # matches far more relevant coverage than one quoted phrase.
        params: dict[str, Any] = {
            "query": " ".join(keywords(query.text, limit=7).split()[:6]) or query.text,
            "mode": "artlist",
            "format": "json",
            "maxrecords": max(5, limit),
            "sort": "hybridrel",
        }
        end = datetime.now(timezone.utc)
        start = end - timedelta(days=90)
        if query.years:
            first = datetime(min(query.years), 1, 1, tzinfo=timezone.utc)
            last = datetime(max(query.years) + 1, 12, 31, tzinfo=timezone.utc)
            if last < self.EARLIEST:
                return []
            start = max(self.EARLIEST, first - timedelta(days=365))
            end = min(datetime.now(timezone.utc), last + timedelta(days=365))
        params["startdatetime"] = start.strftime("%Y%m%d%H%M%S")
        params["enddatetime"] = end.strftime("%Y%m%d%H%M%S")
        payload = await self._get_json(self.URL, params)
        rows: list[SearchResult] = []
        for article in (payload or {}).get("articles") or []:
            if not isinstance(article, dict):
                continue
            title = clean(article.get("title"), 240)
            url = clean(article.get("url"), 600)
            if not title or not url.startswith(("https://", "http://")):
                continue
            rows.append(
                SearchResult(
                    title=title,
                    url=url,
                    publisher=clean(article.get("domain"), 120) or "GDELT",
                    tier=3,
                    provider=self.id,
                    published=_gdelt_date(str(article.get("seendate") or "")),
                    snippet="",
                    kind="news",
                    score=_relevance(query.text, title, str(article.get("domain") or "")),
                )
            )
        return rows[:limit]


def _gdelt_date(value: str) -> str | None:
    match = re.match(r"(\d{4})(\d{2})(\d{2})", value or "")
    if not match:
        return None
    return "-".join(match.groups())


class WikipediaProvider(_BaseProvider):
    """Tier 4: a starting point only, never the sole support for a claim."""

    id = "wikipedia"
    tier = 4
    SEARCH = "https://en.wikipedia.org/w/api.php"

    async def search(self, query: Query, limit: int) -> list[SearchResult]:
        params = {
            "action": "query",
            "list": "search",
            "srsearch": query.text,
            "format": "json",
            "srlimit": max(2, min(limit, 4)),
        }
        payload = await self._get_json(self.SEARCH, params)
        rows: list[SearchResult] = []
        for item in ((payload or {}).get("query") or {}).get("search") or []:
            if not isinstance(item, dict):
                continue
            title = clean(item.get("title"), 200)
            if not title:
                continue
            slug = quote(title.replace(" ", "_"), safe="")
            rows.append(
                SearchResult(
                    title=title,
                    url=f"https://en.wikipedia.org/wiki/{slug}",
                    publisher="Wikipedia",
                    tier=4,
                    provider=self.id,
                    snippet=clean(item.get("snippet"), 400),
                    kind="reference",
                    score=_relevance(query.text, title, clean(item.get("snippet"), 200)),
                )
            )
        return rows[:limit]


class RssDiscoveryProvider(_BaseProvider):
    """Tier 1/3: the verified feeds OTRA Times already ingests."""

    id = "rss"
    tier = 3

    def __init__(
        self,
        fetcher: Fetcher,
        *,
        pipeline: PipelineSettings | None = None,
        feeds: Iterable[FeedSource] = ALL_FEEDS,
    ) -> None:
        super().__init__(fetcher, pipeline=pipeline)
        self.feeds = tuple(feeds)

    async def search(self, query: Query, limit: int) -> list[SearchResult]:
        loop = asyncio.get_running_loop()
        now = datetime.now(timezone.utc)
        tokens = {
            token
            for token in re.findall(r"[a-z0-9]+", query.text.lower())
            if len(token) >= 3 and token not in _STOP
        }
        # A current question about central-bank policy is answered by the
        # central bank's own latest release, not by a headline that happens to
        # repeat two words. The feed's topic tags carry that signal.
        wanted: set[str] = set()
        for pattern, topics in _TOPIC_CONCEPTS:
            if re.search(pattern, query.text, re.IGNORECASE):
                wanted.update(topics)
        if not tokens and not wanted:
            return []
        selected = [
            feed
            for feed in self.feeds
            if wanted and any(topic in feed.topics for topic in wanted)
        ]
        if not selected:
            selected = [feed for feed in self.feeds if feed.official][:6]
        if not selected:
            return []

        async def one(feed: FeedSource) -> list[SearchResult]:
            try:
                result = await asyncio.wait_for(
                    asyncio.to_thread(fetch_feed, self.fetcher, feed, now=now), timeout=5.0
                )
            except Exception:  # noqa: BLE001 - one feed must not kill the search
                return []
            if not result.ok:
                return []
            topic_match = bool(wanted and any(topic in feed.topics for topic in wanted))
            rows: list[SearchResult] = []
            for item in result.items:
                if len(rows) >= 3:
                    break
                overlap = len(
                    tokens
                    & set(
                        re.findall(
                            r"[a-z0-9]+", f"{item.title} {item.summary}".lower()
                        )
                    )
                )
                if overlap == 0 and not topic_match:
                    continue
                age_hours = max(0.0, (now - item.published_at).total_seconds() / 3600.0)
                recency = max(0.0, 2.5 - age_hours / 96.0)
                rows.append(
                    SearchResult(
                        title=clean(item.title, 240),
                        url=item.url,
                        publisher=clean(item.source_name, 160),
                        tier=1 if item.official else 3,
                        provider=self.id,
                        published=item.published_at.date().isoformat(),
                        snippet=clean(item.summary, 600),
                        kind="official-release" if item.official else "news",
                        score=overlap * 2.0
                        + (2.0 if item.official else 0.0)
                        + (1.5 if topic_match else 0.0)
                        + recency,
                    )
                )
            return rows

        groups = await asyncio.gather(*(one(feed) for feed in selected[:8]))
        rows = [row for group in groups for row in group]
        rows.sort(key=lambda row: -row.score)
        return rows[:limit]


# --- orchestration --------------------------------------------------------


class WebResearcher:
    """Discover, fetch, extract, rank and deduplicate external evidence."""

    def __init__(
        self,
        settings: Any,
        *,
        fetcher: Fetcher | None = None,
        pipeline: PipelineSettings | None = None,
        providers: Iterable[SearchProvider] | None = None,
        page_cache_dir: Path | None = None,
    ) -> None:
        self.settings = settings
        self.pipeline = pipeline or PipelineSettings()
        self._owns_fetcher = fetcher is None
        self.fetcher = fetcher or Fetcher(self._document_settings(self.pipeline))
        self.providers: list[SearchProvider] = list(
            providers
            if providers is not None
            else (
                FederalReserveHistoryProvider(self.fetcher, pipeline=self.pipeline),
                OpenAlexProvider(self.fetcher, pipeline=self.pipeline),
                CrossrefProvider(self.fetcher, pipeline=self.pipeline),
                GdeltProvider(self.fetcher, pipeline=self.pipeline),
                RssDiscoveryProvider(self.fetcher, pipeline=self.pipeline),
                WikipediaProvider(self.fetcher, pipeline=self.pipeline),
            )
        )
        self._cooldowns: dict[str, float] = {}
        self._background: set[asyncio.Task[Any]] = set()
        self._page_dir = page_cache_dir or (
            BACKEND_ROOT / ".cache" / "research" / "pages"
        )
        self._cache: dict[str, tuple[float, list[SearchResult]]] = {}
        self._cache_ttl = float(getattr(settings, "ai_research_cache_ttl_seconds", 900))
        self._concurrency = asyncio.Semaphore(
            max(1, int(getattr(settings, "ai_research_concurrency", 4)))
        )
        self._page_concurrency = asyncio.Semaphore(
            max(1, int(getattr(settings, "ai_research_page_concurrency", 3)))
        )

    @staticmethod
    def _document_settings(pipeline: PipelineSettings) -> PipelineSettings:
        """Tighter transport policy for a page fetch.

        A research page is a convenience read, not a scheduled data pull: two
        attempts, an 8 s timeout and a short host gap keep one unresponsive
        publisher from stalling the whole answer.
        """
        try:
            return pipeline.model_copy(
                update={
                    "http_timeout_seconds": min(6.0, float(pipeline.http_timeout_seconds)),
                    # No retry: a research answer has a deadline, and a second
                    # six-second attempt on an unresponsive publisher costs more
                    # than the marginal source is worth.
                    "http_retries": 0,
                    "http_host_min_interval_seconds": min(
                        0.2, float(pipeline.http_host_min_interval_seconds)
                    ),
                }
            )
        except Exception:  # noqa: BLE001 - settings shape is the pipeline's contract
            return pipeline

    async def aclose(self) -> None:
        if self._owns_fetcher:
            self.fetcher.close()

    # --- public API -----------------------------------------------------
    async def research(
        self,
        queries: list[Query],
        *,
        focus: str,
        max_sources: int = 8,
        timeout_seconds: float = 18.0,
        current: bool = False,
    ) -> tuple[list[SearchResult], list[ProviderOutcome]]:
        """Run every provider for every query, then fetch the best pages."""
        if not queries:
            return [], []
        started = time.monotonic()
        deadline = started + max(3.0, timeout_seconds)
        results, outcomes = await self._discover(queries, deadline=deadline, per_query=6)
        ranked = self._rank(results, focus=focus, current=current)
        if not ranked:
            return [], outcomes
        budget = max(1, min(int(getattr(self.settings, "ai_research_page_fetches", 3)), max_sources))
        fetchable = [item for item in ranked if self._fetchable(item)][:budget]
        fetch_keys = {id(item) for item in fetchable}
        enriched = await self._enrich(fetchable, focus=focus, deadline=deadline)
        enriched.extend(item for item in ranked if id(item) not in fetch_keys)
        final = self._finalise(enriched, max_sources=max_sources, focus=focus, current=current)
        logger.info(
            "web.research sources=%d providers=%d elapsed_ms=%d",
            len(final),
            len(outcomes),
            int((time.monotonic() - started) * 1000),
        )
        return final, outcomes

    # --- discovery ------------------------------------------------------
    async def _discover(
        self, queries: list[Query], *, deadline: float, per_query: int
    ) -> tuple[list[SearchResult], list[ProviderOutcome]]:
        calls: list[tuple[SearchProvider, Query]] = []
        catalogue: dict[int, tuple[SearchProvider, list[Query]]] = {}
        for query in queries:
            for provider in self.providers:
                if not self._eligible(provider, query):
                    continue
                if getattr(provider, "single_shot", False):
                    # A catalogue scan does not depend on the phrasing: run it
                    # once for the whole question instead of once per query.
                    catalogue.setdefault(id(provider), (provider, []))[1].append(query)
                else:
                    calls.append((provider, query))
        for provider, group in catalogue.values():
            merged = Query(
                text=" ".join(dict.fromkeys(query.text for query in group)),
                aspect=group[0].aspect,
                current=group[0].current,
                years=group[0].years,
                aliases=group[0].aliases,
                entities=group[0].entities,
            )
            calls.append((provider, merged))

        if not calls:
            return [], []
        tasks: list[asyncio.Task[list[SearchResult]]] = []
        labels: list[str] = []
        for provider, query in calls:
            labels.append(provider.id)
            tasks.append(asyncio.create_task(self._call(provider, query, per_query)))

        budget = min(
            max(0.5, deadline - time.monotonic()),
            float(getattr(self.settings, "ai_research_discovery_seconds", 9.0)),
        )
        done, pending = await asyncio.wait(tasks, timeout=budget)
        # A slow provider keeps working instead of being cancelled: its result
        # warms the cache for the next question. Nothing waits on it.
        for task in pending:
            self._track(task)

        results: list[SearchResult] = []
        by_provider: dict[str, ProviderOutcome] = {}
        successes: dict[str, int] = {}
        errors: dict[str, str] = {}
        still_running: set[str] = set()
        for task, provider_id in zip(tasks, labels):
            if task in pending:
                still_running.add(provider_id)
                continue
            try:
                rows = task.result()
            except Exception as exc:  # noqa: BLE001 - a provider must not break research
                errors.setdefault(provider_id, type(exc).__name__)
                continue
            successes[provider_id] = successes.get(provider_id, 0) + 1
            by_provider.setdefault(
                provider_id, ProviderOutcome(provider=provider_id, ok=False)
            ).count += len(rows)
            results.extend(rows)

        outcomes: list[ProviderOutcome] = []
        for provider_id in dict.fromkeys(labels):
            if provider_id in still_running and provider_id not in successes:
                if provider_id not in errors:
                    outcomes.append(
                        ProviderOutcome(
                            provider=provider_id, ok=False, pending=True, error="still running"
                        )
                    )
                    continue
            outcome = by_provider.get(provider_id) or ProviderOutcome(
                provider=provider_id, ok=False
            )
            # A provider that answered any query is usable; it is only reported
            # as failed when every completed call to it failed.
            outcome.ok = successes.get(provider_id, 0) > 0
            if not outcome.ok:
                outcome.error = errors.get(provider_id, "unavailable")
            outcomes.append(outcome)
        return results, outcomes

    def _release(self, task: "asyncio.Task[Any]") -> None:
        self._background.discard(task)
        if task.cancelled():
            return
        # Retrieve the exception so a late failure never becomes an unhandled
        # task warning; the provider or page simply produced nothing.
        task.exception()

    def _eligible(self, provider: SearchProvider, query: Query) -> bool:
        cooldown = self._cooldowns.get(provider.id, 0.0)
        if cooldown > time.monotonic():
            return False
        # GDELT and the RSS feeds are current-coverage sources. Using them for a
        # 2008 question would return 2017+ commentary, which is not evidence of
        # what happened then.
        if provider.id in ("gdelt", "rss") and not query.current:
            return False
        if provider.id == "wikipedia" and not getattr(
            self.settings, "ai_research_allow_reference", False
        ):
            return False
        return True

    async def _call(
        self, provider: SearchProvider, query: Query, limit: int
    ) -> list[SearchResult]:
        key = f"{provider.id}:{query.text.lower()}"
        cached = self._cache.get(key)
        if cached and time.monotonic() - cached[0] < self._cache_ttl:
            return cached[1]
        async with self._concurrency:
            started = time.monotonic()
            try:
                rows = await asyncio.wait_for(provider.search(query, limit), timeout=9.0)
            except Exception as exc:  # noqa: BLE001 - classified by the caller
                if isinstance(exc, (asyncio.TimeoutError, TimeoutError)):
                    self._cooldowns[provider.id] = time.monotonic() + 60.0
                    raise
                if getattr(provider, "min_interval", 0.0):
                    self._cooldowns[provider.id] = time.monotonic() + float(provider.min_interval)
                logger.warning(
                    "web.provider_failed provider=%s kind=%s", provider.id, type(exc).__name__
                )
                raise
            finally:
                logger.debug(
                    "web.provider provider=%s ms=%d",
                    provider.id,
                    int((time.monotonic() - started) * 1000),
                )
            self._cache[key] = (time.monotonic(), rows)
            return rows

    # --- ranking --------------------------------------------------------
    def _rank(
        self, results: list[SearchResult], *, focus: str, current: bool
    ) -> list[SearchResult]:
        deduped: dict[str, SearchResult] = {}
        for result in results:
            key = _norm_url(result.url) or result.url
            existing = deduped.get(key)
            if existing is None or (result.tier, -result.score) < (existing.tier, -existing.score):
                deduped[key] = result

        # Provider scores are not comparable (one counts title words, another
        # returns an API relevance estimate). Re-score every candidate with the
        # same function, then let source credibility do the ordering.
        tokens = {
            token
            for token in re.findall(r"[a-z0-9]+", (focus or "").lower())
            if len(token) >= 3 and token not in _STOP
        }
        if not tokens:
            tokens = {
                token
                for token in re.findall(r"[a-z0-9]+", " ".join(
                    f"{item.title} {item.snippet}" for item in deduped.values()
                ).lower())
                if len(token) >= 3 and token not in _STOP
            }
        tier_weight = {1: 4.0, 2: 2.6, 3: 1.4, 4: 0.2}
        ranked: list[SearchResult] = []
        for result in deduped.values():
            title_tokens = set(re.findall(r"[a-z0-9]+", result.title.lower()))
            body_tokens = set(
                re.findall(r"[a-z0-9]+", f"{result.snippet} {result.publisher}".lower())
            )
            title_overlap = len(tokens & title_tokens)
            body_overlap = min(len(tokens & body_tokens), 6)
            if title_overlap == 0 and body_overlap < 2:
                continue
            relevance = (2.2 * title_overlap + 0.6 * body_overlap) / (2.2 * len(tokens))
            recency = 0.0
            if current and result.published:
                try:
                    age = (
                        datetime.now(timezone.utc).date()
                        - datetime.fromisoformat(result.published).date()
                    ).days
                    recency = max(0.0, 2.0 - age / 30.0)
                except ValueError:
                    recency = 0.0
            result.score = round(
                tier_weight.get(result.tier, 0.8) + 2.6 * relevance + recency, 3
            )
            ranked.append(result)
        ranked.sort(key=lambda item: (item.tier, -item.score, item.title))
        return ranked

    @staticmethod
    def _fetchable(result: SearchResult) -> bool:
        """Fetch a page only when it is likely to yield the source's own words.

        Institution pages and news articles are meant to be read. A journal DOI
        usually lands on a paywall or a one-paragraph landing page, so a Tier 2
        record keeps the abstract the index already published rather than
        pretending a fetch succeeded.
        """
        return result.tier in (1, 3, 4)

    async def _enrich(
        self, results: list[SearchResult], *, focus: str, deadline: float
    ) -> list[SearchResult]:
        async def one(result: SearchResult) -> SearchResult:
            remaining = deadline - time.monotonic()
            cached = self._read_page(result.url)
            if cached is not None:
                return self._apply_document(result, cached, focus)
            if remaining <= 1.0:
                result.fetch_error = "no time left"
                return result
            async with self._page_concurrency:
                task = asyncio.create_task(
                    asyncio.to_thread(self._fetch_and_cache, result.url)
                )
            try:
                # The shield keeps a slow fetch alive: it warms the page cache
                # for the next question instead of being thrown away.
                document = await asyncio.wait_for(
                    asyncio.shield(task), timeout=min(5.0, remaining)
                )
            except (asyncio.TimeoutError, TimeoutError):
                result.fetch_error = "timeout"
                self._track(task)
                logger.info("web.page_slow url=%s", result.url)
                return result
            except (FetchError, FetchRejected) as exc:
                result.fetch_error = type(exc).__name__
                logger.info(
                    "web.page_rejected url=%s kind=%s", result.url, type(exc).__name__
                )
                return result
            except Exception as exc:  # noqa: BLE001 - one page must not stop research
                result.fetch_error = type(exc).__name__
                logger.info(
                    "web.page_failed url=%s kind=%s", result.url, type(exc).__name__
                )
                return result
            return self._apply_document(result, document, focus)

        return list(await asyncio.gather(*(one(result) for result in results)))

    def _track(self, task: "asyncio.Task[Any]") -> None:
        self._background.add(task)
        task.add_done_callback(self._release)

    def _page_path(self, url: str) -> Path:
        digest = hashlib.sha256(url.encode("utf-8")).hexdigest()[:32]
        return self._page_dir / f"{digest}.json"

    def _read_page(self, url: str) -> dict[str, Any] | None:
        path = self._page_path(url)
        try:
            stat = path.stat()
        except OSError:
            return None
        if time.time() - stat.st_mtime > 24 * 3600:
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(payload, dict) or not payload.get("text"):
            return None
        if isinstance(payload.get("metadata"), dict):
            payload["metadata"]["cached"] = True
        return payload

    def _write_page(self, url: str, document: dict[str, Any]) -> None:
        try:
            self._page_dir.mkdir(parents=True, exist_ok=True)
            self._page_path(url).write_text(
                json.dumps(document, ensure_ascii=False), encoding="utf-8"
            )
        except OSError:
            logger.debug("web.page_cache_write_failed")

    def _fetch_and_cache(self, url: str) -> dict[str, Any]:
        document = self._fetch_document(url)
        if document.get("text"):
            self._write_page(url, document)
        return document

    def _fetch_document(self, url: str) -> dict[str, Any]:
        result = self.fetcher.get_document(url, max_bytes=1_500_000)
        raw = result.text()
        text = html_to_text(raw)
        metadata = extract_metadata(raw, result.url)
        return {"text": text, "metadata": metadata, "url": result.url}

    def _apply_document(
        self, result: SearchResult, document: dict[str, Any], focus: str
    ) -> SearchResult:
        text = str(document.get("text") or "")
        metadata = document.get("metadata") or {}
        if len(text) < 200:
            result.fetch_error = "no readable text"
            return result
        title = clean(metadata.get("title"), 240)
        if title and len(title) > 8:
            result.title = title
        publisher = clean(metadata.get("publisher"), 160)
        if publisher and len(publisher) > 2:
            result.publisher = publisher
        if metadata.get("published"):
            result.published = metadata["published"]
        result.passages = best_passages(text, f"{focus} {result.title}", limit=3)
        result.fetched = bool(result.passages)
        if not result.snippet and result.passages:
            result.snippet = result.passages[0][:600]
        result.metadata = {"words": len(text.split())}
        return result

    def _finalise(
        self,
        results: list[SearchResult],
        *,
        max_sources: int,
        focus: str,
        current: bool,
    ) -> list[SearchResult]:
        tokens = {
            token
            for token in re.findall(r"[a-z0-9]+", (focus or "").lower())
            if len(token) >= 3 and token not in _STOP
        }
        tier_weight = {1: 4.0, 2: 2.6, 3: 1.4, 4: 0.2}
        deduped: dict[str, SearchResult] = {}
        for result in results:
            key = _norm_url(result.url) or result.url
            if key not in deduped or result.tier < deduped[key].tier:
                deduped[key] = result

        scored: list[SearchResult] = []
        for result in deduped.values():
            # Re-score on the retrieved text: a page that was actually read is
            # evidence; a headline that merely shares a word is not.
            body = " ".join((result.title, result.snippet, *result.passages))
            body_tokens = set(re.findall(r"[a-z0-9]+", body.lower()))
            title_tokens = set(re.findall(r"[a-z0-9]+", result.title.lower()))
            if tokens:
                title_overlap = len(tokens & title_tokens)
                body_overlap = min(len(tokens & body_tokens), 12)
                if title_overlap == 0 and body_overlap == 0:
                    continue
                relevance = (2.2 * title_overlap + 0.5 * body_overlap) / (2.2 * len(tokens))
            else:
                relevance = 0.0
            recency = 0.0
            if current and result.published:
                try:
                    age = (
                        datetime.now(timezone.utc).date()
                        - datetime.fromisoformat(result.published).date()
                    ).days
                    recency = max(0.0, 1.5 - age / 45.0)
                except ValueError:
                    recency = 0.0
            result.score = round(
                tier_weight.get(result.tier, 0.8)
                + 2.6 * min(relevance, 1.4)
                + (0.5 if result.fetched else 0.0)
                + recency,
                3,
            )
            scored.append(result)

        scored.sort(key=lambda item: (-item.score, item.tier, item.title))
        chosen: list[SearchResult] = []
        seen_titles: set[str] = set()
        seen_urls: set[str] = set()
        for result in scored:
            key_url = _norm_url(result.url)
            key_title = re.sub(r"\W+", " ", result.title.lower()).strip()[:80]
            if key_url in seen_urls or (key_title and key_title in seen_titles):
                continue
            seen_urls.add(key_url)
            if key_title:
                seen_titles.add(key_title)
            chosen.append(result)
            if len(chosen) >= max_sources:
                break
        return chosen


# --- source classification ------------------------------------------------

_OFFICIAL_HOSTS = (
    "federalreserve.gov",
    "federalreservehistory.org",
    "ecb.europa.eu",
    "bankofengland.co.uk",
    "boj.or.jp",
    "rbi.org.in",
    "imf.org",
    "worldbank.org",
    "bis.org",
    "oecd.org",
    "europa.eu",
    "treasury.gov",
    "bls.gov",
    "bea.gov",
    "sec.gov",
    "frb.org",
    "stlouisfed.org",
    "newyorkfed.org",
)


def classify_source(url: str, *, tier: int | None = None) -> int:
    host = (urlsplit(url).hostname or "").lower()
    if any(host == candidate or host.endswith("." + candidate) for candidate in _OFFICIAL_HOSTS):
        return 1
    if host.endswith("doi.org"):
        return 2
    if host.endswith("wikipedia.org"):
        return 4
    return tier or 3


def registrable_host(url: str) -> str:
    host = (urlsplit(url).hostname or "").lower()
    parts = host.split(".")
    return ".".join(parts[-2:]) if len(parts) >= 2 else host
