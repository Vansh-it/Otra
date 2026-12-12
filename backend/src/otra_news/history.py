"""Year-wise historical archive.

This is a retrospective archive, not a collection of newspapers that were
published in the years shown. Every year page says so explicitly.

Content is assembled from two evidence classes:

* curated event dossiers in ``backend/config/historical_events.json``, each with
  named sources and a clear start/end date;
* OTRA's published annual observations (World Bank, FRED, US Treasury, BLS,
  ECB, Eurostat, CoinGecko) for the years they actually cover.

Years before the earliest annual observation are listed for chronology only.
The builder never fills a missing year with a synthetic value and never turns a
later retrospective into an original report.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from otra_ai.snapshot import SnapshotView

from .editorial import CONFIG_PATH

FIRST_YEAR = 1900

#: Annual series used on year pages. ``aggregate`` controls how multiple
#: observations inside one year are reduced.
ANNUAL_SERIES: tuple[tuple[str, str, str], ...] = (
    ("us.gdp_growth", "last", "United States GDP growth"),
    ("gb.gdp_growth", "last", "United Kingdom GDP growth"),
    ("de.gdp_growth", "last", "Germany GDP growth"),
    ("jp.gdp_growth", "last", "Japan GDP growth"),
    ("cn.gdp_growth", "last", "China GDP growth"),
    ("in.gdp_growth", "last", "India GDP growth"),
    ("us.cpi_yoy", "mean", "US consumer inflation"),
    ("us.policy_rate", "last", "US policy rate, year-end"),
    ("mkt.wti", "mean", "WTI crude, annual average"),
)

ECONOMY_LABELS = {
    "us": "United States",
    "gb": "United Kingdom",
    "de": "Germany",
    "jp": "Japan",
    "cn": "China",
    "in": "India",
}

COVERAGE_NOTES = {
    "data-and-events": (
        "This year has dated annual observations in OTRA's published snapshot and at least one "
        "curated event dossier. It is a modern retrospective, not a newspaper published in that year."
    ),
    "events-only": (
        "This year has one or more curated event dossiers but no complete annual observation set. "
        "The narrative is retrospective and sourced; missing series are not estimated."
    ),
    "data-only": (
        "This year has dated annual observations in OTRA's published snapshot but no curated "
        "event dossier covering it. The figures are retrospective observations, not a report "
        "published in that year."
    ),
    "chronology-only": (
        "OTRA has no reliable annual economic observation for this year and no curated dossier. "
        "The year is listed for chronology only; no values or events are invented to fill it."
    ),
}


def load_events() -> list[dict[str, Any]]:
    try:
        payload = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    events = payload.get("events") or []
    return sorted(
        [event for event in events if isinstance(event, dict)],
        key=lambda event: str(event.get("start") or ""),
    )


def _year_of(value: Any) -> int | None:
    text = str(value or "")
    if len(text) >= 4 and text[:4].isdigit():
        return int(text[:4])
    return None


def _annual_values(snapshot: SnapshotView, series_id: str, aggregate: str) -> dict[int, float]:
    view = snapshot.series(series_id)
    if view is None:
        return {}
    buckets: dict[int, list[float]] = {}
    for point in view.points:
        year = _year_of(point.get("date"))
        value = point.get("value")
        if year is None or not isinstance(value, (int, float)):
            continue
        buckets.setdefault(year, []).append(float(value))
    result: dict[int, float] = {}
    for year, values in buckets.items():
        result[year] = values[-1] if aggregate == "last" else sum(values) / len(values)
    return result


def _fmt(value: float, unit: str) -> str:
    unit = unit or ""
    if unit == "%":
        return f"{value:.1f}%"
    if abs(value) >= 1000:
        return f"{value:,.0f} {unit}".strip()
    if abs(value) >= 100:
        return f"{value:,.1f} {unit}".strip()
    return f"{value:,.2f}".rstrip("0").rstrip(".") + (f" {unit}" if unit else "")


def _events_for_year(events: list[dict[str, Any]], year: int) -> list[dict[str, Any]]:
    selected = []
    for event in events:
        start = _year_of(event.get("start"))
        end = _year_of(event.get("end")) or start
        if start is None or end is None:
            continue
        if start <= year <= end:
            selected.append(event)
    return selected


def _regional_growth(values: dict[str, dict[int, float]], year: int) -> list[dict[str, Any]]:
    rows = []
    for prefix, label in ECONOMY_LABELS.items():
        value = values.get(f"{prefix}.gdp_growth", {}).get(year)
        if value is None:
            continue
        rows.append({"economy": prefix, "label": label, "value": round(value, 2)})
    return sorted(rows, key=lambda row: row["value"], reverse=True)


def _year_record(
    year: int,
    snapshot: SnapshotView,
    values: dict[str, dict[int, float]],
    events: list[dict[str, Any]],
) -> dict[str, Any]:
    year_events = _events_for_year(events, year)
    # Lead with the most specific dossier covering the year (shortest span),
    # not whichever long era happens to start earliest.
    year_events.sort(
        key=lambda event: (
            (_year_of(event.get("end")) or year) - (_year_of(event.get("start")) or year),
            -(_year_of(event.get("start")) or year),
        )
    )
    growth = _regional_growth(values, year)
    cpi = values.get("us.cpi_yoy", {}).get(year)
    policy = values.get("us.policy_rate", {}).get(year)
    oil = values.get("mkt.wti", {}).get(year)
    has_data = bool(growth or cpi is not None or policy is not None or oil is not None)
    coverage = (
        "data-and-events"
        if has_data and year_events
        else "data-only"
        if has_data
        else "events-only"
        if year_events
        else "chronology-only"
    )

    headline = (
        year_events[0].get("title")
        if year_events
        else f"The world economy in {year}"
        if has_data
        else f"{year}: chronology only"
    )

    overview_parts: list[str] = []
    if year_events:
        overview_parts.append(
            f"{year} is remembered in OTRA's archive for {year_events[0].get('title')}. "
            f"{str(year_events[0].get('summary') or '').strip()}"
        )
    if growth:
        best, worst = growth[0], growth[-1]
        overview_parts.append(
            f"Among the six economies OTRA publishes, annual GDP growth in {year} ranged from "
            f"{_fmt(worst['value'], '%')} in {worst['label']} to {_fmt(best['value'], '%')} in {best['label']}."
        )
    if cpi is not None:
        overview_parts.append(f"US consumer inflation averaged {_fmt(cpi, '%')} over the year.")
    if policy is not None:
        overview_parts.append(f"The US policy rate ended the year at {_fmt(policy, '%')}.")
    if oil is not None:
        overview_parts.append(f"WTI crude averaged {_fmt(oil, 'USD per barrel')}.")
    if not overview_parts:
        overview_parts.append(
            f"OTRA holds no reliable annual economic observation for {year}. "
            "The year is included so the archive is continuous, not to imply coverage that does not exist."
        )

    sections: list[dict[str, Any]] = [
        {"title": "Year at a glance", "paragraphs": [" ".join(overview_parts)]}
    ]

    if growth:
        sections.append(
            {
                "title": "Economic developments by region",
                "paragraphs": [
                    "Annual real GDP growth, World Bank via OTRA's published snapshot: "
                    + "; ".join(f"{row['label']} {_fmt(row['value'], '%')}" for row in growth)
                    + ". These are annual figures; they are not monthly or quarter-on-quarter changes."
                ],
            }
        )

    market_parts: list[str] = []
    if policy is not None:
        market_parts.append(f"The US policy rate ended {year} at {_fmt(policy, '%')}.")
    if cpi is not None:
        market_parts.append(f"US consumer price inflation averaged {_fmt(cpi, '%')}.")
    if oil is not None:
        market_parts.append(f"WTI crude averaged {_fmt(oil, 'USD per barrel')}.")
    if market_parts:
        sections.append(
            {
                "title": "Markets and monetary policy",
                "paragraphs": [
                    " ".join(market_parts)
                    + " A single annual average cannot describe the path within the year; the linked "
                    "series retain their native observation dates."
                ],
            }
        )

    if year_events:
        sections.append(
            {
                "title": "Crises, emergencies and policy turning points",
                "paragraphs": [
                    f"{event.get('title')} ({event.get('start')} to {event.get('end')}): "
                    f"{str(event.get('summary') or '')} {str(event.get('economicImpact') or '')}".strip()
                    for event in year_events
                ],
            }
        )

    previous = values.get("us.gdp_growth", {}).get(year - 1)
    current = values.get("us.gdp_growth", {}).get(year)
    if previous is not None and current is not None:
        direction = "higher" if current > previous else "lower" if current < previous else "unchanged"
        sections.append(
            {
                "title": "What changed by the end of the year",
                "paragraphs": [
                    f"US annual GDP growth was {direction} than in {year - 1} "
                    f"({_fmt(previous, '%')} to {_fmt(current, '%')}). This comparison is arithmetic on "
                    "published annual observations, not a causal explanation."
                ],
            }
        )

    sections.append(
        {
            "title": "Coverage and sources",
            "paragraphs": [
                COVERAGE_NOTES[coverage],
                "Annual series: World Bank, Federal Reserve Bank of St. Louis (FRED), US Treasury, "
                "BLS, ECB, Eurostat and CoinGecko, as published in OTRA's snapshot on "
                f"{snapshot.generated_at or 'an unspecified date'}.",
            ],
        }
    )

    indicators = []
    for series_id, _aggregate, label in ANNUAL_SERIES:
        view = snapshot.series(series_id)
        direct = values.get(series_id, {}).get(year)
        if view is None or direct is None:
            continue
        indicators.append(
            {
                "seriesId": series_id,
                "label": label,
                "value": round(direct, 4),
                "formatted": _fmt(direct, view.unit),
                "unit": view.unit,
                "date": f"{year}-12-31",
                "sources": list(view.source_ids),
            }
        )

    return {
        "year": year,
        "coverage": coverage,
        "headline": headline,
        "overview": " ".join(overview_parts),
        "sections": sections,
        "indicators": indicators,
        "events": [str(event.get("id")) for event in year_events],
        "regionalGrowth": growth,
        "isRetrospective": True,
        "originalEdition": False,
    }


def build_history_archive(snapshot: SnapshotView, *, through: int | None = None) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    through = through or now.year
    events = load_events()

    values: dict[str, dict[int, float]] = {}
    for series_id, aggregate, _label in ANNUAL_SERIES:
        values[series_id] = _annual_values(snapshot, series_id, aggregate)

    # Chart series: only years with a real observation; gaps stay gaps.
    charts: dict[str, Any] = {}
    for series_id, _aggregate, label in ANNUAL_SERIES:
        view = snapshot.series(series_id)
        if view is None:
            continue
        points = [
            [year, round(value, 4)]
            for year, value in sorted(values[series_id].items())
        ]
        if len(points) >= 2:
            charts[series_id] = {
                "label": label,
                "unit": view.unit,
                "sources": list(view.source_ids),
                "points": points,
            }

    years = [_year_record(year, snapshot, values, events) for year in range(FIRST_YEAR, through + 1)]
    earliest_data = next(
        (record["year"] for record in years if record["coverage"] == "data-and-events"),
        None,
    )
    earliest_event = min((_year_of(event.get("start")) or 9999) for event in events) if events else None
    return {
        "schemaVersion": 1,
        "generatedAt": now.isoformat(),
        "snapshotGeneratedAt": snapshot.generated_at,
        "snapshotDigest": snapshot.digest,
        "coverage": {
            "firstYear": FIRST_YEAR,
            "lastYear": through,
            "earliestAnnualData": earliest_data,
            "coverageRule": (
                "data-and-events: annual observations plus a curated dossier; data-only: annual "
                "observations without a dossier; events-only: dossier without annual observations; "
                "chronology-only: neither."
            ),
            "earliestCuratedEvent": None if earliest_event == 9999 else earliest_event,
            "note": (
                "Retrospective archive. Annual observations begin in 1948 for US consumer prices "
                "and 1960-1961 for the World Bank series; earlier years are event chronology only."
            ),
        },
        "series": charts,
        "events": events,
        "years": years,
    }
