import type { Point, Signal, TimeContext } from '../types/index';
import { economyById } from '../data/economies';
import { available, classify, percentile } from '../calculations';

/**
 * Point-wise real rate, aligned **by date** rather than by array index.
 *
 * Real and illustrative series can have different lengths (annual World Bank
 * observations vs. a 126-point illustrative reference), so index-based
 * subtraction would pair unrelated periods or throw. A period present in only
 * one of the two series is skipped rather than filled.
 */
function realRate(policy: Point[], inflation: Point[]): Point[] {
  const byDate = new Map(inflation.map((p) => [p.date, p]));
  return policy.flatMap((p) => {
    const other = byDate.get(p.date);
    return other ? [{ ...p, value: p.value - other.value, unit: 'pp' }] : [];
  });
}

export function signalReading(signal: Signal, ctx: TimeContext) {
  const economy = economyById(signal.economy);
  const raw =
    signal.indicator === 'real'
      ? realRate(economy.indicators.policy.points, economy.indicators.inflation.points)
      : economy.indicators[signal.indicator].points;
  const points = available(raw, ctx);
  const values = points.map((p) => p.value);
  const value = values.at(-1);
  const status = value === undefined ? 'Unavailable' : classify(value, signal.threshold, signal.operator);
  let duration = 0;
  for (let i = values.length - 1; i >= 0; i--) {
    if (classify(values[i], signal.threshold, signal.operator) === 'Active') duration++;
    else break;
  }
  const rank = value === undefined ? 0 : percentile(values, value);
  return {
    points,
    values,
    value,
    status,
    duration,
    percentile: rank,
    strength: value === undefined ? 0 : signal.operator === 'below' ? 100 - rank : rank,
    direction: values.length < 2 ? 'Unavailable' : values.at(-1)! > values.at(-2)! ? 'Rising' : 'Falling',
  };
}
