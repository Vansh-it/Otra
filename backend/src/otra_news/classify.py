"""Deterministic classification for news records.

The classifier is intentionally transparent: a keyword table assigns region,
section, topic and entity tags, and a separate relevance gate removes items
with no demonstrable financial or economic connection. No model decides what
counts as financial news, so the same input always produces the same labels.

Keywords are matched on word boundaries against the headline and the feed's own
summary. A match adds evidence; it never rewrites the publisher's text.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .feed import FeedItem

#: Region keywords, most specific first. A feed's declared region is the default.
REGION_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("china", ("china", "chinese", "beijing", "pboc", "yuan", "renminbi", "shanghai", "shenzhen")),
    ("india", ("india", "indian", "rbi", "rupee", "mumbai", "nifty", "sensex")),
    ("japan", ("japan", "japanese", "boj", "tokyo", "yen", "nikkei")),
    ("south-korea", ("south korea", "korean", "seoul", "won", "kospi")),
    ("united-kingdom", ("uk", "britain", "british", "boe", "london", "sterling", "ftse")),
    ("europe", ("eurozone", "euro area", "ecb", "germany", "france", "italy", "spain", "brussels", "eu ")),
    ("latin-america", ("brazil", "mexico", "argentina", "chile", "colombia", "peru", "latin america")),
    ("africa", ("africa", "nigeria", "kenya", "south africa", "egypt", "ghana", "morocco")),
    ("middle-east", ("saudi", "uae", "qatar", "israel", "iran", "turkey", "gulf", "middle east", "opec")),
    ("southeast-asia", ("asean", "singapore", "indonesia", "thailand", "vietnam", "malaysia", "philippines")),
    ("oceania", ("australia", "new zealand", "rba", "wellington", "sydney")),
    ("north-america", ("united states", "u.s.", "us ", "america", "washington", "fed", "wall street", "canada")),
)

#: Section keys mirror :data:`otra_news.sources.SECTIONS`.
SECTION_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "central-banks",
        (
            "central bank", "federal reserve", "the fed", "fomc", "ecb", "bank of england",
            "bank of japan", "reserve bank", "rate decision", "interest rate", "rate cut",
            "rate hike", "monetary policy", "policy rate", "quantitative", "inflation target",
        ),
    ),
    (
        "energy-commodities",
        (
            "oil", "crude", "brent", "wti", "opec", "natural gas", "lng", "gold", "copper",
            "commodity", "commodities", "energy", "refinery", "pipeline", "wheat", "food prices",
        ),
    ),
    (
        "world-markets",
        (
            "stocks", "equities", "shares", "bond", "yield", "treasury", "currency", "dollar",
            "euro", "yen", "rupee", "market", "markets", "index", "bitcoin", "crypto", "etf",
            "wall street", "nasdaq", "s&p", "ftse", "nikkei", "nifty", "ipo",
        ),
    ),
    (
        "geopolitics-finance",
        (
            "sanction", "sanctions", "tariff", "trade war", "war", "conflict", "ceasefire",
            "election", "embargo", "export controls", "geopolitical", "strait", "border",
        ),
    ),
    (
        "corporate-world",
        (
            "earnings", "profit", "revenue", "merger", "acquisition", "takeover", "bank",
            "lender", "insurer", "layoff", "job cuts", "ipo", "shareholder", "dividend",
            "company", "companies", "business", "airline", "automaker", "retailer",
        ),
    ),
    (
        "global-economy",
        (
            "gdp", "growth", "recession", "unemployment", "jobs", "payroll", "trade",
            "exports", "imports", "debt", "fiscal", "budget", "deficit", "consumer",
            "retail sales", "manufacturing", "pmi", "housing", "productivity", "forecast",
        ),
    ),
)

ASIA_REGIONS = {"china", "india", "japan", "south-korea", "southeast-asia", "oceania"}
EUROPE_AMERICAS_REGIONS = {
    "europe", "united-kingdom", "north-america", "latin-america",
}

ENTITY_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("federal-reserve", ("federal reserve", "the fed", "fomc")),
    ("ecb", ("european central bank", "ecb")),
    ("bank-of-england", ("bank of england", "boe")),
    ("bank-of-japan", ("bank of japan", "boj")),
    ("reserve-bank-of-india", ("reserve bank of india", "rbi")),
    ("pboc", ("people's bank of china", "pboc")),
    ("imf", ("international monetary fund", "imf")),
    ("world-bank", ("world bank",)),
    ("bis", ("bank for international settlements", "bis")),
    ("opec", ("opec",)),
    ("european-union", ("european union", "european commission", "eu ")),
    ("us-treasury", ("treasury", "yellen", "bessent")),
    ("nvidia", ("nvidia",)),
    ("apple", ("apple",)),
    ("microsoft", ("microsoft",)),
    ("alphabet", ("alphabet", "google")),
    ("amazon", ("amazon",)),
    ("meta", ("meta platforms",)),
    ("tesla", ("tesla",)),
    ("openai", ("openai",)),
    ("jpmorgan", ("jpmorgan", "jp morgan")),
    ("goldman-sachs", ("goldman sachs",)),
    ("blackrock", ("blackrock",)),
    ("hsbc", ("hsbc",)),
    ("deutsche-bank", ("deutsche bank",)),
    ("ubs", ("ubs",)),
)

COMPANY_ENTITY_IDS = frozenset(
    {
        "nvidia", "apple", "microsoft", "alphabet", "amazon", "meta", "tesla", "openai",
        "jpmorgan", "goldman-sachs", "blackrock", "hsbc", "deutsche-bank", "ubs",
    }
)

TOPIC_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("inflation", ("inflation", "cpi", "consumer prices", "price growth")),
    ("interest-rates", ("interest rate", "rate cut", "rate hike", "policy rate", "yield")),
    ("growth", ("gdp", "growth", "recession", "expansion")),
    ("employment", ("unemployment", "jobs", "payroll", "hiring", "layoffs")),
    ("trade", ("trade", "tariff", "exports", "imports", "customs")),
    ("debt", ("debt", "deficit", "borrowing", "fiscal")),
    ("banking", ("bank", "lender", "deposit", "credit", "loan")),
    ("markets", ("stocks", "equities", "shares", "bond", "market", "index")),
    ("commodities", ("oil", "gold", "copper", "gas", "commodity")),
    ("energy", ("energy", "oil", "gas", "power", "electricity")),
    ("crypto", ("bitcoin", "crypto", "stablecoin", "token")),
    ("regulation", ("regulator", "regulation", "rule", "supervision", "sec ")),
    ("geopolitics", ("war", "sanction", "conflict", "election", "tariff")),
    ("health", ("pandemic", "outbreak", "virus", "health emergency", "who ")),
)

#: Words that make an item financially relevant when no section keyword fires.
FINANCE_GATE = (
    "economy", "economic", "finance", "financial", "market", "investor", "trade", "bank",
    "company", "earnings", "revenue", "profit", "price", "cost", "tax", "budget", "debt",
    "currency", "inflation", "rate", "growth", "jobs", "employment", "industry", "business",
    "stock", "share", "bond", "commodity", "oil", "gold", "dollar", "euro", "yuan", "rupee",
    "central bank", "policy", "regulator", "tariff", "sanction", "exports", "imports",
    "gdp", "fiscal", "monetary", "credit", "lending", "housing", "manufacturing", "energy",
)

#: An item that only matches these is general news, not financial intelligence.
NON_FINANCIAL = (
    "football", "soccer", "cricket", "tennis", "olympic", "celebrity", "movie", "film",
    "music", "recipe", "weather forecast", "horoscope", "royal family",
)

_WORD_CACHE: dict[str, re.Pattern[str]] = {}


def _contains(text: str, term: str) -> bool:
    pattern = _WORD_CACHE.get(term)
    if pattern is None:
        escaped = re.escape(term.strip())
        pattern = re.compile(rf"(?<![\w]){escaped}(?![\w])", re.IGNORECASE)
        _WORD_CACHE[term] = pattern
    return bool(pattern.search(text))


def _first_match(text: str, table: tuple[tuple[str, tuple[str, ...]], ...]) -> str | None:
    for key, terms in table:
        if any(_contains(text, term) for term in terms):
            return key
    return None


def financial_relevance(text: str) -> float:
    """0.0 to 1.0; below 0.25 the item is discarded."""
    if any(_contains(text, term) for term in NON_FINANCIAL):
        return 0.0
    section = _first_match(text, SECTION_KEYWORDS)
    gate_hits = sum(1 for term in FINANCE_GATE if _contains(text, term))
    if section and gate_hits:
        return min(1.0, 0.55 + 0.07 * min(gate_hits, 6))
    if section:
        return 0.45
    if gate_hits >= 2:
        return min(0.75, 0.25 + 0.12 * gate_hits)
    if gate_hits == 1:
        return 0.3
    return 0.0


ROUTINE_PATTERNS = (
    "auction", "tender", "result of the", "minutes of the", "meeting calendar",
    "holiday", "appointments", "notification", "circular", "list of", "vacancy",
    "statistics release schedule", "survey of", "for the month of", "press release",
    "consultation paper", "call for papers", "award", "tender notice",
)

LOW_VALUE_PATTERNS = (
    "gold rate", "silver rate", "petrol price", "diesel price", "stock market today",
    "sensex today", "nifty today", "market wrap", "closing bell", "top gainers",
    "top losers", "stocks to watch", "personal finance", "how to", "why you should",
)


@dataclass
class Classification:
    region: str
    section: str
    topics: list[str] = field(default_factory=list)
    entities: list[str] = field(default_factory=list)
    relevance: float = 0.0
    is_health_crisis: bool = False
    routine: bool = False

    def as_dict(self) -> dict[str, object]:
        return {
            "region": self.region,
            "section": self.section,
            "topics": self.topics,
            "entities": self.entities,
            "relevance": round(self.relevance, 3),
            "isHealthCrisis": self.is_health_crisis,
            "routine": self.routine,
        }


def detect_region(text: str, declared: str = "global") -> str:
    """Public, deterministic region detection used by research too."""
    detected = _first_match(text, REGION_KEYWORDS)
    if detected:
        return detected
    return declared or "global"


def _region_for(text: str, declared: str) -> str:
    return detect_region(text, declared)


def _section_for(text: str, region: str, relevance: float) -> str:
    detected = _first_match(text, SECTION_KEYWORDS)
    if detected:
        return detected
    if region in ASIA_REGIONS:
        return "asia-emerging"
    if region in EUROPE_AMERICAS_REGIONS:
        return "europe-americas"
    # A financially relevant item with no stronger signal belongs in the brief.
    return "global-brief" if relevance >= 0.45 else "global-economy"


def classify(item: FeedItem) -> Classification:
    text = f"{item.title}. {item.summary}"
    region = _region_for(text, item.region)
    relevance = financial_relevance(text)
    section = _section_for(text, region, relevance)
    topics = [key for key, terms in TOPIC_KEYWORDS if any(_contains(text, t) for t in terms)]
    entities = [key for key, terms in ENTITY_KEYWORDS if any(_contains(text, t) for t in terms)]
    # A named company is a stronger section signal than a generic regional
    # fallback: a chief-executive story about Nvidia belongs to Corporate World,
    # not to a continental desk. Market and central-bank signals still win.
    if section in ("europe-americas", "asia-emerging", "global-economy") and any(
        entity in COMPANY_ENTITY_IDS for entity in entities
    ):
        section = "corporate-world"
    health = any(_contains(text, t) for t in ("pandemic", "outbreak", "epidemic", "health emergency"))
    lowered = text.lower()
    routine = any(pattern in lowered for pattern in ROUTINE_PATTERNS) or any(
        pattern in lowered for pattern in LOW_VALUE_PATTERNS
    )
    return Classification(
        region=region,
        section=section,
        topics=topics[:6],
        entities=entities[:8],
        relevance=relevance,
        is_health_crisis=health,
        routine=routine,
    )
