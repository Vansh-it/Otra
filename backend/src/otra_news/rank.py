"""Story ranking.

Importance is not popularity. A story's score combines:

* source authority (an official central-bank release outranks an aggregator),
* independent corroboration (distinct domains, capped so a wire syndicated ten
  times cannot dominate),
* recency (a 24-hour half-life),
* the classifier's financial relevance,
* event significance (rate decisions, emergencies, defaults, sanctions, large
  quantified amounts).

The weights are fixed and documented so an editor can audit a ranking instead
of guessing why a story appeared.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import datetime, timezone

from .cluster import StoryCluster

_TIER_WEIGHT = {1: 1.0, 2: 0.68, 3: 0.48}

SIGNIFICANCE_TERMS: tuple[tuple[str, float], ...] = (
    ("federal reserve", 0.10),
    ("european central bank", 0.10),
    ("bank of england", 0.08),
    ("bank of japan", 0.08),
    ("reserve bank of india", 0.08),
    ("monetary policy", 0.10),
    ("interest rate", 0.08),
    ("unemployment", 0.06),
    ("tariff", 0.10),
    ("sanction", 0.10),
    ("deficit", 0.07),
    ("debt", 0.05),
    ("earnings", 0.05),
    ("rate decision", 0.20),
    ("raises rates", 0.18),
    ("cuts rates", 0.18),
    ("emergency", 0.20),
    ("default", 0.16),
    ("crisis", 0.14),
    ("sanctions", 0.12),
    ("tariff", 0.10),
    ("recession", 0.14),
    ("bankruptcy", 0.14),
    ("bailout", 0.16),
    ("record high", 0.08),
    ("record low", 0.08),
    ("trillion", 0.10),
    ("billion", 0.04),
    ("central bank", 0.08),
    ("inflation", 0.06),
    ("jobs report", 0.08),
    ("gdp", 0.06),
)

_AMOUNT = re.compile(r"\b\d+(?:\.\d+)?\s*(?:trillion|billion|million)\b", re.IGNORECASE)

#: Low-value formats. They are still publishable as briefs when they are the
#: only relevant material, but they must not lead an edition over a policy or
#: market development.
LOW_VALUE_TERMS = (
    "who is", "what is", "explainer", "explained", "could take over", "successor",
    "opinion", "review", "top picks", "stocks to buy", "deal of the day", "quiz",
    "horoscope", "recipe", "in pictures", "photos",
)


@dataclass
class RankedCluster:
    cluster: StoryCluster
    score: float
    components: dict[str, float]


def _recency(published: datetime, now: datetime) -> float:
    hours = max(0.0, (now - published).total_seconds() / 3600.0)
    return math.exp(-hours / 34.0)


def _significance(text: str) -> float:
    lowered = text.lower()
    score = 0.0
    for term, weight in SIGNIFICANCE_TERMS:
        if term in lowered:
            score += weight
    if _AMOUNT.search(text):
        score += 0.04
    return min(0.5, score)


def score_cluster(cluster: StoryCluster, *, now: datetime | None = None) -> RankedCluster:
    now = now or datetime.now(timezone.utc)
    lead = cluster.lead
    tier = min(raw.item.tier for raw in cluster.items)
    authority = _TIER_WEIGHT.get(tier, 0.4)
    if cluster.official:
        authority = max(authority, 1.0)

    domains = len({domain for domain in cluster.domains if domain})
    corroboration = min(0.30, 0.10 * max(0, domains - 1))

    relevance = max(raw.classification.relevance for raw in cluster.items)
    recency = _recency(lead.item.published_at, now)
    significance = _significance(f"{lead.item.title}. {lead.item.summary}")
    lowered = lead.item.title.lower()
    penalty = 0.22 if any(term in lowered for term in LOW_VALUE_TERMS) else 0.0
    if any(raw.classification.routine for raw in cluster.items):
        # Routine notices are legitimate records but not front-page news.
        penalty += 0.28

    # Weighted, then normalised to a readable 0-100 scale for the editor.
    raw_score = (
        0.40 * authority
        + 0.15 * relevance
        + 0.15 * recency
        + corroboration
        + significance * 0.7
        - penalty
    )
    score = round(min(100.0, raw_score * 100.0), 2)
    return RankedCluster(
        cluster=cluster,
        score=score,
        components={
            "authority": round(authority, 3),
            "corroboration": round(corroboration, 3),
            "relevance": round(relevance, 3),
            "recency": round(recency, 3),
            "significance": round(significance, 3),
            "independentSources": domains,
            "lowValuePenalty": round(penalty, 3),
            "routine": any(raw.classification.routine for raw in cluster.items),
        },
    )


def rank_clusters(
    clusters: list[StoryCluster], *, now: datetime | None = None
) -> list[RankedCluster]:
    ranked = [score_cluster(cluster, now=now) for cluster in clusters]
    ranked.sort(key=lambda item: (-item.score, item.cluster.id))
    return ranked
