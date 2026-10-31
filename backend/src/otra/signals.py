"""Signal computation over real ingested observations.

Mirrors ``src/services/signals.ts`` exactly, so a signal OTRA publishes from
real data reads the same as the frozen UI would compute it:

* **value** is the latest observation of the signal's input series.
* **status** is ``classify(value, threshold, operator)`` -> Active / Watch /
  Inactive, or ``Unavailable`` when there is no observation.
* **duration** counts consecutive trailing observations classified ``Active``.
* **percentile** is the inclusive rank of the latest value within the series
  (``percentile(values, value)``).
* **strength** is that percentile, flipped to ``100 - rank`` for ``below``
  signals so "strong" always means "far past the threshold in the triggering
  direction".
* **direction** is ``Rising`` / ``Falling`` over the last two observations, or
  ``Unavailable`` with fewer than two. Two equal values read ``Falling`` -
  exactly as the frontend does (``last > prev`` is false).

The ``real`` indicator (restrictive real rates) is the policy rate minus
inflation, point-wise, matching the frontend's element-wise subtraction.

Crucially: **no value is ever invented.** If an input observation is missing the
signal is ``Unavailable``, never a fabricated 0 or a guess. ``None`` inputs are
dropped before computing, so a gap in the middle of a series does not poison the
latest reading, but a gap at the end simply makes the signal unavailable.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Sequence

from otra.analytics import classify, percentile
from otra.observations import Observation


@dataclass(frozen=True)
class SignalReading:
    """The computed state of one signal at one point in time."""

    value: float | None
    status: str
    duration: int
    percentile: float
    strength: float
    direction: str

    def as_dict(self) -> dict[str, object]:
        return {
            "value": self.value,
            "status": self.status,
            "duration": self.duration,
            "percentile": self.percentile,
            "strength": self.strength,
            "direction": self.direction,
        }


def _ordered_values(observations: Sequence[Observation]) -> list[float]:
    """Observations ordered by period, genuine gaps (None) dropped."""
    ordered = sorted(observations, key=lambda o: o.period_end)
    return [float(o.value) for o in ordered if o.value is not None]


def _direction(values: Sequence[float]) -> str:
    """Rising / Falling / Unavailable, matching the frontend's exact rule."""
    if len(values) < 2:
        return "Unavailable"
    return "Rising" if values[-1] > values[-2] else "Falling"


def signal_reading(
    values: Sequence[float],
    *,
    threshold: float,
    operator: str,
) -> SignalReading:
    """Compute a signal from an ordered, gap-dropped value series.

    ``values`` must already be sorted oldest-to-newest with missing entries
    removed. Returns an ``Unavailable`` reading for an empty series.
    """
    series = list(values)
    value = series[-1] if series else None

    if value is None:
        status = "Unavailable"
        rank = 0.0
        strength = 0.0
    else:
        status = classify(value, threshold, operator)
        rank = percentile(series, value)
        strength = 100.0 - rank if operator == "below" else rank

    duration = 0
    for v in reversed(series):
        if classify(v, threshold, operator) == "Active":
            duration += 1
        else:
            break

    return SignalReading(
        value=value,
        status=status,
        duration=duration,
        percentile=rank,
        strength=strength,
        direction=_direction(series),
    )


def real_rate_series(
    policy: Sequence[Observation],
    inflation: Sequence[Observation],
) -> list[tuple[date, float]]:
    """Point-wise policy rate minus inflation, aligned on period_end.

    Mirrors the frontend's element-wise subtraction of two same-length series.
    A period present in one series but not the other is skipped rather than
    filled, so no real-rate value is ever fabricated from a missing leg.

    Returns ``(period_end, value)`` pairs so a caller can report *when* the
    reading was observed. That matters here: the two legs have different
    cadences (a daily policy rate against annual inflation), so the latest
    matched period is usually much earlier than the newest policy observation
    and must not be labelled with the policy date.
    """
    inflation_by_period = {o.period_end: o.value for o in inflation}
    out: list[tuple[date, float]] = []
    for obs in sorted(policy, key=lambda o: o.period_end):
        other = inflation_by_period.get(obs.period_end)
        if obs.value is None or other is None:
            continue
        out.append((obs.period_end, float(obs.value) - float(other)))
    return out


def real_rate_values(
    policy: Sequence[Observation],
    inflation: Sequence[Observation],
) -> list[float]:
    """Values only, for callers that do not need the aligned period."""
    return [value for _period, value in real_rate_series(policy, inflation)]


def latest_period(observations: Sequence[Observation]) -> date | None:
    """The most recent period_end present, or ``None`` if there are none."""
    ends = [o.period_end for o in observations]
    return max(ends) if ends else None
