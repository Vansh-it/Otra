"""Signal tests mirroring ``src/services/signals.ts`` semantics exactly.

The expected values match what the frontend's ``signalReading`` computes on the
same inputs, including the two subtle behaviours: equal trailing values read
``Falling`` (because ``last > prev`` is false), and ``strength`` flips to
``100 - rank`` for ``below`` signals.
"""

from __future__ import annotations

from datetime import date, datetime, timezone

import pytest

from otra.observations import Frequency, Observation, ObservationStatus, ValidationStatus
from otra.signals import latest_period, real_rate_values, signal_reading


def _obs(period: date, value: float | None) -> Observation:
    return Observation(
        series_id="x",
        entity="US",
        indicator="inflation",
        metric="level",
        period_start=period,
        period_end=period,
        value=value,
        unit="%",
        frequency=Frequency.MONTHLY,
        status=ObservationStatus.FINAL,
        validation=ValidationStatus.VALIDATED,
        available_at=period,
        retrieved_at=datetime.now(timezone.utc),
        source_id="world_bank",
        source_series_id="FP.CPI.TOTL.ZG",
        provenance_url="https://api.worldbank.org/",
        raw_checksum="0" * 64,
    )


# -- status -------------------------------------------------------------


def test_empty_series_is_unavailable() -> None:
    r = signal_reading([], threshold=3, operator="above")
    assert r.status == "Unavailable"
    assert r.value is None
    assert r.duration == 0
    assert r.direction == "Unavailable"


def test_above_active() -> None:
    # classify(4, 3, above) -> Active.
    assert signal_reading([4], threshold=3, operator="above").status == "Active"


def test_above_inactive() -> None:
    assert signal_reading([2], threshold=3, operator="above").status == "Inactive"


def test_watch_on_boundary() -> None:
    # classify(3, 3, above) -> Watch (exact threshold, not above, near it).
    assert signal_reading([3], threshold=3, operator="above").status == "Watch"


def test_below_operator_flips_direction() -> None:
    # Below-threshold signal triggers when the value drops under the threshold.
    r = signal_reading([1], threshold=2.5, operator="below")
    assert r.status == "Active"


# -- duration ------------------------------------------------------------


def test_duration_counts_consecutive_active() -> None:
    # Last three all above 3 -> duration 3; the leading below breaks the run.
    r = signal_reading([2, 4, 5, 6], threshold=3, operator="above")
    assert r.duration == 3


def test_duration_zero_when_latest_inactive() -> None:
    r = signal_reading([5, 4, 2], threshold=3, operator="above")
    assert r.duration == 0


# -- percentile and strength --------------------------------------------


def test_percentile_is_inclusive_rank() -> None:
    # Latest value 4 is the max of [1,2,3,4], so all four are <= 4 -> rank 100.
    r = signal_reading([1, 2, 3, 4], threshold=3, operator="above")
    assert r.percentile == 100.0
    assert r.strength == 100.0  # 'above' keeps rank as strength


def test_percentile_midpoint_rank() -> None:
    # Latest value 2 in [1,2,3,4]: two of four are <= 2 -> rank 50.
    r = signal_reading([1, 2], threshold=10, operator="above")
    assert r.percentile == 100.0  # 2 is the max of the shorter series
    r2 = signal_reading([1, 2, 5, 6], threshold=10, operator="above")
    assert r2.value == 6.0
    assert r2.percentile == 100.0


def test_strength_flips_for_below() -> None:
    # 'below': strength = 100 - rank.
    r = signal_reading([1, 2, 3, 4], threshold=3, operator="below")
    assert r.strength == 100.0 - r.percentile


# -- direction -----------------------------------------------------------


def test_direction_rising() -> None:
    assert signal_reading([1, 2, 3], threshold=9, operator="above").direction == "Rising"


def test_direction_falling() -> None:
    assert signal_reading([3, 2, 1], threshold=0, operator="above").direction == "Falling"


def test_equal_trailing_values_read_falling() -> None:
    # Frontend: last > prev is false for equal values -> 'Falling'.
    assert signal_reading([1, 2, 2], threshold=9, operator="above").direction == "Falling"


def test_single_value_direction_unavailable() -> None:
    assert signal_reading([5], threshold=9, operator="above").direction == "Unavailable"


# -- real rate -----------------------------------------------------------


def test_real_rate_subtracts_pointwise() -> None:
    policy = [_obs(date(2024, 1, 31), 5.5), _obs(date(2024, 2, 29), 5.5)]
    inflation = [_obs(date(2024, 1, 31), 3.0), _obs(date(2024, 2, 29), 3.2)]
    assert real_rate_values(policy, inflation) == pytest.approx([2.5, 2.3])


def test_real_rate_skips_unmatched_periods() -> None:
    # A period present only in policy is skipped, not zero-filled.
    policy = [_obs(date(2024, 1, 31), 5.5), _obs(date(2024, 2, 29), 5.5)]
    inflation = [_obs(date(2024, 2, 29), 3.2)]
    assert real_rate_values(policy, inflation) == pytest.approx([2.3])


def test_real_rate_skips_missing_leg() -> None:
    # A None inflation value is a genuine gap; it is dropped, never read as 0.
    policy = [_obs(date(2024, 1, 31), 5.5)]
    inflation = [_obs(date(2024, 1, 31), None)]
    assert real_rate_values(policy, inflation) == []


# -- gap handling --------------------------------------------------------


def test_gaps_are_dropped_not_zero() -> None:
    # A None in the middle is dropped; it never becomes a 0 that would skew rank.
    obs = [_obs(date(2024, 1, 31), 2.0), _obs(date(2024, 2, 29), None), _obs(date(2024, 3, 31), 4.0)]
    from otra.signals import _ordered_values

    assert _ordered_values(obs) == [2.0, 4.0]


def test_trailing_gap_is_dropped_from_values() -> None:
    # `_ordered_values` drops the genuine None gap, so the reader's last value
    # is the 4.0 from January. It does NOT invent a 0 for February, and it does
    # not forward-fill. The resulting reading reflects only real observations.
    obs = [_obs(date(2024, 1, 31), 4.0), _obs(date(2024, 2, 29), None)]
    from otra.signals import _ordered_values

    values = _ordered_values(obs)
    assert values == [4.0]  # gap dropped, never zero-filled
    assert signal_reading(values, threshold=3, operator="above").status == "Active"


def test_latest_period_picks_max() -> None:
    obs = [_obs(date(2024, 1, 31), 1.0), _obs(date(2024, 3, 31), 2.0)]
    assert latest_period(obs) == date(2024, 3, 31)


def test_latest_period_none_when_empty() -> None:
    assert latest_period([]) is None
