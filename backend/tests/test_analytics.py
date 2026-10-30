"""Analytics parity with ``src/calculations/index.ts``.

Every expected value here is the **same** value the TypeScript test
``tests/calculations.test.ts`` asserts, including floating-point artifacts such
as ``110.00000000000001``. If this suite and the TS suite both pass, the
Python and TypeScript engines agree to the last ULP on these fixtures - which is
what lets the snapshot backend publish be trusted to match the frozen UI.
"""

from __future__ import annotations

import math

import pytest

from otra.analytics import (
    classify,
    correlation,
    drawdowns,
    mean,
    normalize,
    period_return,
    percentile,
    rolling_correlation,
    rolling_vol,
    returns,
    similarity,
    stdev,
)


def test_mean_empty_is_zero() -> None:
    assert mean([]) == 0.0


def test_mean_matches_ts() -> None:
    assert mean([1.0, 2.0, 3.0]) == 2.0


def test_stdev_sample_matches_ts() -> None:
    # TS: stdev([1,2,3]) === 1 (sample, n-1).
    assert stdev([1, 2, 3]) == 1.0


def test_stdev_below_two_is_zero() -> None:
    assert stdev([5]) == 0.0
    assert stdev([]) == 0.0


def test_normalize_rebases_to_100() -> None:
    # TS: normalize([20,22,18]) deepEqual [100,110.00000000000001,90].
    assert normalize([20, 22, 18]) == [100, 110.00000000000001, 90]


def test_normalize_zero_baseline_is_unavailable() -> None:
    assert normalize([0, 1]) == []


def test_normalize_empty() -> None:
    assert normalize([]) == []


def test_normalize_preserves_float_artifact() -> None:
    # 22/20*100 in IEEE-754 is 110.00000000000001, not 110. Mirror it exactly.
    assert normalize([20, 22, 18])[1] == 110.00000000000001


def test_drawdown_uses_running_peak() -> None:
    # TS: drawdowns([100,80,120,90]) deepEqual [0,-19.999999999999996,0,-25].
    assert drawdowns([100, 80, 120, 90]) == [0, -19.999999999999996, 0, -25]


def test_drawdown_never_positive() -> None:
    assert all(v <= 0 for v in drawdowns([100, 120, 110, 130]))


def test_returns_have_one_fewer_observation() -> None:
    # TS: returns([100,110,110]) deepEqual [10.000000000000009, 0].
    assert returns([100, 110, 110]) == [10.000000000000009, 0]


def test_returns_zero_base_is_zero() -> None:
    assert returns([0, 5, 5])[0] == 0.0


def test_percentile_inclusive_count() -> None:
    assert percentile([1, 2, 3, 4], 2) == 50.0


def test_percentile_empty_is_zero() -> None:
    assert percentile([], 3) == 0.0


def test_correlation_perfect_positive() -> None:
    assert correlation([1, 2, 3], [2, 4, 6]) == 1.0


def test_correlation_perfect_negative() -> None:
    assert correlation([1, 2, 3], [6, 4, 2]) == -1.0


def test_correlation_constant_is_none() -> None:
    # TS: null. Python must not return a misleading 0.
    assert correlation([1, 1, 1], [2, 3, 4]) is None


def test_correlation_small_sample_is_none() -> None:
    assert correlation([1, 2], [3, 4]) is None


def test_period_return_matches_ts() -> None:
    # TS: periodReturn([100,110,120],2) === 19.999999999999996.
    assert period_return([100, 110, 120], 2) == 19.999999999999996


def test_period_return_short_series_is_zero() -> None:
    assert period_return([100, 110], 5) == 0.0


def test_classify_active() -> None:
    assert classify(4, 3, "above") == "Active"


def test_classify_inactive() -> None:
    assert classify(2, 3, "above") == "Inactive"


def test_classify_watch_boundary() -> None:
    assert classify(3, 3, "above") == "Watch"


def test_classify_rejects_unknown_operator() -> None:
    with pytest.raises(ValueError):
        classify(1, 2, "sideways")


def test_rolling_vol_warmup_is_zero() -> None:
    out = rolling_vol([100, 101, 102, 103, 104], window=3)
    assert out[:3] == [0.0, 0.0, 0.0]
    assert len(out) == 5


def test_rolling_vol_annualises() -> None:
    # A monotonically rising series has zero volatility of returns? No - returns
    # are constant, so sample stdev of a constant window is 0.
    out = rolling_vol([100, 110, 121, 133.1], window=2)
    assert out[2] == pytest.approx(0.0, abs=1e-9)


def test_rolling_correlation_warmup_is_zero() -> None:
    a = [1, 2, 3, 4, 5, 6]
    b = [2, 4, 6, 8, 10, 12]
    out = rolling_correlation(a, b, window=3)
    assert out[:3] == [0.0, 0.0, 0.0]
    # Perfectly co-moving series: correlation 1 where defined.
    assert out[4] == pytest.approx(1.0)


def test_similarity_identical_shape_is_100() -> None:
    # TS: similarity([1,2,3],[2,4,6]) === 100 (same standardized path).
    assert similarity([1, 2, 3], [2, 4, 6]) == 100.0


def test_similarity_small_sample_is_none() -> None:
    assert similarity([1, 2], [3, 4]) is None


def test_similarity_zero_variance_is_none() -> None:
    assert similarity([5, 5, 5], [1, 2, 3]) is None


def test_missing_values_are_not_zero() -> None:
    # A genuine gap (None) must never be read as 0 by callers that clean first.
    from otra.analytics import _clean

    assert _clean([1.0, None, 3.0]) == [1.0, 3.0]


def test_math_domain_matches_js_on_sqrt() -> None:
    # Guard: stdev of identical values is exactly 0, not -0 or nan.
    assert stdev([7, 7, 7]) == 0.0
    assert math.sqrt(0.0) == 0.0
