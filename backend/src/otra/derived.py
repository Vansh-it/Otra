"""Derived analytics payload for the published snapshot.

The snapshot has always carried raw series. This module adds the *computed*
layer the analytical routes need, so the frontend does not have to re-derive
signals from scratch and can show the evidence behind each reading:

* **Signals** - evaluated from the signal rules in ``config/metrics.json`` over
  real stored observations, using the same algorithm as ``otra.signals`` (and
  therefore the same algorithm as the frozen UI).
* **Yield curve** - the real US Treasury curve for the most recent date on
  which enough tenors were published, plus the 10y-2y and 10y-3m spreads.
* **Freshness** - per-series latest period, observation count, native
  frequency and source, so the UI can distinguish fresh from stale from
  unavailable.

Nothing here invents a value. A series with no observations yields an
``unavailable`` signal/curve rather than a zero or a plausible-looking number.

Economy-to-series mapping
-------------------------
The ingestion catalogue stores World Bank indicators as ``<prefix>.<slug>``
(``us.inflation``, ``gb.inflation``, ...). The Eurozone is the exception: its
monthly inflation comes from Eurostat (``ea20.hicp_inflation``) and no
Eurozone-wide World Bank series is ingested, so only inflation is mapped for
the Eurozone rather than quietly substituting Germany's series.
"""

from __future__ import annotations

import math
from datetime import date
from typing import Any, Iterable, Mapping, Sequence

from otra.observations import Observation
from otra.signals import real_rate_series, signal_reading

#: Dimension slug -> provider slug used in the ingestion catalogue.
_DIMENSION_SLUGS: dict[str, str] = {
    "growth": "gdp_growth",
    "inflation": "inflation",
    "labour": "unemployment",
    # NOTE: ``FS.AST.PRVT.GD.ZS`` is a *level* (% of GDP), not a growth rate.
    # Mapping it to the frontend's "private credit growth" dimension would
    # mislabel a level as a growth rate, so credit is intentionally unmapped
    # and its signal reads Unavailable until a genuine growth series is
    # sourced.
    "trade": "current_account",
    "fiscal": "fiscal_balance",
}

#: Economy id -> catalogue prefix. ``None`` means "do not map this dimension":
#: no Eurozone-wide series is ingested for it, and Germany's is not a proxy.
_ECONOMY_PREFIX: dict[str, str | None] = {
    "united-states": "us",
    "india": "in",
    "china": "cn",
    "japan": "jp",
    "united-kingdom": "gb",
    "eurozone": None,
}

#: Explicit overrides where the live series differs from the default pattern.
#:
#: The real-rate signal deliberately uses *monthly* legs: a daily policy rate
#: cannot align with a monthly price index except by a coincidental date match,
#: so ``FEDFUNDS`` (monthly average) minus monthly CPI year-over-year is used
#: instead. Both periods end on the same calendar date, so the point-wise
#: subtraction in :func:`otra.signals.real_rate_series` never needs a fill.
_ECONOMY_OVERRIDES: dict[tuple[str, str], tuple[str, ...]] = {
    ("eurozone", "inflation"): ("ea20.hicp_inflation",),
    ("united-states", "policy"): ("us.policy_rate",),
    ("united-states", "inflation"): ("us.cpi_yoy",),
    ("united-states", "real"): ("us.policy_rate_monthly", "us.cpi_yoy"),
}

#: Tenor order and human labels for the Treasury curve.
CURVE_TENORS: list[tuple[str, str, float]] = [
    ("3m", "3M", 0.25),
    ("6m", "6M", 0.5),
    ("1y", "1Y", 1.0),
    ("2y", "2Y", 2.0),
    ("5y", "5Y", 5.0),
    ("7y", "7Y", 7.0),
    ("10y", "10Y", 10.0),
    ("20y", "20Y", 20.0),
    ("30y", "30Y", 30.0),
]


def finite(value: Any) -> float | None:
    """A JSON-safe float, or ``None`` for missing/non-finite input.

    Providers occasionally emit ``NaN``/``Infinity``; those must never reach
    the snapshot as a number the UI would plot.
    """
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def signal_series_ids(economy: str, indicator: str) -> list[str]:
    """The canonical series ids backing one signal reading.

    Returns an empty list when the signal's input is not ingested; callers turn
    that into an explicit ``unavailable`` reading.
    """
    override = _ECONOMY_OVERRIDES.get((economy, indicator))
    if override:
        return list(override)
    if indicator == "real":
        return [*signal_series_ids(economy, "policy"), *signal_series_ids(economy, "inflation")]
    prefix = _ECONOMY_PREFIX.get(economy)
    slug = _DIMENSION_SLUGS.get(indicator)
    if prefix is None or slug is None:
        return []
    return [f"{prefix}.{slug}"]


def _rows(store: Any, series_id: str) -> list[Observation]:
    try:
        return list(store.read_series(series_id))
    except (KeyError, ValueError, OSError):
        return []


def build_signals(store: Any, registry: Any | None = None) -> list[dict[str, Any]]:
    """Evaluate every configured signal over real observations.

    Chronology is the contract: observations are ordered by their period end
    (oldest to newest) **before** any reading is computed, so ``value`` is the
    most recent observation in time, ``direction`` compares the last two
    periods in time, and ``duration`` counts consecutive trailing periods in
    time. A numerically-sorted list would promote the historical maximum to
    "latest" and is never used here.
    """
    if registry is None:
        from otra.registry import load_registry

        registry = load_registry()

    payloads: list[dict[str, Any]] = []
    for rule in registry.metrics.signals:
        series_ids = signal_series_ids(rule.economy, rule.indicator)
        inputs: dict[str, list[Observation]] = {sid: _rows(store, sid) for sid in series_ids}

        if rule.indicator == "real" and len(series_ids) == 2:
            pairs = real_rate_series(inputs[series_ids[0]], inputs[series_ids[1]])
            # real_rate_series already returns period-ordered pairs.
            values = [value for _period, value in pairs]
            # The reading is dated by the period both legs actually cover: a
            # daily policy rate minus annual inflation is observed at the last
            # matched period, not at today's policy print.
            latest = max((period for period, _value in pairs), default=None)
        else:
            # Chronological order, gaps dropped. A single consolidated series
            # (the non-``real`` case always maps to exactly one series id) is
            # sorted by period end; never by value.
            observations = [
                o for rows in inputs.values() for o in rows if finite(o.value) is not None
            ]
            observations.sort(key=lambda o: o.period_end)
            values = [float(o.value) for o in observations]
            latest = observations[-1].period_end if observations else None

        reading = signal_reading(values, threshold=rule.threshold, operator=rule.operator)
        sources = sorted({o.source_id for rows in inputs.values() for o in rows if o.source_id})

        payloads.append(
            {
                "id": rule.id,
                "name": rule.name,
                "economy": rule.economy,
                "indicator": rule.indicator,
                "threshold": rule.threshold,
                "operator": rule.operator,
                "unit": rule.unit,
                "caveat": rule.caveat,
                "series": series_ids,
                "observedAt": latest.isoformat() if latest else None,
                "sources": sources,
                "available": reading.value is not None,
                "value": finite(reading.value),
                "status": reading.status,
                "duration": reading.duration,
                "percentile": finite(reading.percentile),
                "strength": finite(reading.strength),
                "direction": reading.direction,
            }
        )
    return payloads


def _latest_period(rows: Iterable[Observation]) -> date | None:
    ends = [o.period_end for o in rows if o.value is not None]
    return max(ends) if ends else None


def build_yield_curve(store: Any) -> dict[str, Any]:
    """The most recent real Treasury curve with complete-enough tenors.

    A tenor the Treasury left blank on that date is omitted rather than filled
    from a neighbouring date. If fewer than three tenors exist the curve is
    reported unavailable.
    """
    by_tenor: dict[str, dict[date, float]] = {}
    for tenor, _label, _years in CURVE_TENORS:
        points: dict[date, float] = {}
        for obs in _rows(store, f"yc.us.{tenor}"):
            value = finite(obs.value)
            if value is not None:
                points[obs.period_end] = value
        by_tenor[tenor] = points

    all_dates: set[date] = set()
    for points in by_tenor.values():
        all_dates.update(points)

    as_of: date | None = None
    for candidate in sorted(all_dates, reverse=True):
        present = sum(1 for tenor, _l, _y in CURVE_TENORS if candidate in by_tenor[tenor])
        if present >= 3:
            as_of = candidate
            break

    if as_of is None:
        return {
            "available": False,
            "asOf": None,
            "source": "us_treasury",
            "tenors": [],
            "spread10y2y": None,
            "spread10y3m": None,
            "classification": "Unavailable",
        }

    tenors = [
        {
            "id": tenor,
            "label": label,
            "years": years,
            "value": finite(by_tenor[tenor].get(as_of)),
        }
        for tenor, label, years in CURVE_TENORS
    ]
    spot = {t["id"]: t["value"] for t in tenors}
    spread_2y = _spread(spot.get("10y"), spot.get("2y"))
    spread_3m = _spread(spot.get("10y"), spot.get("3m"))

    if spread_2y is None and spread_3m is None:
        classification = "Unavailable"
    elif (spread_2y is not None and spread_2y < 0) or (spread_3m is not None and spread_3m < 0):
        classification = "Inverted"
    else:
        classification = "Upward sloping"

    return {
        "available": True,
        "asOf": as_of.isoformat(),
        "source": "us_treasury",
        "tenors": tenors,
        "spread10y2y": spread_2y,
        "spread10y3m": spread_3m,
        "classification": classification,
    }


def _spread(long: float | None, short: float | None) -> float | None:
    if long is None or short is None:
        return None
    return round(long - short, 4)


def build_freshness(store: Any) -> dict[str, Any]:
    """Per-series coverage and recency, with no raw values."""
    entries: list[dict[str, Any]] = []
    for descriptor in store.series_descriptors():
        rows = _rows(store, descriptor.series_id)
        latest = _latest_period(rows)
        retrieved = [o.retrieved_at for o in rows]
        entries.append(
            {
                "id": descriptor.series_id,
                "label": descriptor.name,
                "unit": descriptor.unit,
                "nativeFrequency": descriptor.frequency.value,
                "observations": sum(1 for o in rows if o.value is not None),
                "latestPeriod": latest.isoformat() if latest else None,
                "retrievedAt": max(retrieved).isoformat() if retrieved else None,
                "sources": sorted({o.source_id for o in rows if o.source_id}),
                "status": "available" if latest else "unavailable",
            }
        )
    entries.sort(key=lambda e: e["id"])
    return {
        "available": any(e["status"] == "available" for e in entries),
        "series": entries,
    }
