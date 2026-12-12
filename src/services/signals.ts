import type { Point, Series, Signal, TimeContext } from '../types/index';
import { economyById } from '../data/economies';
import { available, classify, percentile } from '../calculations';
import { liveSignalById, snapshotMeta } from '../data/snapshot-meta';

/**
 * Signal readings, reconciled with the published pipeline.
 *
 * Two computations exist and they are deliberately kept equivalent:
 *
 * * **Local** — points → chronological values → classify/percentile/duration,
 *   exactly as `otra.signals.signal_reading` does in Python, filtered through
 *   the Time Machine's `available()` so a historical date reads as-of.
 * * **Published** — the reading the pipeline wrote into the checksum-verified
 *   snapshot. When the selected date reaches the published observation, the
 *   pipeline's numbers win: they are the authoritative computation over the
 *   same chronological series, and the product must not display a different
 *   answer than the one it publishes.
 *
 * A signal whose inputs have no verified observation reads **Unavailable**
 * rather than a number derived from the illustrative reference series — the
 * pipeline reports those as unavailable too, and two contradictory answers on
 * one screen would be worse than one honest gap.
 */

/** Human unit for one observation at a series' native cadence. */
const CADENCE_UNITS: Record<string, string> = {
  daily: 'days',
  weekly: 'weeks',
  monthly: 'months',
  quarterly: 'quarters',
  annual: 'years',
  event: 'observations',
};

/**
 * The series a signal reads. `real` (policy minus inflation) reads two legs;
 * everything else reads one dimension of its economy.
 */
function inputSeries(signal: Signal): Series[] {
  const economy = economyById(signal.economy);
  if (signal.indicator === 'real') {
    return [economy.indicators['policy'], economy.indicators['inflation']].filter(
      (s): s is Series => Boolean(s),
    );
  }
  const series = economy.indicators[signal.indicator];
  return series ? [series] : [];
}

/** True when every input leg is backed by a provider, not the reference set. */
function inputsSourced(signal: Signal): boolean {
  const legs = inputSeries(signal);
  return legs.length > 0 && legs.every((s) => s.sourceIds.some((id) => id !== 'otra-reference'));
}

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

/** The published reading shape this module can adopt. */
type PublishedReading = {
  available: boolean;
  value: number | null;
  status: string;
  duration: number;
  percentile: number | null;
  strength: number | null;
  direction: string;
  observedAt: string | null;
};

export type SignalReadingView = ReturnType<typeof signalReading>;

export function signalReading(signal: Signal, ctx: TimeContext) {
  const economy = economyById(signal.economy);
  const legs = inputSeries(signal);
  const raw =
    signal.indicator === 'real'
      ? realRate(economy.indicators['policy'].points, economy.indicators['inflation'].points)
      : economy.indicators[signal.indicator].points;
  const points = available(raw, ctx);
  const values = points.map((p) => p.value);
  const value = values.at(-1);
  const status =
    value === undefined ? 'Unavailable' : classify(value, signal.threshold, signal.operator);
  let duration = 0;
  for (let i = values.length - 1; i >= 0; i--) {
    if (classify(values[i], signal.threshold, signal.operator) === 'Active') duration++;
    else break;
  }
  const rank = value === undefined ? 0 : percentile(values, value);

  // `real` is a point-wise subtraction on the shared month-end grid, so its
  // observations arrive monthly whatever cadence the two legs publish at.
  const cadence = signal.indicator === 'real' ? 'monthly' : legs[0]?.frequency ?? 'monthly';
  const periodUnit = CADENCE_UNITS[cadence] ?? 'observations';

  const computed = {
    points,
    values,
    value,
    status,
    duration,
    percentile: rank,
    strength: value === undefined ? 0 : signal.operator === 'below' ? 100 - rank : rank,
    direction:
      values.length < 2 ? 'Unavailable' : values.at(-1)! > values.at(-2)! ? 'Rising' : 'Falling',
    cadence,
    periodUnit,
    /** True when the displayed scalars come from the published pipeline. */
    published: false,
    observedAt: null as string | null,
  };

  // No snapshot bundled: the site is running on the illustrative reference
  // dataset alone, and local computation is all there is.
  if (!snapshotMeta.available) return computed;

  const live: PublishedReading | undefined = liveSignalById.get(signal.id);
  if (!live) return computed;

  const empty: typeof computed = {
    ...computed,
    value: undefined,
    status: 'Unavailable',
    duration: 0,
    percentile: 0,
    strength: 0,
    direction: 'Unavailable',
    published: true,
  };

  // Inputs unsourced (or the pipeline has no reading): never present a number
  // the published data does not have.
  if (!inputsSourced(signal) || !live.available || live.value === null) return empty;

  const covered = live.observedAt === null || ctx.date >= live.observedAt;
  if (!covered) {
    // The selected date is earlier than the published reading: compute the
    // as-of reading locally over the same sourced series.
    return computed;
  }

  return {
    ...computed,
    value: live.value,
    status: live.status,
    duration: live.duration,
    percentile: live.percentile ?? computed.percentile,
    strength: live.strength ?? computed.strength,
    direction: live.direction,
    published: true,
    observedAt: live.observedAt,
  };
}
