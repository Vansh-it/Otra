"""Wikimedia Commons image intelligence for OTRA Times.

This is the only image provider used by the newspaper. The service is
deliberately deterministic: it builds queries from article metadata, searches
the Commons API, rejects files whose licence or media type OTRA cannot reuse,
scores the remaining candidates, and returns nothing when confidence is too
low. A missing image is preferable to a misleading one.

The service writes a metadata cache, never image binaries. Every selected file
keeps its Commons page, creator, licence and licence URL so the frontend can
render a complete attribution. Editorial overrides live in
``backend/config/times_image_overrides.json`` and survive refreshes.
"""

from __future__ import annotations

import hashlib
import html
import json
import logging
import os
import re
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Protocol
from urllib.parse import quote, urlsplit

from otra.http import Fetcher, FetchError

log = logging.getLogger(__name__)

COMMONS_API = "https://commons.wikimedia.org/w/api.php"
COMMONS_HOSTS = frozenset({"commons.wikimedia.org", "upload.wikimedia.org"})
IMAGE_HOSTS = frozenset({"upload.wikimedia.org", "thumb.wikimedia.org"})
USER_AGENT = "OTRA-Times/1.0 (editorial image research; contact via repository)"
ROLE_WIDTHS = {"lead": 1440, "feature": 960, "standard": 720, "thumb": 400, "strip": 640}
CACHE_TTL_SECONDS = 30 * 24 * 60 * 60
MIN_CONFIDENCE = 45
#: Bump when query construction or ranking changes. Cached decisions from an
#: older algorithm are ignored, so a cached "no image" cannot mask a better
#: entity set added later.
CACHE_VERSION = 3
MAX_CANDIDATES_PER_QUERY = 8
MAX_QUERIES = 3

_ALLOWED_LICENCE = re.compile(
    r"\b(public domain|cc0|cc[- ]?by(?:[- ]?sa)?[- ]?[0-9.]+|creative commons attribution"
    r"(?:[- ]sharealike)?(?:[- ]?[0-9.]+)?|pd[- ]?(?:us|old|self)|no restrictions)\b",
    re.IGNORECASE,
)
_REJECT_LICENCE = re.compile(
    r"\b(non[- ]?commercial|no[- ]?deriv|no derivative|nd|nc|fair use|all rights reserved"
    r"|copyright|unknown|not specified)\b",
    re.IGNORECASE,
)
_REJECT_SUBJECT = re.compile(
    r"\b(logo|wordmark|map|diagram|chart|graph|icon|coat of arms|seal|flag|screenshot"
    r"|poster|banner|drawing|cartoon|clipart|svg|data sources?|figure \d+"
    r"|bulletin|weekly statistical|supplement|extract|document scan|publication page)\b",
    re.IGNORECASE,
)
_HISTORICAL_CUE = re.compile(
    r"\b(carriage|carriages|horse-drawn|19th century|nineteenth century|1900s|archive photograph)\b",
    re.IGNORECASE,
)
_TAG = re.compile(r"<[^>]+>")
_SPACE = re.compile(r"\s+")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_FILENAME_WIDTH = re.compile(r"/(\d+)px-")

_STOP = frozenset(
    "a an and are as at be been by for from has have in into is it its of on or "
    "that the their this to was were will with after amid over under says said "
    "new week weeks year years first last more than about".split()
)

ENTITY_LABELS = {
    "federal-reserve": "Federal Reserve",
    "ecb": "European Central Bank",
    "bank-of-england": "Bank of England",
    "bank-of-japan": "Bank of Japan",
    "reserve-bank-of-india": "Reserve Bank of India",
    "pboc": "People's Bank of China",
    "imf": "International Monetary Fund",
    "world-bank": "World Bank",
    "bis": "Bank for International Settlements",
    "opec": "OPEC",
    "european-union": "European Union",
    "us-treasury": "United States Treasury",
    "nvidia": "Nvidia",
    "apple": "Apple Inc.",
    "microsoft": "Microsoft",
    "alphabet": "Google",
    "amazon": "Amazon",
    "meta": "Meta Platforms",
    "tesla": "Tesla",
    "openai": "OpenAI",
    "jpmorgan": "JPMorgan Chase",
    "goldman-sachs": "Goldman Sachs",
    "blackrock": "BlackRock",
    "hsbc": "HSBC",
    "deutsche-bank": "Deutsche Bank",
    "ubs": "UBS",
}

ENTITY_ALIASES = {
    "federal-reserve": ("federal reserve", "the fed", "fed's", "fomc"),
    "ecb": ("european central bank", "ecb"),
    "bank-of-england": ("bank of england", "boe"),
    "bank-of-japan": ("bank of japan", "boj"),
    "reserve-bank-of-india": ("reserve bank of india", "rbi"),
    "pboc": ("people's bank of china", "pboc"),
    "us-treasury": ("us treasury", "treasury", "treasurer"),
    "nvidia": ("nvidia",),
    "apple": ("apple",),
    "microsoft": ("microsoft",),
    "alphabet": ("alphabet", "google"),
    "amazon": ("amazon",),
    "meta": ("meta platforms", "meta's"),
    "tesla": ("tesla",),
    "openai": ("openai",),
    "jpmorgan": ("jpmorgan", "jp morgan"),
    "goldman-sachs": ("goldman sachs",),
    "blackrock": ("blackrock",),
    "hsbc": ("hsbc",),
    "deutsche-bank": ("deutsche bank",),
    "ubs": ("ubs",),
}

REGION_LABELS = {
    "north-america": "United States",
    "united-kingdom": "United Kingdom",
    "europe": "European Union",
    "china": "China",
    "india": "India",
    "japan": "Japan",
    "south-korea": "South Korea",
    "southeast-asia": "Southeast Asia",
    "middle-east": "Middle East",
    "africa": "Africa",
    "latin-america": "Latin America",
    "oceania": "Australia",
    "global": "global economy",
}

TOPIC_QUERIES = {
    "inflation": "inflation prices",
    "interest-rates": "interest rates central bank",
    "growth": "economic growth",
    "employment": "employment workers",
    "trade": "shipping trade",
    "debt": "government debt",
    "banking": "banking district",
    "markets": "stock exchange",
    "commodities": "commodities",
    "energy": "oil refinery",
    "crypto": "cryptocurrency",
    "regulation": "financial regulator",
    "geopolitics": "international trade",
    "health": "hospital",
}


class FetcherLike(Protocol):
    def get(
        self,
        url: str,
        *,
        params: dict[str, str | int] | None = None,
        headers: dict[str, str] | None = None,
        expect_content_types: tuple[str, ...] = (),
    ) -> Any: ...


def _clean(value: Any, limit: int = 400) -> str:
    if not isinstance(value, str):
        return ""
    return _SPACE.sub(" ", _CONTROL.sub(" ", html.unescape(_TAG.sub(" ", value)))).strip()[:limit]


def _headline_entities(story: dict[str, Any]) -> list[str]:
    """Institutions the story is actually about.

    The classifier attaches verified entity ids to every story (from the
    headline and the publisher's summary). Those ids are authoritative; a
    headline-only scan misses stories such as a currency report whose lead
    paragraph names the central bank. A declared id still has to match the
    candidate image's title/description before it can be used, so this widens
    the search without letting an unrelated photograph through.
    """
    declared = [str(item) for item in story.get("entities") or [] if str(item) in ENTITY_LABELS]
    headline = str(story.get("headline") or "").lower()
    matched = [
        item
        for item in ENTITY_LABELS
        if any(alias in headline for alias in ENTITY_ALIASES.get(item, (item.replace("-", " "),)))
    ]
    return list(dict.fromkeys([*declared, *matched]))


#: Words that describe the photograph rather than its subject, so two photos
#: of the same institution are treated as one editorial image.
_SUBJECT_GENERIC = frozenset(
    "building headquarters head office exterior entrance facade house street city "
    "view file commons location unknown author photograph photo image jpg png".split()
)


def _subject_key(image: dict[str, Any]) -> str:
    """Coarse identity of a photograph's subject, used to stop near-duplicates.

    Three different Commons photographs of the Bank of Japan are three files
    but one editorial image. Repeating it across sections is the duplication
    this key prevents.
    """
    text = f"{image.get('title') or ''} {image.get('caption') or ''}".lower()
    for entity, aliases in ENTITY_ALIASES.items():
        if any(alias in text for alias in aliases):
            return entity
    tokens = [token for token in sorted(_tokens(text)) if token not in _SUBJECT_GENERIC and len(token) > 2]
    return " ".join(tokens[:2])


def _tokens(value: str) -> set[str]:
    return {
        token
        for token in re.findall(r"[a-z0-9][a-z0-9'-]{2,}", value.lower())
        if token not in _STOP
    }


def _safe_https(url: str, hosts: frozenset[str] | None = None) -> str:
    try:
        parts = urlsplit(url)
    except ValueError:
        return ""
    if parts.scheme != "https" or not parts.hostname:
        return ""
    if parts.username or parts.password:
        return ""
    if hosts is not None and parts.hostname.lower() not in hosts:
        return ""
    return url


def _meta(metadata: dict[str, Any], key: str) -> str:
    item = metadata.get(key)
    if isinstance(item, dict):
        return _clean(item.get("value"), 600)
    return ""


def _license_ok(value: str) -> bool:
    if not value:
        return False
    if _REJECT_LICENCE.search(value):
        return False
    return bool(_ALLOWED_LICENCE.search(value))


def _variants(thumb_url: str, original_width: int) -> dict[str, str]:
    # Wikimedia's thumbnail service only guarantees the width requested through
    # the API. Rewriting 960px to arbitrary widths produces 400 responses for
    # many files, so we keep the one valid thumbnail and let CSS handle layout.
    return {}


def _image_key(story: dict[str, Any]) -> str:
    sources = story.get("sources") or []
    stable = str(((sources[0] if sources else {}) or {}).get("url") or story.get("headline") or story.get("id") or "")
    return hashlib.sha256(stable.encode("utf-8")).hexdigest()[:16]


def _caption(description: str, title: str) -> str:
    text = _clean(description, 220)
    if text:
        sentence = re.split(r"(?<=[.!?])\s+", text)[0]
        return _clean(sentence, 180)
    return _clean(re.sub(r"^File:", "", title).replace("_", " "), 140)


def _queries(story: dict[str, Any]) -> list[str]:
    headline = _clean(story.get("headline"), 240)
    if story.get("historical"):
        year = str(story.get("publishedAt") or "")[:4]
        return [f'"{headline}"', f"{headline} {year}" if year else headline][:2]
    entities = [ENTITY_LABELS[item] for item in _headline_entities(story)]
    topics = [item for item in story.get("topics") or [] if item in TOPIC_QUERIES]
    region = REGION_LABELS.get(str(story.get("region") or ""), "")
    year = str(story.get("publishedAt") or "")[:4]

    queries: list[str] = []
    lead_topic = TOPIC_QUERIES.get(topics[0], "finance") if topics else "finance"
    if entities:
        entity = entities[0]
        # Quote the institution name. Without quotes Commons treats "Bank of
        # England" as three loose words and can return an unrelated municipal
        # bank. "building" is a better documentary query than "headquarters".
        queries.append(f'"{entity}" building')
        queries.append(f'"{entity}" {lead_topic}')
    if region and topics:
        queries.append(f"{region} {TOPIC_QUERIES[topics[0]]}")
    if topics:
        queries.append(TOPIC_QUERIES[topics[0]])
    if year.isdigit():
        meaningful = [word for word in _tokens(headline) if len(word) > 3][:5]
        if meaningful:
            queries.append(" ".join(meaningful))
    # Keep search focused and bounded. The headline-only query is last because
    # it is the most likely to return a decorative or unrelated image.
    seen: set[str] = set()
    result: list[str] = []
    for query in queries:
        normal = _SPACE.sub(" ", query).strip()
        if normal and normal.lower() not in seen:
            seen.add(normal.lower())
            result.append(normal)
    return result[:MAX_QUERIES]


def _candidate_score(
    story: dict[str, Any],
    *,
    title: str,
    description: str,
    width: int,
    height: int,
    page_text: str,
    image_year: str,
) -> tuple[int, list[str]]:
    headline = _clean(story.get("headline"), 300)
    article_tokens = _tokens(f"{headline} {story.get('summary') or ''}")
    candidate_tokens = _tokens(f"{title} {description} {page_text}")
    text = f"{title} {description} {page_text}".lower()
    entities = [ENTITY_LABELS[item] for item in _headline_entities(story)]
    topics = [item for item in story.get("topics") or [] if item in TOPIC_QUERIES]
    region = REGION_LABELS.get(str(story.get("region") or ""), "")
    score = 0
    reasons: list[str] = []

    if any(entity.lower() in text for entity in entities):
        score += 30
        reasons.append("named entity")
    overlap = article_tokens & candidate_tokens
    if len(overlap) >= 4:
        score += 25
        reasons.append("strong title/description overlap")
    elif len(overlap) >= 3:
        score += 18
        reasons.append("title/description overlap")
    elif len(overlap) >= 2:
        score += 10
        reasons.append("partial title overlap")
    if any(TOPIC_QUERIES[topic].lower() in text or topic.replace("-", " ") in text for topic in topics):
        score += 15
        reasons.append("topic match")
    if region and region.lower() in text:
        score += 10
        reasons.append("region match")
    story_year = str(story.get("publishedAt") or "")[:4]
    historical = bool(story.get("historical")) or (story_year.isdigit() and int(story_year) < 2000)
    if historical and story_year.isdigit() and image_year.isdigit():
        gap = abs(int(story_year) - int(image_year))
        if gap <= 2:
            score += 10
            reasons.append("period match")
        elif gap >= 40:
            score -= 15
            reasons.append("period mismatch")
    if width >= 1400 and height >= 700:
        score += 10
        reasons.append("high resolution")
    elif width >= 900 and height >= 500:
        score += 7
        reasons.append("good resolution")
    elif width >= 600 and height >= 350:
        score += 4
    ratio = width / height if height else 0
    if 1.2 <= ratio <= 2.0:
        score += 4
        reasons.append("editorial aspect")
    if _REJECT_SUBJECT.search(text):
        score -= 60
        reasons.append("rejected subject")
    return max(0, min(100, score)), reasons


def _image_from_page(story: dict[str, Any], page: dict[str, Any], *, role: str) -> dict[str, Any] | None:
    info = (page.get("imageinfo") or [{}])[0]
    metadata = info.get("extmetadata") or {}
    title = _clean(page.get("title") or "", 240)
    description = _meta(metadata, "ImageDescription")
    artist = _meta(metadata, "Artist") or "Unknown author"
    licence = _meta(metadata, "LicenseShortName")
    licence_url = _safe_https(_meta(metadata, "LicenseUrl"))
    source_url = _safe_https(info.get("descriptionurl") or "", COMMONS_HOSTS)
    if not source_url:
        source_url = f"https://commons.wikimedia.org/wiki/{quote(title.replace(' ', '_'))}"
    original = _safe_https(info.get("url") or "", IMAGE_HOSTS)
    thumb = _safe_https(info.get("thumburl") or "", IMAGE_HOSTS) or original
    width = int(info.get("width") or 0)
    height = int(info.get("height") or 0)
    mime = str(info.get("mime") or "").lower()
    raw_date = _clean(_meta(metadata, "DateTimeOriginal"), 120)
    date_match = re.search(r"\b(1[89]\d{2}|20\d{2})\b", raw_date)
    image_year = date_match.group(1) if date_match else ""
    if not _license_ok(licence):
        return None
    if mime not in {"image/jpeg", "image/png", "image/webp"}:
        return None
    if width < 600 or height < 340:
        return None
    if not original and not thumb:
        return None
    categories = " ".join(
        str(item.get("title") or "") if isinstance(item, dict) else str(item)
        for item in page.get("categories") or []
    )
    if _REJECT_SUBJECT.search(f"{title} {description} {categories}"):
        return None
    # An image needs either a named-entity match or at least three meaningful
    # headline tokens. Topic-only or region-only matches are too weak for a
    # documentary photograph and are exactly how unrelated stock imagery slips in.
    candidate_tokens = _tokens(f"{title} {description} {categories}")
    article_tokens = _tokens(f"{story.get('headline') or ''} {story.get('summary') or ''}")
    headline_entities = _headline_entities(story)
    entity_match = any(
        any(alias in f"{title} {description}".lower() for alias in ENTITY_ALIASES.get(item, ()))
        for item in headline_entities
    )
    historical = bool(story.get("historical"))
    if not historical and _HISTORICAL_CUE.search(f"{title} {description}"):
        return None
    # A 1913 lantern slide can be a perfectly licensed photograph of the right
    # building and still misrepresent a 2026 report. Current stories only get
    # imagery taken within the last generation; older material belongs to the
    # historical archive, which asks for it explicitly.
    if (
        not historical
        and image_year.isdigit()
        and int(image_year) < datetime.now(timezone.utc).year - 15
    ):
        return None
    if historical:
        # Historical dossiers have no institution entity. Require a meaningful
        # title/description overlap and a dated image close to the event.
        if len(article_tokens & candidate_tokens) < 3:
            return None
        story_year = str(story.get("publishedAt") or "")[:4]
        if not image_year or not story_year.isdigit():
            return None
        if abs(int(story_year) - int(image_year)) > 12:
            return None
    # A documentary photograph must be tied to the named institution in the
    # headline. Topic-only matches can look plausible while depicting a
    # different bank, era or country, so they are not sufficient.
    elif not headline_entities or not entity_match:
        return None
    score, reasons = _candidate_score(
        story,
        title=title,
        description=description,
        width=width,
        height=height,
        page_text=categories,
        image_year=image_year,
    )
    if score < MIN_CONFIDENCE:
        return None
    caption = _caption(description, title)
    alt = _clean(description, 220) or caption or _clean(title, 160)
    return {
        "provider": "Wikimedia Commons",
        "imageKey": _image_key(story),
        "title": title,
        "description": _clean(description, 500),
        "url": original or thumb,
        "thumbUrl": thumb or original,
        "variants": _variants(thumb or original, width),
        "width": width,
        "height": height,
        "mime": mime,
        "alt": alt,
        "caption": caption,
        "credit": _clean(artist, 180) or "Unknown author",
        "license": _clean(licence, 80),
        "licenseUrl": licence_url,
        "sourceUrl": source_url,
        "illustrative": False,
        "confidence": score,
        "imageYear": image_year,
        "reasons": reasons,
        "widthRequested": ROLE_WIDTHS.get(role, 960),
    }


@dataclass
class ImageCache:
    path: Path

    def _read(self) -> dict[str, Any]:
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
            return payload if isinstance(payload, dict) else {}
        except (OSError, ValueError):
            return {}

    def get(self, key: str) -> dict[str, Any] | None:
        payload = self._read()
        entry = (payload.get("articles") or {}).get(key)
        if not isinstance(entry, dict):
            return None
        fetched = entry.get("fetchedAt")
        try:
            stamp = datetime.fromisoformat(str(fetched).replace("Z", "+00:00"))
            if (datetime.now(timezone.utc) - stamp).total_seconds() > CACHE_TTL_SECONDS:
                return None
        except (TypeError, ValueError):
            return None
        return entry

    def put(self, key: str, entry: dict[str, Any]) -> None:
        payload = self._read()
        payload.setdefault("schemaVersion", 1)
        payload.setdefault("articles", {})[key] = entry
        payload["updatedAt"] = datetime.now(timezone.utc).isoformat()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        os.replace(temporary, self.path)


class ImageService:
    """Central article-to-Commons-image service."""

    def __init__(
        self,
        *,
        root: Path,
        fetcher: FetcherLike | None = None,
        cache: ImageCache | None = None,
        overrides_path: Path | None = None,
        sleep_seconds: float = 0.0,
    ) -> None:
        self.root = root
        self.fetcher = fetcher
        self.cache = cache or ImageCache(root / "images" / "cache.json")
        self.overrides_path = overrides_path or (
            Path(__file__).resolve().parents[2] / "config" / "times_image_overrides.json"
        )
        self.sleep_seconds = sleep_seconds
        self._last_request = 0.0

    def _overrides(self) -> dict[str, Any]:
        try:
            payload = json.loads(self.overrides_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        articles = payload.get("articles") if isinstance(payload, dict) else None
        return articles if isinstance(articles, dict) else {}

    def _search(self, query: str, *, width: int) -> list[dict[str, Any]]:
        params: dict[str, str | int] = {
            "action": "query",
            "format": "json",
            "formatversion": 2,
            "generator": "search",
            "gsrsearch": f"{query} filetype:bitmap",
            "gsrnamespace": 6,
            "gsrlimit": MAX_CANDIDATES_PER_QUERY,
            "prop": "imageinfo|categories",
            "cllimit": "max",
            "iiprop": "url|size|mime|extmetadata",
            "iiurlwidth": width,
            "iiextmetadatafilter": "ImageDescription|Artist|Credit|LicenseShortName|LicenseUrl|DateTimeOriginal",
        }
        assert self.fetcher is not None
        result = self.fetcher.get(
            COMMONS_API,
            params=params,
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
            expect_content_types=("application/json",),
        )
        try:
            payload = json.loads(result.text())
        except (AttributeError, ValueError):
            return []
        pages = (payload.get("query") or {}).get("pages") or {}
        if isinstance(pages, dict):
            return [page for page in pages.values() if isinstance(page, dict)]
        return [page for page in pages if isinstance(page, dict)]

    def select(
        self,
        story: dict[str, Any],
        *,
        role: str = "feature",
        exclude_urls: set[str] | None = None,
        exclude_subjects: set[str] | None = None,
    ) -> dict[str, Any] | None:
        key = _image_key(story)
        excluded = exclude_urls or set()
        taken_subjects = exclude_subjects or set()
        override = self._overrides().get(key)
        if isinstance(override, dict):
            action = override.get("action")
            if action == "remove":
                return None
            if action == "select" and isinstance(override.get("candidate"), dict):
                selected = dict(override["candidate"])
                selected.setdefault("provider", "Wikimedia Commons")
                selected["imageKey"] = key
                selected.setdefault("illustrative", False)
                return selected
            if action == "illustrative":
                cached = self.cache.get(key) or {}
                selected = cached.get("selected")
                if isinstance(selected, dict):
                    selected = dict(selected)
                    selected["illustrative"] = True
                    return selected
        cached = self.cache.get(key)
        if cached and cached.get("algorithmVersion") != CACHE_VERSION:
            cached = None
        if cached:
            choices = [cached.get("selected"), *(cached.get("candidates") or [])]
            for candidate in choices:
                if not isinstance(candidate, dict):
                    continue
                token = str(candidate.get("sourceUrl") or candidate.get("url") or "")
                if token in excluded or _subject_key(candidate) in taken_subjects:
                    continue
                if not _license_ok(str(candidate.get("license") or "")):
                    continue
                selected = dict(candidate)
                selected["imageKey"] = key
                selected["variants"] = {}
                return selected
            if cached.get("selected") is None:
                return None
        if self.fetcher is None:
            return None

        candidates: list[dict[str, Any]] = []
        for query in _queries(story):
            if self.sleep_seconds:
                wait = self.sleep_seconds - (time.monotonic() - self._last_request)
                if wait > 0:
                    time.sleep(wait)
            self._last_request = time.monotonic()
            try:
                pages = self._search(query, width=ROLE_WIDTHS.get(role, 960))
            except (FetchError, OSError, ValueError) as exc:
                log.warning("Wikimedia search failed for %s: %s", story.get("headline"), type(exc).__name__)
                continue
            for page in pages:
                candidate = _image_from_page(story, page, role=role)
                if candidate:
                    candidates.append(candidate)
            if candidates:
                break
        candidates.sort(key=lambda item: int(item.get("confidence") or 0), reverse=True)
        selected = None
        for candidate in candidates:
            token = str(candidate.get("sourceUrl") or candidate.get("url") or "")
            if token not in excluded and _subject_key(candidate) not in taken_subjects:
                selected = candidate
                break
        self.cache.put(
            key,
            {
                "algorithmVersion": CACHE_VERSION,
                "fetchedAt": datetime.now(timezone.utc).isoformat(),
                "headline": _clean(story.get("headline"), 300),
                "queries": _queries(story),
                "selected": selected,
                "candidates": candidates[:5],
            },
        )
        return selected

    def enrich_history(self, archive: dict[str, Any], *, limit: int | None = None) -> dict[str, Any]:
        events = archive.get("events") or []
        selected = 0
        used: set[str] = set()
        own_fetcher = False
        if self.fetcher is None:
            self.fetcher = Fetcher()
            own_fetcher = True
        try:
            for index, event in enumerate(events):
                if limit is not None and index >= limit:
                    break
                story = {
                    "headline": event.get("title") or "",
                    "summary": event.get("summary") or "",
                    "publishedAt": event.get("start") or "",
                    "historical": True,
                    "region": event.get("region") or "global",
                    "sources": [],
                }
                image = self.select(story, role="lead", exclude_urls=used)
                event["image"] = image
                if image:
                    selected += 1
                    used.add(str(image.get("sourceUrl") or image.get("url") or ""))
        finally:
            if own_fetcher and self.fetcher is not None:
                self.fetcher.close()  # type: ignore[attr-defined]
                self.fetcher = None
        archive.setdefault("coverage", {})["images"] = {
            "provider": "Wikimedia Commons",
            "selected": selected,
            "events": len(events),
            "note": "Historical images are period-matched; no image is used when the date or licence cannot be verified.",
        }
        return archive

    def enrich_edition(self, edition: dict[str, Any], *, limit: int | None = None) -> dict[str, Any]:
        stories = edition.get("stories") or []
        selected = 0
        missing = 0
        errors: list[str] = []
        used_images: set[str] = set()
        used_subjects: set[str] = set()
        own_fetcher = False
        if self.fetcher is None:
            self.fetcher = Fetcher()
            own_fetcher = True
        try:
            for index, story in enumerate(stories):
                if limit is not None and index >= limit:
                    break
                story["imageKey"] = _image_key(story)
                try:
                    image = self.select(
                        story,
                        role="lead" if story.get("kind") == "feature" else "feature",
                        exclude_urls=used_images,
                        exclude_subjects=used_subjects,
                    )
                except Exception as exc:  # noqa: BLE001 - one image must never break an article
                    log.warning("image selection failed for %s: %s", story.get("slug"), type(exc).__name__)
                    errors.append(str(story.get("slug") or ""))
                    image = None
                story["image"] = image
                if image:
                    selected += 1
                    used_images.add(str(image.get("sourceUrl") or image.get("url") or ""))
                    used_subjects.add(_subject_key(image))
                else:
                    missing += 1
        finally:
            if own_fetcher and self.fetcher is not None:
                self.fetcher.close()  # type: ignore[attr-defined]
                self.fetcher = None
        edition.setdefault("provenance", {})["images"] = {
            "provider": "Wikimedia Commons",
            "selected": selected,
            "withoutImage": missing,
            "errors": len(errors),
            "generatedAt": datetime.now(timezone.utc).isoformat(),
            "note": "Only licence-verified Commons files are used. No image is shown when confidence is low.",
        }
        return edition


def enrich_latest_images(
    root: Path,
    *,
    limit: int | None = None,
    service: ImageService | None = None,
) -> dict[str, Any]:
    """Add/refresh image metadata on the current edition without touching old editions."""
    latest_path = root / "latest.json"
    try:
        edition = json.loads(latest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError("no readable latest edition") from exc
    if not isinstance(edition, dict) or not edition.get("stories"):
        raise ValueError("latest edition has no stories")
    service = service or ImageService(root=root)
    service.enrich_edition(edition, limit=limit)
    edition_path = root / "editions" / f"{edition.get('id')}.json"
    for path in (edition_path, latest_path):
        temporary = path.with_suffix(path.suffix + ".tmp")
        temporary.parent.mkdir(parents=True, exist_ok=True)
        temporary.write_text(json.dumps(edition, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        os.replace(temporary, path)
    # Recompute the publication manifest locally. Importing store here would
    # create a circular import through otra_ai at module-import time.
    files: dict[str, str] = {}
    for path in sorted(root.rglob("*.json")):
        if path.name == "manifest.json" or path.name.endswith(".tmp"):
            continue
        files[path.relative_to(root).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    manifest_path = root / "manifest.json"
    temporary = manifest_path.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps(
            {
                "schemaVersion": 1,
                "generatedAt": datetime.now(timezone.utc).isoformat(),
                "files": files,
            },
            indent=2,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, manifest_path)
    return {
        "ok": True,
        "edition": edition.get("id"),
        "images": len([story for story in edition["stories"] if story.get("image")]),
        "stories": len(edition["stories"]),
        "provider": "Wikimedia Commons",
    }


def set_override(
    key: str,
    action: str,
    *,
    candidate: dict[str, Any] | None = None,
    note: str = "",
    path: Path | None = None,
) -> dict[str, Any]:
    if action not in {"auto", "remove", "illustrative", "select"}:
        raise ValueError("action must be auto, remove, illustrative or select")
    if action == "select" and not isinstance(candidate, dict):
        raise ValueError("select requires a candidate object")
    path = path or Path(__file__).resolve().parents[2] / "config" / "times_image_overrides.json"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    payload.setdefault("schemaVersion", 1)
    articles = payload.setdefault("articles", {})
    if action == "auto":
        articles.pop(key, None)
    else:
        entry: dict[str, Any] = {"action": action, "note": note, "updatedAt": datetime.now(timezone.utc).isoformat()}
        if action == "select" and candidate:
            entry["candidate"] = candidate
        articles[key] = entry
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(temporary, path)
    return payload
