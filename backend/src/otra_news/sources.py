"""Verified, free RSS sources for OTRA Times and external research.

Every URL below was checked from the development environment. Only feeds that
serve machine-readable RSS/Atom are listed: an HTML page is never parsed as a
feed. None requires a credential or a paid subscription.

Editorial policy
----------------
OTRA stores the headline, link, publication time and the short summary the
publisher itself exposes in the feed. It does not copy article bodies. The
edition is original OTRA analysis written from those facts, with the publisher
credited and linked. Feeds that prohibit this kind of syndication are not used;
Google News search feeds are deliberately excluded because their terms limit
use to a personal feed reader.

Tier 1 is a primary/official institution (central bank, regulator, statistical
agency). Tier 2 is an established news organisation. Tier 3 is a specialist or
regional publication. The tier affects ranking and how a claim is labelled; it
never turns an item into a verified fact on its own.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class FeedSource:
    """One permitted RSS/Atom endpoint."""

    id: str
    name: str
    url: str
    tier: int
    region: str
    topics: tuple[str, ...] = ()
    official: bool = False
    #: Longest gap we tolerate before calling the feed stale in status output.
    max_age_hours: int = 72


OFFICIAL_FEEDS: tuple[FeedSource, ...] = (
    FeedSource(
        "federalreserve",
        "Federal Reserve Board",
        "https://www.federalreserve.gov/feeds/press_all.xml",
        1,
        "north-america",
        ("central-banks", "regulation", "banking", "policy-rate"),
        True,
    ),
    FeedSource(
        "ecb",
        "European Central Bank",
        "https://www.ecb.europa.eu/rss/press.html",
        1,
        "europe",
        ("central-banks", "monetary-policy", "inflation", "banking"),
        True,
    ),
    FeedSource(
        "bankofengland",
        "Bank of England",
        "https://www.bankofengland.co.uk/rss/news",
        1,
        "united-kingdom",
        ("central-banks", "monetary-policy", "financial-stability"),
        True,
    ),
    FeedSource(
        "bankofcanada",
        "Bank of Canada",
        "https://www.bankofcanada.ca/content_type/press-releases/feed/",
        1,
        "north-america",
        ("central-banks", "monetary-policy"),
        True,
    ),
    FeedSource(
        "boj",
        "Bank of Japan",
        "https://www.boj.or.jp/en/rss/whatsnew.xml",
        1,
        "japan",
        ("central-banks", "monetary-policy"),
        True,
    ),
    FeedSource(
        "rbi",
        "Reserve Bank of India",
        "https://www.rbi.org.in/pressreleases_rss.xml",
        1,
        "india",
        ("central-banks", "regulation", "banking", "monetary-policy"),
        True,
    ),
    FeedSource(
        "sec",
        "US Securities and Exchange Commission",
        "https://www.sec.gov/news/pressreleases.rss",
        1,
        "north-america",
        ("regulation", "markets", "corporate"),
        True,
    ),
    FeedSource(
        "eia",
        "US Energy Information Administration",
        "https://www.eia.gov/rss/todayinenergy.xml",
        1,
        "north-america",
        ("energy", "commodities", "oil"),
        True,
    ),
)

NEWS_FEEDS: tuple[FeedSource, ...] = (
    FeedSource(
        "bbc-business",
        "BBC Business",
        "https://feeds.bbci.co.uk/news/business/rss.xml",
        2,
        "global",
        ("markets", "economy", "companies"),
    ),
    FeedSource(
        "cnbc",
        "CNBC",
        "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=100003114",
        2,
        "north-america",
        ("markets", "companies", "central-banks"),
    ),
    FeedSource(
        "ft",
        "Financial Times",
        "https://www.ft.com/news-feed?format=rss",
        2,
        "global",
        ("markets", "economy", "companies", "policy"),
    ),
    FeedSource(
        "marketwatch",
        "MarketWatch",
        "https://feeds.content.dowjones.io/public/rss/mw_topstories",
        2,
        "north-america",
        ("markets", "companies"),
    ),
    FeedSource(
        "nyt-business",
        "The New York Times — Business",
        "https://rss.nytimes.com/services/xml/rss/nyt/Business.xml",
        2,
        "north-america",
        ("economy", "companies", "markets"),
    ),
    FeedSource(
        "guardian-business",
        "The Guardian — Business",
        "https://www.theguardian.com/uk/business/rss",
        2,
        "united-kingdom",
        ("economy", "companies", "policy"),
    ),
    FeedSource(
        "cbc-business",
        "CBC Business",
        "https://www.cbc.ca/webfeed/rss/rss-business",
        2,
        "north-america",
        ("economy", "companies"),
    ),
    FeedSource(
        "economic-times",
        "The Economic Times — Markets",
        "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms",
        2,
        "india",
        ("markets", "companies", "economy"),
    ),
    FeedSource(
        "hindu-businessline",
        "The Hindu BusinessLine — Markets",
        "https://www.thehindubusinessline.com/markets/feeder/default.rss",
        2,
        "india",
        ("markets", "companies", "economy"),
    ),
    FeedSource(
        "japan-times",
        "The Japan Times",
        "https://www.japantimes.co.jp/feed/",
        2,
        "japan",
        ("economy", "markets", "policy"),
    ),
    FeedSource(
        "straits-times",
        "The Straits Times — Business",
        "https://www.straitstimes.com/news/business/rss.xml",
        2,
        "southeast-asia",
        ("economy", "markets", "companies"),
    ),
    FeedSource(
        "bangkok-post",
        "Bangkok Post — Business",
        "https://www.bangkokpost.com/rss/data/business.xml",
        2,
        "southeast-asia",
        ("economy", "markets", "companies"),
    ),
    FeedSource(
        "al-jazeera",
        "Al Jazeera",
        "https://www.aljazeera.com/xml/rss/all.xml",
        2,
        "middle-east",
        ("geopolitics", "economy", "energy"),
    ),
    FeedSource(
        "moneyweb",
        "Moneyweb",
        "https://www.moneyweb.co.za/feed/",
        2,
        "africa",
        ("markets", "economy", "companies"),
    ),
    FeedSource(
        "africa-report",
        "The Africa Report",
        "https://www.theafricareport.com/feed/",
        2,
        "africa",
        ("economy", "policy", "companies"),
    ),
    FeedSource(
        "buenos-aires-times",
        "Buenos Aires Times",
        "https://batimes.com.ar/feed",
        2,
        "latin-america",
        ("economy", "markets", "policy"),
    ),
)

#: Every source the refresh loop fetches.
ALL_FEEDS: tuple[FeedSource, ...] = OFFICIAL_FEEDS + NEWS_FEEDS

FEEDS_BY_ID: dict[str, FeedSource] = {feed.id: feed for feed in ALL_FEEDS}

#: The editorial sections, in reading order. A story belongs to at most one
#: primary section; secondary topics remain attached for filtering.
SECTIONS: tuple[tuple[str, str, str], ...] = (
    ("global-brief", "The Global Brief", "What moved the world this edition."),
    ("world-markets", "World Markets", "Equities, bonds, currencies, commodities and crypto."),
    ("central-banks", "Central Banks & Monetary Policy", "Rate decisions, inflation, liquidity and policy."),
    ("global-economy", "Global Economy", "Growth, employment, trade, debt and recession risk."),
    ("corporate-world", "Corporate World", "Earnings, banks, deals and business."),
    ("asia-emerging", "Asia & Emerging Markets", "India, China, Japan, Southeast Asia and the emerging world."),
    ("europe-americas", "Europe & the Americas", "Regional economic and financial coverage."),
    ("energy-commodities", "Energy & Commodities", "Oil, gas, metals, gold and food."),
    ("geopolitics-finance", "Geopolitics & Finance", "Global developments with financial consequences."),
    ("deep-analysis", "Deep Analysis", "The mechanisms behind the headlines."),
    ("data-desk", "Data Desk", "Charts, indicators and key numbers from OTRA."),
    ("closing-view", "The Closing View", "The most important takeaways."),
)

SECTION_IDS = tuple(section[0] for section in SECTIONS)
SECTION_TITLES = {section[0]: section[1] for section in SECTIONS}
SECTION_DECKS = {section[0]: section[2] for section in SECTIONS}


def feeds_for_regions(regions: set[str] | None = None) -> tuple[FeedSource, ...]:
    """Official feeds first, then any news feed matching a region filter."""
    if not regions or "global" in regions:
        return ALL_FEEDS
    selected = [feed for feed in OFFICIAL_FEEDS if feed.region in regions]
    selected += [feed for feed in NEWS_FEEDS if feed.region in regions or feed.region == "global"]
    return tuple(selected)
