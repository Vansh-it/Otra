import type { Point, TimeContext } from '../types/index.ts';
import { snapshotMeta } from '../data/snapshot-summary.ts';

/**
 * The end of the deterministic illustrative reference dataset. Used **only**
 * as the fallback ceiling when no published snapshot is bundled (a fresh
 * clone keeps its explicit empty placeholder). It is not the product's
 * current date.
 */
export const REFERENCE_DATE = '2025-06-30';

/**
 * The latest date the published snapshot actually supports, derived from the
 * checksum-verified snapshot metadata — never from the machine's clock.
 *
 * This is the maximum of every series' own last point, so a user can select
 * any date through the newest verified observation. Each series still shows
 * only the points it genuinely has: a series whose data ends earlier simply
 * displays its own last available observation, it never borrows another
 * series' recency.
 */
export const AS_OF: string = snapshotMeta.asOf ?? REFERENCE_DATE;
export const round = (n: number, d = 2) => Number(n.toFixed(d));
export const mean = (a: number[]) => (a.length ? a.reduce((s, v) => s + v, 0) / a.length : 0);
export function stdev(a: number[]) {
  const m = mean(a);
  return a.length > 1 ? Math.sqrt(a.reduce((s, v) => s + (v - m) ** 2, 0) / (a.length - 1)) : 0;
}
export function returns(a: number[]) {
  return a.slice(1).map((v, i) => (a[i] === 0 ? 0 : (v / a[i] - 1) * 100));
}
export function normalize(a: number[], base = 100) {
  return !a.length || a[0] === 0 ? [] : a.map((v) => (v / a[0]) * base);
}
export function drawdowns(a: number[]) {
  let peak = 0;
  return a.map((v) => {
    peak = Math.max(peak, v);
    return peak === 0 ? 0 : (v / peak - 1) * 100;
  });
}
export function percentile(a: number[], v: number) {
  return a.length ? (100 * a.filter((n) => n <= v).length) / a.length : 0;
}
export function correlation(a: number[], b: number[]) {
  const n = Math.min(a.length, b.length);
  if (n < 3) return null;
  const x = a.slice(-n),
    y = b.slice(-n),
    mx = mean(x),
    my = mean(y);
  const denominator = Math.sqrt(
    x.reduce((s, v) => s + (v - mx) ** 2, 0) * y.reduce((s, v) => s + (v - my) ** 2, 0),
  );
  return denominator ? x.reduce((s, v, i) => s + (v - mx) * (y[i] - my), 0) / denominator : null;
}
export function rollingVol(a: number[], window = 12) {
  const r = returns(a);
  return a.map((_, i) => (i < window ? 0 : stdev(r.slice(i - window, i)) * Math.sqrt(12)));
}
export function rollingCorrelation(a: number[], b: number[], window = 12) {
  return a.map((_, i) =>
    i < window ? 0 : (correlation(a.slice(i - window, i), b.slice(i - window, i)) ?? 0),
  );
}
export function available(points: Point[], ctx: TimeContext) {
  return points.filter((p) => p.date <= ctx.date && (ctx.mode === 'later' || p.availableAt <= ctx.date));
}
export function readContext(search = ''): TimeContext {
  const q = new URLSearchParams(search),
    t = q.get('t');
  const valid =
    !!t &&
    /^\d{4}-\d{2}-\d{2}$/.test(t) &&
    !Number.isNaN(Date.parse(t)) &&
    new Date(t).toISOString().slice(0, 10) === t &&
    t <= AS_OF &&
    t >= '1929-01-01';
  return { date: valid ? t : AS_OF, mode: q.get('mode') === 'then' ? 'then' : 'later', active: valid };
}
export const fmt = (v: number | undefined, d = 2) =>
  v === undefined
    ? 'Not available'
    : new Intl.NumberFormat('en-US', { maximumFractionDigits: d, minimumFractionDigits: d }).format(v);
export const signed = (v: number, d = 2) => (v > 0 ? '+' : '') + fmt(v, d);
export const dateLabel = (d: string) =>
  new Date(d + 'T12:00:00Z').toLocaleDateString('en-GB', {
    day: '2-digit',
    month: 'short',
    year: 'numeric',
    timeZone: 'UTC',
  });
export const periodReturn = (v: number[], months: number) =>
  v.length > months && v[v.length - 1 - months] !== 0 ? (v.at(-1)! / v[v.length - 1 - months] - 1) * 100 : 0;
export function episodeList(values: number[], dates: string[], threshold = -10) {
  const dd = drawdowns(values);
  let start = -1,
    trough = 0;
  const out: { start: string; end: string; depth: number; months: number; recovered: boolean }[] = [];
  for (let i = 0; i < dd.length; i++) {
    if (dd[i] < threshold && start < 0) {
      start = i;
      trough = dd[i];
    }
    if (start >= 0) {
      trough = Math.min(trough, dd[i]);
      if (dd[i] >= -0.01 || i === dd.length - 1) {
        out.push({
          start: dates[start],
          end: dates[i],
          depth: round(trough),
          months: i - start,
          recovered: dd[i] >= -0.01,
        });
        start = -1;
      }
    }
  }
  return out;
}
export function classify(value: number, threshold: number, operator: 'above' | 'below') {
  const active = operator === 'above' ? value > threshold : value < threshold;
  return active
    ? 'Active'
    : Math.abs(value - threshold) < Math.abs(threshold) * 0.15 + 0.2
      ? 'Watch'
      : 'Inactive';
}
export function nextFrame(index: number, length: number, direction = 1) {
  return Math.max(0, Math.min(length - 1, index + direction));
}
export function similarity(a: number[], b: number[]) {
  const n = Math.min(a.length, b.length);
  if (n < 3) return null;
  const sa = stdev(a),
    sb = stdev(b);
  if (!sa || !sb) return null;
  const ma = mean(a),
    mb = mean(b);
  const distance = Math.sqrt(mean(a.slice(0, n).map((v, i) => ((v - ma) / sa - (b[i] - mb) / sb) ** 2)));
  return Math.max(0, 100 * (1 - distance / 2));
}
