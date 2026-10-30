"""Deterministic analytics, mirroring ``src/calculations/index.ts`` exactly.

Python is the **authoritative** calculation engine. These functions reproduce
the frontend's TypeScript math so the snapshot the backend publishes and the
numbers the frozen UI would compute are identical to the last ULP.

Two deliberate choices:

* **Sample** standard deviation (divide by ``n - 1``), matching the TS
  ``stdev``. Population ``n`` would silently change every volatility figure.
* **JavaScript numeric edge cases are preserved, not "fixed".** In JS,
  ``1/0 === Infinity``, ``0/0 === NaN``, and ``x === 0`` is the only zero test.
  ``correlation`` returns ``None`` where JS returns ``null``/``NaN`` (constant
  data, zero variance, <3 points). This keeps backend and frontend in lock-step
  instead of diverging on degenerate inputs.

``value=None`` (a genuine missing observation) is never coerced to ``0`` and
never interpolated. A function that needs numbers either drops the ``None``
with that documented or raises, but never invents a value.
"""

from __future__ import annotations

import math
from typing import Sequence

Number = float | int


def _clean(values: Sequence[Number | None]) -> list[float]:
    """Drop genuine missing observations (``None``); never substitute zero."""
    return [float(v) for v in values if v is not None]


def mean(values: Sequence[Number]) -> float:
    """Arithmetic mean; ``0`` for an empty series (mirrors TS ``mean``)."""
    if not values:
        return 0.0
    return sum(values) / len(values)


def stdev(values: Sequence[Number]) -> float:
    """Sample standard deviation (n-1). ``0`` when fewer than two points."""
    if len(values) < 2:
        return 0.0
    m = mean(values)
    variance = sum((v - m) ** 2 for v in values) / (len(values) - 1)
    return math.sqrt(variance)


def returns(values: Sequence[Number]) -> list[float]:
    """Period-over-period percentage change; a zero base yields ``0`` (as TS)."""
    return [
        0.0 if values[i] == 0 else (values[i + 1] / values[i] - 1) * 100
        for i in range(len(values) - 1)
    ]


def normalize(values: Sequence[Number], base: float = 100.0) -> list[float]:
    """Rebase a series to ``base`` at its first value.

    An empty series, or a zero first value, returns ``[]`` - unavailable, not
    infinite (mirrors TS ``normalize``).
    """
    if not values or values[0] == 0:
        return []
    first = values[0]
    return [(v / first) * base for v in values]


def drawdowns(values: Sequence[Number]) -> list[float]:
    """Percentage distance from the running peak (always ``<= 0``)."""
    peak = 0.0
    out: list[float] = []
    for v in values:
        peak = max(peak, v)
        out.append(0.0 if peak == 0 else (v / peak - 1) * 100)
    return out


def percentile(values: Sequence[Number], v: float) -> float:
    """Share of observations ``<= v``, as a percentage (inclusive count)."""
    if not values:
        return 0.0
    return 100.0 * sum(1 for n in values if n <= v) / len(values)


def correlation(a: Sequence[Number], b: Sequence[Number]) -> float | None:
    """Pearson correlation over the aligned tail; ``None`` when undefined."""
    n = min(len(a), len(b))
    if n < 3:
        return None
    x = list(a[-n:])
    y = list(b[-n:])
    mx = mean(x)
    my = mean(y)
    denominator = math.sqrt(
        sum((v - mx) ** 2 for v in x) * sum((v - my) ** 2 for v in y)
    )
    if not denominator:
        # JS: 0/0 -> NaN -> serialised as null. Constant series have no defined
        # correlation; we return None rather than a misleading 0.
        return None
    return sum((v - mx) * (y[i] - my) for i, v in enumerate(x)) / denominator


def rolling_vol(values: Sequence[Number], window: int = 12) -> list[float]:
    """Annualised rolling volatility of returns; ``0`` during warm-up."""
    r = returns(values)
    out: list[float] = []
    for i in range(len(values)):
        if i < window:
            out.append(0.0)
        else:
            out.append(stdev(r[i - window : i]) * math.sqrt(12))
    return out


def rolling_correlation(
    a: Sequence[Number], b: Sequence[Number], window: int = 12
) -> list[float]:
    """Rolling correlation; ``0`` during warm-up or where undefined (as TS)."""
    out: list[float] = []
    for i in range(len(a)):
        if i < window:
            out.append(0.0)
        else:
            c = correlation(a[i - window : i], b[i - window : i])
            out.append(0.0 if c is None else c)
    return out


def period_return(values: Sequence[Number], months: int) -> float:
    """Return between the last point and the point ``months`` back; else ``0``."""
    if len(values) > months and values[len(values) - 1 - months] != 0:
        return (values[-1] / values[len(values) - 1 - months] - 1) * 100
    return 0.0


def classify(value: float, threshold: float, operator: str) -> str:
    """Signal state: Active / Watch / Inactive around a threshold."""
    if operator == "above":
        active = value > threshold
    elif operator == "below":
        active = value < threshold
    else:
        raise ValueError(f"unknown operator: {operator!r}")
    if active:
        return "Active"
    if abs(value - threshold) < abs(threshold) * 0.15 + 0.2:
        return "Watch"
    return "Inactive"


def similarity(a: Sequence[Number], b: Sequence[Number]) -> float | None:
    """Descriptive path similarity in ``[0, 100]``; ``None`` when undefined."""
    n = min(len(a), len(b))
    if n < 3:
        return None
    sa = stdev(a)
    sb = stdev(b)
    if not sa or not sb:
        return None
    ma = mean(a)
    mb = mean(b)
    distance = math.sqrt(
        mean([((v - ma) / sa - (b[i] - mb) / sb) ** 2 for i, v in enumerate(a[:n])])
    )
    return max(0.0, 100 * (1 - distance / 2))


def round_half_even(n: float, digits: int = 2) -> float:
    """Round to ``digits`` places.

    NOTE: the TS ``round`` uses ``Number(n.toFixed(d))``. Python's ``round``
    and JS ``toFixed`` both round-half-away-from-zero for the common cases here,
    but they can differ on exact halfway binary values. This is used only for
    display-shaped output (episode depths), never for stored canonical values.
    """
    if digits < 0:
        raise ValueError("digits must be >= 0")
    factor = 10**digits
    return round(n * factor) / factor
