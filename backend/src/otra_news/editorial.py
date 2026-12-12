"""Deterministic OTRA Times edition builder.

Input: deduplicated, classified and ranked source reports plus OTRA's published
snapshot. Output: one validated edition object.

Editorial rules enforced here:

* Every factual sentence is attributable to the lead source's own headline and
  summary, or to a dated OTRA observation. The builder never invents a number.
* The edition is original analysis, not republished copy. Summaries are quoted
  or closely paraphrased with the publisher credited and linked.
* A story is labelled ``reported`` unless an official source issued it or at
  least two independent domains carried it.
* Empty sections are omitted; the current edition is never padded to hit a
  target count.

The model is not required. An optional writer can replace the deterministic
prose later, but the edition structure, scoring and source links stay identical.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from otra_ai.snapshot import SnapshotView, SeriesView

from .cluster import StoryCluster
from .rank import RankedCluster, rank_clusters
from .sources import SECTION_DECKS, SECTION_TITLES

CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "historical_events.json"

MAX_BRIEFS = 30
MAX_FEATURES = 7
BRIEF_WINDOW_HOURS = 96

#: Primary section quotas. They are editorial targets, never a licence to pad.
SECTION_QUOTA = {
    "global-brief": 6,
    "world-markets": 5,
    "central-banks": 4,
    "global-economy": 4,
    "corporate-world": 4,
    "asia-emerging": 4,
    "europe-americas": 3,
    "energy-commodities": 3,
    "geopolitics-finance": 3,
}

#: Section -> OTRA series used to connect news with intelligence.
SECTION_SERIES = {
    "world-markets": ("mkt.us10y", "mkt.dxy", "mkt.wti", "crypto.bitcoin"),
    "central-banks": ("us.policy_rate_monthly", "us.cpi_yoy", "ea20.hicp_inflation"),
    "global-economy": ("us.gdp_growth", "us.unemployment", "us.current_account"),
    "corporate-world": ("us.credit_to_gdp", "mkt.us10y"),
    "asia-emerging": ("cn.gdp_growth", "in.gdp_growth", "jp.gdp_growth", "in.inflation"),
    "europe-americas": ("de.gdp_growth", "gb.gdp_growth", "us.gdp_growth"),
    "energy-commodities": ("mkt.wti",),
    "geopolitics-finance": ("mkt.dxy", "mkt.wti"),
}

TOPIC_SERIES = {
    "inflation": "us.cpi_yoy",
    "interest-rates": "us.policy_rate_monthly",
    "growth": "us.gdp_growth",
    "employment": "us.unemployment",
    "commodities": "mkt.wti",
    "energy": "mkt.wti",
    "markets": "mkt.us10y",
    "crypto": "crypto.bitcoin",
    "trade": "us.current_account",
    "debt": "us.credit_to_gdp",
}

#: Region-appropriate replacements for the US-centric defaults above. A rupee
#: story must not be illustrated with the US federal funds rate: a chart that
#: is merely available is worse than no chart.
REGION_TOPIC_SERIES = {
    "united-kingdom": {
        "inflation": "gb.inflation",
        "growth": "gb.gdp_growth",
        "employment": "gb.unemployment",
        "trade": "gb.current_account",
        "debt": "gb.credit_to_gdp",
    },
    "india": {
        "inflation": "in.inflation",
        "growth": "in.gdp_growth",
        "employment": "in.unemployment",
        "trade": "in.current_account",
        "debt": "in.credit_to_gdp",
    },
    "china": {
        "inflation": "cn.inflation",
        "growth": "cn.gdp_growth",
        "employment": "cn.unemployment",
        "trade": "cn.current_account",
        "debt": "cn.credit_to_gdp",
    },
    "japan": {
        "inflation": "jp.inflation",
        "growth": "jp.gdp_growth",
        "employment": "jp.unemployment",
        "trade": "jp.current_account",
        "debt": "jp.credit_to_gdp",
    },
    "europe": {"inflation": "ea20.hicp_inflation"},
}


def _series_for_topic(topic: str, region: str) -> str | None:
    """Return a dated series the story's own region can defend.

    Market series (``mkt.*``) are global instruments and travel; national
    statistical series do not. This keeps a domestic US indicator off a story
    about another economy while still allowing WTI on an energy story.
    """
    override = REGION_TOPIC_SERIES.get(region, {}).get(topic)
    if override:
        return override
    default = TOPIC_SERIES.get(topic)
    if default is None:
        return None
    if default.startswith("mkt."):
        # Energy, metals and crypto are world prices, so their series travel
        # with the topic. Equity/rate benchmarks stay in their home market.
        if topic in ("commodities", "energy", "crypto"):
            return default
        if region in ("north-america", "global", "united-kingdom", "europe"):
            return default
        return None
    if region in ("north-america", "global"):
        return default
    return None


TOPIC_EVENTS = {
    "inflation": ["inflation-cycle", "great-inflation"],
    "interest-rates": ["volcker-shock", "inflation-cycle"],
    "growth": ["global-financial-crisis", "great-depression"],
    "employment": ["great-depression", "global-financial-crisis"],
    "commodities": ["oil-shock"],
    "energy": ["oil-shock"],
    "markets": ["black-monday", "dot-com"],
    "crypto": ["banking-stress"],
    "banking": ["banking-stress", "global-financial-crisis"],
    "debt": ["latin-america-debt", "eurozone-debt"],
    "geopolitics": ["oil-shock"],
    "health": ["covid-crash", "spanish-flu"],
    "regulation": ["global-financial-crisis"],
}

ECONOMY_FOR_REGION = {
    "north-america": "united-states",
    "united-kingdom": "united-kingdom",
    "europe": "eurozone",
    "china": "china",
    "india": "india",
    "japan": "japan",
    "latin-america": "united-states",
    "africa": "united-states",
    "middle-east": "united-states",
    "southeast-asia": "china",
    "oceania": "united-states",
    "global": "united-states",
}

SECTION_WHY = {
    "world-markets": "Prices aggregate expectations about growth, inflation, policy and liquidity. A move in one market becomes informative only when it is read alongside the others: rates set the discount rate, currencies redistribute cross-border returns, and credit spreads price default risk.",
    "central-banks": "Monetary policy reaches the economy through funding costs, credit availability, exchange rates and expectations. A decision matters less as a single number than as a signal about the reaction function and the conditions under which it would change.",
    "global-economy": "Growth, employment and trade are linked through income and demand. A single release rarely settles the outlook; its importance lies in whether it confirms or contradicts the direction of the other published indicators.",
    "corporate-world": "Corporate results transmit policy and demand conditions into hiring, investment and credit quality. Earnings also reveal which firms can pass through costs and which depend on continued refinancing.",
    "asia-emerging": "Emerging economies carry currency, maturity and external-financing exposures that amplify global rate and trade shocks. Domestic policy space depends on reserves, inflation and the structure of external liabilities.",
    "europe-americas": "Regional outcomes diverge because funding structures, fiscal capacity and exposure to energy and trade differ. Aggregate figures can conceal that divergence.",
    "energy-commodities": "Energy and commodity prices enter production costs, household budgets and inflation measures. Supply shocks create a policy trade-off between stabilising activity and containing prices.",
    "geopolitics-finance": "Geopolitical events matter financially when they change access to trade, energy, capital or payment systems. The transmission is through risk premia, supply and the cost of insurance, not through headlines alone.",
    "global-brief": "The significance of a development depends on its transmission channel: funding, demand, supply, expectations or policy. OTRA connects each report to the dated indicators that can test that channel.",
}

SECTION_WATCH = {
    "world-markets": "Watch the direction of policy-rate expectations, the shape of the yield curve and whether credit spreads confirm the move in equities.",
    "central-banks": "Watch the next inflation release, the policy statement's language and the market-implied path for rates.",
    "global-economy": "Watch the next employment, inflation and activity releases for confirmation, and distinguish monthly noise from a change in trend.",
    "corporate-world": "Watch credit conditions, refinancing schedules and whether earnings revisions broaden beyond the largest firms.",
    "asia-emerging": "Watch reserves, currency pressure and external financing costs, which determine how long domestic policy can remain independent.",
    "europe-americas": "Watch the divergence between regional inflation and growth, and whether fiscal capacity is sufficient to absorb the next shock.",
    "energy-commodities": "Watch inventories, supply disruptions and the pass-through into consumer prices and household real incomes.",
    "geopolitics-finance": "Watch sanctions implementation, shipping and insurance costs, and whether energy or trade flows are physically disrupted.",
    "global-brief": "Watch whether the development is confirmed by an independent source and by the next dated OTRA observation.",
}

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")
_SAFE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _clean(value: str, limit: int = 700) -> str:
    return re.sub(r"\s+", " ", _SAFE.sub(" ", value or "")).strip()[:limit]


def _slug(title: str, suffix: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:70]
    return f"{base or 'story'}-{suffix}"


def _fmt_number(value: float) -> str:
    if abs(value) >= 1000:
        return f"{value:,.0f}"
    if abs(value) >= 100:
        return f"{value:,.1f}"
    return f"{value:,.2f}".rstrip("0").rstrip(".")


def _fmt_unit(view: SeriesView, value: float) -> str:
    unit = view.unit or ""
    if unit in ("%", "index"):
        return f"{_fmt_number(value)}{'%' if unit == '%' else ''}"
    return f"{_fmt_number(value)} {unit}".strip()


def _delta_sentence(view: SeriesView) -> str:
    if view.latest_value is None or view.previous_value is None:
        return ""
    change = view.latest_value - view.previous_value
    if abs(change) < 1e-9:
        return "unchanged from the previous observation"
    direction = "higher" if change > 0 else "lower"
    return f"{direction} by {_fmt_number(abs(change))} from the previous observation"


def load_events() -> list[dict[str, Any]]:
    try:
        payload = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [event for event in payload.get("events") or [] if isinstance(event, dict)]


def _event_map() -> dict[str, dict[str, Any]]:
    return {str(event.get("id")): event for event in load_events() if event.get("id")}


def _indicator(view: SeriesView | None, label_override: str | None = None) -> dict[str, Any] | None:
    if view is None or view.latest_date is None or view.latest_value is None:
        return None
    return {
        "seriesId": view.id,
        "label": label_override or view.label,
        "value": view.latest_value,
        "formatted": _fmt_unit(view, view.latest_value),
        "unit": view.unit,
        "date": view.latest_date,
        "sources": list(view.source_ids),
        "frequency": view.native_frequency,
    }


def _chart_for(
    cluster: StoryCluster, snapshot: SnapshotView, *, limit: int = 30
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """Pick a defensible chart. Returns (chart, data points)."""
    topics = [topic for raw in cluster.items for topic in raw.classification.topics]
    # A chart is justified only when the story's own topics map to a dated
    # series. A generic corporate or geopolitical story gets no decorative line.
    series_ids: list[str] = []
    for topic in topics:
        series_id = _series_for_topic(topic, cluster.lead.classification.region)
        if series_id and series_id not in series_ids:
            series_ids.append(series_id)

    views = [snapshot.series(series_id) for series_id in series_ids]
    views = [view for view in views if view is not None and view.points]
    if not views:
        return None, []
    view = max(views, key=lambda item: item.observations)
    points = [point for point in view.window(limit) if point["status"] in ("observed", "revised")]
    if len(points) < 4:
        return None, []

    points_out = [
        {"date": point["date"], "value": point["value"]}
        for point in points
        if isinstance(point.get("value"), float)
    ]
    chart = {
        "title": f"{view.label} · {view.unit}",
        "subtitle": f"{view.label} · {view.unit} · last observation {view.latest_date}",
        "unit": view.unit,
        "seriesId": view.id,
        "source": ", ".join(view.source_ids),
        "latestDate": view.latest_date,
        "points": points_out,
        "note": (
            "OTRA published observations, not a live price feed. "
            "The news event is not the cause of the full historical path."
        ),
    }
    return chart, [
        {
            "label": view.label,
            "value": view.latest_value,
            "unit": view.unit,
            "date": view.latest_date,
            "source": ", ".join(view.source_ids),
        }
    ]


def _related(cluster: StoryCluster, snapshot: SnapshotView) -> dict[str, Any]:
    lead = cluster.lead
    classification = lead.classification
    events = _event_map()
    event_ids: list[str] = []
    for topic in classification.topics:
        for event_id in TOPIC_EVENTS.get(topic, ()):
            if event_id in events and event_id not in event_ids:
                event_ids.append(event_id)
    if classification.section == "central-banks" and "inflation-cycle" not in event_ids:
        event_ids.append("inflation-cycle")

    series_ids: list[str] = []
    for topic in classification.topics:
        series_id = _series_for_topic(topic, classification.region)
        if series_id and snapshot.series(series_id) is not None:
            series_ids.append(series_id)
    for series_id in SECTION_SERIES.get(classification.section, ()):
        if snapshot.series(series_id) is not None and series_id not in series_ids:
            series_ids.append(series_id)

    economy = ECONOMY_FOR_REGION.get(classification.region, "united-states")
    return {
        "series": series_ids[:4],
        "events": event_ids[:3],
        "economy": economy,
        "market": "us-10y" if "mkt.us10y" in series_ids else "sp-500",
        "region": classification.region,
    }


def _sources(cluster: StoryCluster) -> list[dict[str, Any]]:
    # One entry per domain, preferring the official or earliest report.
    selected: dict[str, Any] = {}
    for raw in sorted(cluster.items, key=lambda item: (item.item.tier, item.item.published_at)):
        try:
            from urllib.parse import urlsplit

            domain = urlsplit(raw.canonical_url).hostname or raw.item.source_id
        except ValueError:
            domain = raw.item.source_id
        if domain in selected:
            continue
        selected[domain] = {
            "sourceId": raw.item.source_id,
            "name": raw.item.source_name,
            "title": raw.item.title,
            "url": raw.item.url,
            "publishedAt": raw.item.published_at.isoformat(),
            "retrievedAt": raw.item.retrieved_at.isoformat(),
            "tier": raw.item.tier,
            "official": raw.item.official,
        }
    return list(selected.values())[:6]


def _confidence(cluster: StoryCluster) -> str:
    domains = len({domain for domain in cluster.domains if domain})
    if cluster.official:
        return "official"
    if domains >= 2:
        return "corroborated"
    return "reported"


def _data_paragraph(
    cluster: StoryCluster, snapshot: SnapshotView, related: dict[str, Any]
) -> str:
    parts: list[str] = []
    for series_id in related["series"][:2]:
        view = snapshot.series(series_id)
        indicator = _indicator(view)
        if indicator is None:
            continue
        change = _delta_sentence(view) if view is not None else ""
        piece = (
            f"OTRA's published {indicator['label']} stood at {indicator['formatted']} "
            f"on {indicator['date']} ({', '.join(indicator['sources'])}"
            f"{'; ' + change if change else ''})."
        )
        if piece not in parts:
            parts.append(piece)
    if not parts:
        return (
            "OTRA does not publish a dated series that directly measures this development, "
            "so no numerical estimate is attached to it."
        )
    return " ".join(parts)


def _feature_paragraphs(
    cluster: StoryCluster,
    snapshot: SnapshotView,
    related: dict[str, Any],
    *,
    sources: list[dict[str, Any]],
    events: list[dict[str, Any]],
) -> list[str]:
    lead = cluster.lead
    classification = lead.classification
    summary = _clean(lead.item.summary, 900)
    paragraphs: list[str] = []

    opening = f"{lead.item.source_name} reported on {lead.item.published_at.date().isoformat()} that {lead.item.title.rstrip('.')}."
    if summary and summary.lower() not in lead.item.title.lower():
        opening += f" The publisher's summary states: “{summary}”"
    paragraphs.append(opening)

    if len(sources) > 1:
        others = ", ".join(source["name"] for source in sources[1:4])
        paragraphs.append(
            f"The same development was carried by {others}. OTRA groups reports that describe the same event "
            "so that repetition is not mistaken for independent confirmation. The sources remain separately "
            "attributed, and no claim is treated as established merely because several outlets repeated it."
        )
    else:
        paragraphs.append(
            f"At the time of this edition, OTRA had not found an independent second report describing the same "
            f"event. The item is therefore labelled {_confidence(cluster)}, not corroborated."
        )

    paragraphs.append(SECTION_WHY.get(classification.section, SECTION_WHY["global-brief"]))
    paragraphs.append(_data_paragraph(cluster, snapshot, related))

    if events:
        event = events[0]
        paragraphs.append(
            f"Historical context: {event.get('title')} ({event.get('start')} to {event.get('end')}). "
            f"{_clean(str(event.get('summary') or ''), 320)} "
            "The comparison is about mechanism, not a forecast that the same path will repeat."
        )

    paragraphs.append(
        "OTRA's interpretation: the report is relevant because it bears on "
        f"{', '.join(classification.topics[:3]) or 'the financial system'}. That is an analytical judgement, "
        "not a measured fact, and it should be tested against the dated series linked below."
    )
    return [paragraph for paragraph in paragraphs if paragraph.strip()]


def _brief_paragraphs(
    cluster: StoryCluster, snapshot: SnapshotView, related: dict[str, Any]
) -> list[str]:
    lead = cluster.lead
    summary = _clean(lead.item.summary, 500)
    first = f"{lead.item.source_name} reports: {lead.item.title.rstrip('.')}."
    if summary and summary.lower() not in lead.item.title.lower():
        first += f" {summary}"
    section = lead.classification.section
    return [
        first,
        SECTION_WHY.get(section, SECTION_WHY["global-brief"]),
        _data_paragraph(cluster, snapshot, related),
        SECTION_WATCH.get(section, SECTION_WATCH["global-brief"]),
    ]


def _story(
    ranked: RankedCluster,
    snapshot: SnapshotView,
    *,
    section: str,
    kind: str,
    published_at: datetime,
) -> dict[str, Any]:
    cluster = ranked.cluster
    lead = cluster.lead
    sources = _sources(cluster)
    related = _related(cluster, snapshot)
    events = _event_map()
    related_events = [events[event_id] for event_id in related["events"] if event_id in events]
    chart, data_points = _chart_for(cluster, snapshot)
    if not data_points:
        # Even without a chart, the article can still link to the dated value.
        for series_id in related["series"][:2]:
            indicator = _indicator(snapshot.series(series_id))
            if indicator:
                data_points.append(
                    {
                        "label": indicator["label"],
                        "value": indicator["value"],
                        "unit": indicator["unit"],
                        "date": indicator["date"],
                        "source": ", ".join(indicator["sources"]),
                    }
                )
    paragraphs = (
        _feature_paragraphs(
            cluster, snapshot, related, sources=sources, events=related_events
        )
        if kind == "feature"
        else _brief_paragraphs(cluster, snapshot, related)
    )
    deck = _clean(lead.item.summary, 220) or (
        f"{lead.item.source_name} report, connected to OTRA's dated indicators."
    )
    story_id = _slug(lead.item.title, cluster.id)
    full_text = " ".join([lead.item.title, deck, *paragraphs])
    return {
        "id": story_id,
        "slug": story_id,
        "headline": _clean(lead.item.title, 300),
        "deck": deck,
        "section": section,
        "sectionTitle": SECTION_TITLES.get(section, section),
        "kind": kind,
        "type": "Analysis" if kind == "feature" else ("Official release" if cluster.official else "News brief"),
        "region": lead.classification.region,
        "topics": lead.classification.topics,
        "entities": lead.classification.entities,
        "publishedAt": lead.item.published_at.isoformat(),
        "updatedAt": (cluster.last_published or lead.item.published_at).isoformat(),
        "retrievedAt": lead.item.retrieved_at.isoformat(),
        "firstSeenAt": (cluster.first_published or lead.item.published_at).isoformat(),
        "wordCount": len(full_text.split()),
        "summary": _clean(lead.item.summary, 700),
        "paragraphs": paragraphs,
        "whatHappened": paragraphs[0],
        "whyItMatters": SECTION_WHY.get(section, SECTION_WHY["global-brief"]),
        "context": paragraphs[-1],
        "confidence": _confidence(cluster),
        "sources": sources,
        "related": related,
        "chart": chart,
        "dataPoints": data_points,
        "score": ranked.score,
        "ranking": ranked.components,
        "publishedInEdition": published_at.isoformat(),
    }


def _select(
    ranked: list[RankedCluster], *, now: datetime
) -> tuple[list[RankedCluster], list[RankedCluster]]:
    cutoff = now - timedelta(hours=BRIEF_WINDOW_HOURS)
    eligible = [
        item
        for item in ranked
        if item.cluster.last_published is not None
        and item.cluster.last_published >= cutoff
        and item.cluster.lead.classification.relevance >= 0.25
    ]
    def feature_quality(item: RankedCluster) -> bool:
        if item.components.get("routine"):
            return False
        significance = float(item.components.get("significance") or 0)
        domains = int(item.components.get("independentSources") or 0)
        authority = float(item.components.get("authority") or 0)
        # A feature needs a real mechanism: official macro content, a materially
        # significant event, or independent corroboration of a relevant story.
        return (
            (item.cluster.official and significance >= 0.06)
            or significance >= 0.14
            or (domains >= 3 and authority >= 0.6)
        )

    features: list[RankedCluster] = []
    used_sections: set[str] = set()
    for item in eligible:
        if len(features) >= MAX_FEATURES:
            break
        if not feature_quality(item):
            continue
        section = item.cluster.lead.classification.section
        # Prefer one feature per section so the edition is not a single-desk paper.
        if section in used_sections:
            continue
        features.append(item)
        used_sections.add(section)

    # If the news day does not support five features, do not invent depth. Use
    # the strongest remaining non-routine stories, still one per section.
    if len(features) < 5:
        for item in eligible:
            if len(features) >= 5:
                break
            if item in features or item.components.get("routine"):
                continue
            section = item.cluster.lead.classification.section
            if section in used_sections:
                continue
            features.append(item)
            used_sections.add(section)

    feature_ids = {item.cluster.id for item in features}
    briefs = [item for item in eligible if item.cluster.id not in feature_ids][:MAX_BRIEFS]
    return features, briefs


def _assign_sections(
    briefs: list[RankedCluster],
) -> dict[str, list[RankedCluster]]:
    assigned: dict[str, list[RankedCluster]] = {}
    counts = {section: 0 for section in SECTION_QUOTA}
    overflow: list[RankedCluster] = []
    for item in briefs:
        section = item.cluster.lead.classification.section
        quota = SECTION_QUOTA.get(section, 3)
        if section in counts and counts[section] < quota:
            assigned.setdefault(section, []).append(item)
            counts[section] += 1
        else:
            overflow.append(item)
    # Distribute overflow into sections with remaining space, then the brief.
    for item in overflow:
        for section, quota in SECTION_QUOTA.items():
            if counts[section] < quota:
                assigned.setdefault(section, []).append(item)
                counts[section] += 1
                break
        else:
            if len(assigned.setdefault("global-brief", [])) < SECTION_QUOTA["global-brief"] + 4:
                assigned["global-brief"].append(item)
    return assigned


def _editorial(
    features: list[RankedCluster],
    briefs: list[RankedCluster],
    snapshot: SnapshotView,
    *,
    published_at: datetime,
) -> tuple[str, list[dict[str, str]]]:
    top = [item.cluster.lead.item for item in (features + briefs)[:4]]
    lines: list[str] = []
    if top:
        lines.append(
            "This edition leads with "
            + "; ".join(f"“{item.title}” ({item.source_name})" for item in top[:3])
            + "."
        )
    else:
        lines.append(
            "No sufficiently recent, financially relevant report passed OTRA's source and relevance checks "
            "for this edition."
        )
    indicators: list[str] = []
    for series_id in ("us.cpi_yoy", "us.policy_rate_monthly", "us.unemployment", "mkt.wti"):
        view = snapshot.series(series_id)
        indicator = _indicator(view)
        if indicator:
            indicators.append(f"{indicator['label']} at {indicator['formatted']} ({indicator['date']})")
    if indicators:
        lines.append("The dated OTRA record used for context: " + "; ".join(indicators) + ".")
    lines.append(
        "Reporting is grouped by event, and every item keeps its publisher, publication time and link. "
        "Where a development has only one source, the edition says so."
    )
    closing = [
        {
            "title": "What the edition establishes",
            "body": lines[0] if lines else "",
        },
        {
            "title": "What the data can test",
            "body": lines[1] if len(lines) > 1 else "No dated indicator was available for this edition.",
        },
        {
            "title": "What remains uncertain",
            "body": "News reports describe what was said or observed at a point in time. They do not establish causation, and a dated snapshot is not a live feed.",
        },
    ]
    return " ".join(lines), closing


def _data_desk(snapshot: SnapshotView) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for series_id in (
        "us.cpi_yoy",
        "us.policy_rate_monthly",
        "us.unemployment",
        "us.gdp_growth",
        "mkt.us10y",
        "mkt.dxy",
        "mkt.wti",
        "crypto.bitcoin",
        "ea20.hicp_inflation",
        "in.gdp_growth",
        "cn.gdp_growth",
        "jp.gdp_growth",
    ):
        view = snapshot.series(series_id)
        indicator = _indicator(view)
        if indicator:
            indicator["freshness"] = snapshot.series_freshness(series_id)
            rows.append(indicator)
    return rows


def edition_word_count(edition: dict[str, Any]) -> int:
    words = 0
    words += len(str(edition.get("editorBriefing") or "").split())
    for story in edition.get("stories") or []:
        words += len(str(story.get("headline") or "").split())
        words += len(str(story.get("deck") or "").split())
        words += sum(len(str(paragraph).split()) for paragraph in story.get("paragraphs") or [])
    for block in edition.get("closingView") or []:
        words += len(str(block.get("body") or "").split())
    return words


def validate_edition(edition: dict[str, Any], *, min_words: int = 1200) -> list[str]:
    problems: list[str] = []
    if not edition.get("id") or not edition.get("publishedAt"):
        problems.append("edition id or publishedAt is missing")
    stories = edition.get("stories")
    if not isinstance(stories, list) or not stories:
        problems.append("edition has no stories")
        return problems
    seen_slugs: set[str] = set()
    for story in stories:
        slug = story.get("slug")
        if not slug or slug in seen_slugs:
            problems.append(f"duplicate or missing slug: {slug}")
        seen_slugs.add(str(slug))
        if not story.get("headline") or not story.get("paragraphs"):
            problems.append(f"story {slug} has no headline or body")
        sources = story.get("sources") or []
        if not sources:
            problems.append(f"story {slug} has no sources")
        story_urls: set[str] = set()
        for source in sources:
            url = str(source.get("url") or "")
            if not url.startswith(("http://", "https://")):
                problems.append(f"story {slug} has an invalid source URL")
            if url in story_urls:
                problems.append(f"story {slug} repeats a source URL")
            story_urls.add(url)
            if not source.get("publishedAt"):
                problems.append(f"story {slug} source has no publication date")
        for point in (story.get("chart") or {}).get("points") or []:
            if not isinstance(point.get("value"), (int, float)):
                problems.append(f"story {slug} chart has a non-numeric value")
        if int(story.get("wordCount") or 0) <= 0:
            problems.append(f"story {slug} has no word count")
        image = story.get("image")
        if image is not None:
            if not isinstance(image, dict):
                problems.append(f"story {slug} has an invalid image object")
            else:
                if image.get("provider") != "Wikimedia Commons":
                    problems.append(f"story {slug} image is not from Wikimedia Commons")
                if not str(image.get("url") or "").startswith("https://upload.wikimedia.org/"):
                    problems.append(f"story {slug} image URL is not a Commons upload")
                if not str(image.get("sourceUrl") or "").startswith("https://commons.wikimedia.org/"):
                    problems.append(f"story {slug} image lacks a Commons source page")
                if not image.get("credit") or not image.get("license"):
                    problems.append(f"story {slug} image lacks attribution or licence")
                if not image.get("caption") or not image.get("alt"):
                    problems.append(f"story {slug} image lacks caption or alt text")
    sections = edition.get("sections") or []
    if not sections:
        problems.append("edition has no sections")
    known = set(SECTION_TITLES)
    for section in sections:
        if section.get("id") not in known:
            problems.append(f"unknown section id: {section.get('id')}")
    words = edition_word_count(edition)
    if words < min_words:
        problems.append(f"edition is below the editorial minimum ({words} < {min_words} words)")
    stats = edition.get("stats") or {}
    if int(stats.get("words") or 0) != words:
        problems.append("stats.words does not match the counted words")
    return problems


def build_edition(
    clusters: list[StoryCluster],
    snapshot: SnapshotView,
    *,
    edition_id: str,
    published_at: datetime | None = None,
    coverage_date: str | None = None,
    feed_status: list[dict[str, Any]] | None = None,
    min_words: int = 1200,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Build a validated edition. Raises ValueError if the result is not usable."""
    now = now or datetime.now(timezone.utc)
    published_at = published_at or now
    ranked = rank_clusters(clusters, now=now)
    features, briefs = _select(ranked, now=now)
    if not features and not briefs:
        raise ValueError("no eligible stories passed the source, date and relevance checks")

    assigned = _assign_sections(briefs)
    stories: list[dict[str, Any]] = []
    sections: list[dict[str, Any]] = []

    feature_items = features[:MAX_FEATURES]
    for item in feature_items:
        section = item.cluster.lead.classification.section
        stories.append(
            _story(item, snapshot, section=section, kind="feature", published_at=published_at)
        )

    for section, items in assigned.items():
        for item in items:
            stories.append(
                _story(item, snapshot, section=section, kind="brief", published_at=published_at)
            )

    # Stable, reading-order sections.
    order = [
        "global-brief",
        "world-markets",
        "central-banks",
        "global-economy",
        "corporate-world",
        "asia-emerging",
        "europe-americas",
        "energy-commodities",
        "geopolitics-finance",
        "deep-analysis",
        "data-desk",
        "closing-view",
    ]
    by_section: dict[str, list[str]] = {}
    for story in stories:
        by_section.setdefault(story["section"], []).append(story["id"])
    # Features are cross-listed in Deep Analysis: the same validated story is
    # reachable from the news desk and the analysis desk without duplicating it.
    by_section["deep-analysis"] = [
        story["id"] for story in stories if story.get("kind") == "feature"
    ]
    for section in order:
        ids = by_section.get(section, [])
        if not ids:
            continue
        sections.append(
            {
                "id": section,
                "title": SECTION_TITLES[section],
                "deck": SECTION_DECKS[section],
                "stories": ids,
            }
        )

    briefing, closing = _editorial(features, briefs, snapshot, published_at=published_at)
    data_desk = _data_desk(snapshot)
    sections.append(
        {
            "id": "data-desk",
            "title": SECTION_TITLES["data-desk"],
            "deck": SECTION_DECKS["data-desk"],
            "stories": [],
        }
    )
    sections.append(
        {
            "id": "closing-view",
            "title": SECTION_TITLES["closing-view"],
            "deck": SECTION_DECKS["closing-view"],
            "stories": [],
        }
    )

    sources_count = len(
        {str(source.get("url")) for story in stories for source in story.get("sources") or []}
    )
    edition = {
        "schemaVersion": 1,
        "kind": "live",
        "id": edition_id,
        "coverageDate": coverage_date or published_at.date().isoformat(),
        "publishedAt": published_at.isoformat(),
        "updatedAt": published_at.isoformat(),
        "version": 1,
        "status": "current",
        "masthead": "The OTRA Times",
        "editorBriefing": briefing,
        "closingView": closing,
        "sections": sections,
        "stories": stories,
        "dataDesk": data_desk,
        "provenance": {
            "generatedBy": "otra_news.deterministic",
            "generatedAt": now.isoformat(),
            "feeds": feed_status or [],
            "snapshotGeneratedAt": snapshot.generated_at,
            "snapshotDigest": snapshot.digest,
        },
        "stats": {
            "stories": len(stories),
            "features": len(feature_items),
            "briefs": len(stories) - len(feature_items),
            "sections": len([section for section in sections if section["id"] not in ("data-desk", "closing-view")]),
            "sources": sources_count,
            "words": 0,
        },
    }
    edition["stats"]["words"] = edition_word_count(edition)
    problems = validate_edition(edition, min_words=min_words)
    if problems:
        raise ValueError("edition validation failed: " + "; ".join(problems[:8]))
    return edition
