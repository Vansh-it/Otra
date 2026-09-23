import type { Signal, TimeContext } from '../types/index';
import { economyById } from '../data/economies';
import { available, classify, percentile } from '../calculations';
export function signalReading(signal: Signal, ctx: TimeContext) {
  const economy = economyById(signal.economy);
  const raw =
    signal.indicator === 'real'
      ? economy.indicators.policy.points.map((p, i) => ({
          ...p,
          value: p.value - economy.indicators.inflation.points[i].value,
          unit: 'pp',
        }))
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
