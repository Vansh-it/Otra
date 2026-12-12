/**
 * Snapshot loader: the only place the frontend reads published backend data.
 *
 * The site is a static Astro build, so the data layer is a *build-time* JSON
 * import rather than a runtime fetch. `npm run data:sync` copies the
 * checksum-verified `backend/snapshots/snapshot.json` into
 * `src/data/generated/snapshot.json`; `prebuild` does it automatically.
 *
 * Design rules:
 *
 * - **Never fabricate.** If there is no snapshot, or a series is missing or
 *   malformed, the loader returns `null` and callers keep their explicitly
 *   illustrative reference series. A blank dataset is never rendered as a flat
 *   line at zero.
 * - **Sanitize at the trust boundary.** Everything originates from provider
 *   APIs, so ids, labels and units are stripped of control characters and
 *   length-capped before they reach the DOM. Astro/Svelte escape text by
 *   default; this removes hostile characters and prevents oversized payloads.
 * - **Reject non-finite numbers.** A `NaN`/`Infinity` from a provider must not
 *   reach a chart.
 */
import generated from './generated/snapshot.json';
import type { Point, Series } from '../types/index';

export type SnapshotSignal = {
  id: string;
  name: string;
  economy: string;
  indicator: string;
  threshold: number;
  operator: 'above' | 'below';
  unit: string;
  caveat: string;
  series: string[];
  observedAt: string | null;
  sources: string[];
  available: boolean;
  value: number | null;
  status: string;
  duration: number;
  percentile: number | null;
  strength: number | null;
  direction: string;
};

export type CurveTenor = { id: string; label: string; years: number; value: number | null };
export type YieldCurve = {
  available: boolean;
  asOf: string | null;
  source: string;
  tenors: CurveTenor[];
  spread10y2y: number | null;
  spread10y3m: number | null;
  classification: string;
};
export type FreshnessEntry = {
  id: string;
  label: string;
  unit: string;
  nativeFrequency: string;
  observations: number;
  latestPeriod: string | null;
  retrievedAt: string | null;
  sources: string[];
  status: string;
};

type RawPoint = Record<string, unknown>;
type RawSeries = Record<string, unknown>;

const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;

/** Strip control characters and cap length for anything rendered to the DOM. */
export function cleanText(value: unknown, max = 160): string {
  if (typeof value !== 'string') return '';
  let out = '';
  for (const char of value) {
    const code = char.codePointAt(0) ?? 0;
    // Control characters (including NUL) become a space; nothing else changes.
    out += code < 32 || code === 127 ? ' ' : char;
  }
  return out
    .replace(/[<>]/g, '')
    .trim()
    .slice(0, max);
}

function finite(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

function isoDate(value: unknown): string | null {
  return typeof value === 'string' && ISO_DATE.test(value) ? value : null;
}

function toPoints(raw: unknown): Point[] {
  if (!Array.isArray(raw)) return [];
  const points: Point[] = [];
  for (const item of raw as RawPoint[]) {
    const date = isoDate(item.date);
    const value = finite(item.value);
    if (!date || value === null) continue; // gaps are omitted, never zero-filled
    points.push({
      date,
      value,
      availableAt: isoDate(item.availableAt) ?? date,
      sourceId: cleanText(item.sourceId, 60) || 'unknown',
      unit: cleanText(item.unit, 40) || '',
      // The four published states are preserved exactly. An unrecognised or
      // missing status is never promoted to 'observed': 'provisional' is the
      // honest reading for a sourced point whose state we cannot confirm.
      status: pointStatus(item.status),
      revision: Number.isFinite(item.revision as number) ? Math.trunc(item.revision as number) : 0,
    });
  }
  return points.sort((a, b) => a.date.localeCompare(b.date));
}

const POINT_STATUSES = ['observed', 'revised', 'provisional', 'illustrative'] as const;

/** Pass a published point state through unchanged; never over-claim observed. */
export function pointStatus(raw: unknown): Point['status'] {
  return (POINT_STATUSES as readonly string[]).includes(String(raw))
    ? (raw as Point['status'])
    : 'provisional';
}

function toSeries(raw: RawSeries): Series | null {
  const id = cleanText(raw.id, 120);
  if (!id) return null;
  const points = toPoints(raw.points);
  const sourceIds = Array.isArray(raw.sourceIds)
    ? raw.sourceIds.map((s) => cleanText(s, 60)).filter(Boolean).slice(0, 12)
    : [];
  const nativeFrequency = Array.isArray(raw.nativeFrequency)
    ? raw.nativeFrequency.map((f) => cleanText(f, 20)).filter(Boolean)
    : cleanText(raw.nativeFrequency, 20) || undefined;
  return {
    id,
    label: cleanText(raw.label, 160) || id,
    unit: cleanText(raw.unit, 40) || '',
    // The provider's own cadence as published. Only a snapshot that predates
    // the native-frequency contract (or no snapshot at all) falls back to the
    // alignment grid, and `alignment` then says so explicitly.
    frequency: cleanText(raw.frequency, 20) || cleanText(raw.alignment, 20) || 'monthly',
    alignment: cleanText(raw.alignment, 20) || 'monthly',
    points,
    sourceIds,
    nativeFrequency,
    status: points.length ? 'available' : 'unavailable',
  };
}

const raw = generated as unknown as Record<string, unknown>;

const series: Series[] = Array.isArray(raw.series)
  ? (raw.series as RawSeries[]).map(toSeries).filter((s): s is Series => s !== null)
  : [];

const byId = new Map(series.map((s) => [s.id, s]));

/** Series that contain at least one real observation. */
export const liveSeriesList: Series[] = series.filter((s) => s.points.length > 0);

export function liveSeries(id: string): Series | null {
  const found = byId.get(id);
  return found && found.points.length > 0 ? found : null;
}

export const snapshotMeta = {
  available: liveSeriesList.length > 0,
  generatedAt: isoDate((raw.generated_at as string | undefined)?.slice(0, 10)),
  schemaVersion: cleanText(raw.schema_version, 10) || 'unknown',
  seriesCount: liveSeriesList.length,
  asOf: liveSeriesList.map((s) => s.points.at(-1)!.date).sort().at(-1) ?? null,
};

export const liveSignals: SnapshotSignal[] = Array.isArray(raw.signals)
  ? (raw.signals as Record<string, unknown>[]).map((s) => ({
      id: cleanText(s.id, 80),
      name: cleanText(s.name, 160),
      economy: cleanText(s.economy, 60),
      indicator: cleanText(s.indicator, 40),
      threshold: finite(s.threshold) ?? 0,
      operator: s.operator === 'below' ? 'below' : 'above',
      unit: cleanText(s.unit, 20),
      caveat: cleanText(s.caveat, 300),
      series: Array.isArray(s.series) ? s.series.map((x) => cleanText(x, 120)).filter(Boolean) : [],
      observedAt: isoDate(s.observedAt),
      sources: Array.isArray(s.sources) ? s.sources.map((x) => cleanText(x, 60)).filter(Boolean) : [],
      available: s.available === true,
      value: finite(s.value),
      status: cleanText(s.status, 20) || 'Unavailable',
      duration: finite(s.duration) ?? 0,
      percentile: finite(s.percentile),
      strength: finite(s.strength),
      direction: cleanText(s.direction, 20) || 'Unavailable',
    }))
  : [];

export const liveSignalById = new Map(liveSignals.map((s) => [s.id, s]));

const curveRaw = (raw.yieldCurve ?? null) as Record<string, unknown> | null;

export const yieldCurve: YieldCurve | null = curveRaw
  ? {
      available: curveRaw.available === true,
      asOf: isoDate(curveRaw.asOf),
      source: cleanText(curveRaw.source, 40) || 'us_treasury',
      tenors: Array.isArray(curveRaw.tenors)
        ? (curveRaw.tenors as Record<string, unknown>[])
            .map((t) => ({
              id: cleanText(t.id, 10),
              label: cleanText(t.label, 10),
              years: finite(t.years) ?? 0,
              value: finite(t.value),
            }))
            .filter((t) => t.id)
        : [],
      spread10y2y: finite(curveRaw.spread10y2y),
      spread10y3m: finite(curveRaw.spread10y3m),
      classification: cleanText(curveRaw.classification, 30) || 'Unavailable',
    }
  : null;

const freshnessRaw = (raw.freshness ?? null) as Record<string, unknown> | null;

export const freshness: FreshnessEntry[] = freshnessRaw && Array.isArray(freshnessRaw.series)
  ? (freshnessRaw.series as Record<string, unknown>[]).map((e) => ({
      id: cleanText(e.id, 120),
      label: cleanText(e.label, 160),
      unit: cleanText(e.unit, 40),
      nativeFrequency: cleanText(e.nativeFrequency, 20),
      observations: finite(e.observations) ?? 0,
      latestPeriod: isoDate(e.latestPeriod),
      retrievedAt: typeof e.retrievedAt === 'string' ? e.retrievedAt.slice(0, 32) : null,
      sources: Array.isArray(e.sources) ? e.sources.map((x) => cleanText(x, 60)).filter(Boolean) : [],
      status: cleanText(e.status, 20),
    }))
  : [];

export const freshnessBySource = freshness.reduce<Record<string, FreshnessEntry[]>>((acc, entry) => {
  for (const source of entry.sources.length ? entry.sources : ['unknown']) {
    (acc[source] ??= []).push(entry);
  }
  return acc;
}, {});
