/**
 * Build-time data for the public landing page.
 *
 * Every number, label and observation on the landing page comes from the
 * current repository registries and the checksum-verified published snapshot.
 * Nothing here is a hardcoded statistic: when the snapshot or a registry
 * changes, the landing page changes with it.
 *
 * This module is imported only in Astro frontmatter, so the full snapshot is
 * never shipped to the browser. Components receive small, serialisable slices.
 */
import rawSnapshot from './generated/snapshot.json';
import { snapshotMeta } from './snapshot-summary';
import { freshness, liveSignals } from './snapshot-meta';
import { markets } from './markets';
import { economies } from './economies';
import { events } from './history';
import { labs, signals as signalDefs } from './editorial';

type RawPoint = { date: string; value: number; status?: string; sourceId?: string; unit?: string };
type RawSeries = { id: string; label?: string; points: RawPoint[]; sourceIds?: string[] };

const ALL_SERIES = (rawSnapshot as unknown as { series: RawSeries[] }).series ?? [];
const TOTAL_POINTS = ALL_SERIES.reduce((sum, s) => sum + (s.points?.length ?? 0), 0);

const PROVIDER_LABELS: Record<string, string> = {
  fred: 'FRED',
  us_treasury: 'US Treasury',
  world_bank: 'World Bank',
  ecb: 'ECB',
  eurostat: 'Eurostat',
  coingecko: 'CoinGecko',
  bls: 'BLS',
};

const providerIds = [
  ...new Set(freshness.flatMap((entry) => entry.sources).filter((id) => id !== 'unknown')),
];
const providerNames = providerIds.map((id) => PROVIDER_LABELS[id] ?? id.replaceAll('_', ' '));
const providerLabel = (id: string) => PROVIDER_LABELS[id] ?? id.replaceAll('_', ' ');

/** Normalise a series tail to an index starting at 100, preserving gaps. */
function sparkline(points: RawPoint[], count = 44): number[] {
  const tail = points.slice(-count);
  if (!tail.length || tail[0].value === 0) return [];
  const base = tail[0].value;
  return tail.map((p) => Number(((p.value / base) * 100).toFixed(2)));
}

const SOURCED_MARKET_SERIES: [string, string][] = [
  ['crypto.bitcoin', 'bitcoin'],
  ['mkt.us10y', 'us-10y'],
  ['mkt.wti', 'wti-crude'],
  ['mkt.dxy', 'dxy'],
];

const marketInstruments = SOURCED_MARKET_SERIES.flatMap(([seriesId, marketId]) => {
  const series = ALL_SERIES.find((s) => s.id === seriesId);
  const market = markets.find((m) => m.id === marketId);
  if (!series || !market || !series.points?.length) return [];
  const tail = series.points.slice(-44);
  return [
    {
      id: market.id,
      name: market.name,
      ticker: market.ticker,
      color: market.color,
      unit: series.points.at(-1)?.unit ?? market.unit,
      latest: tail.at(-1)!.value,
      latestPeriod: tail.at(-1)!.date,
      source: providerLabel(tail.at(-1)?.sourceId ?? 'unknown'),
      points: sparkline(series.points),
    },
  ];
});

const illustrativeInstruments = markets
  .filter((m) => m.series.sourceIds.includes('otra-reference'))
  .map((m) => m.name);

const economyQuadrant = economies.map((e) => {
  const growth = e.indicators.growth.points.at(-1);
  const inflation = e.indicators.inflation.points.at(-1);
  const growthSourced = !e.indicators.growth.sourceIds.includes('otra-reference');
  const inflationSourced = !e.indicators.inflation.sourceIds.includes('otra-reference');
  return {
    id: e.id,
    name: e.name,
    code: e.code,
    regime: e.regime,
    growth: growth?.value ?? null,
    inflation: inflation?.value ?? null,
    growthSourced,
    inflationSourced,
    growthPeriod: growth?.date ?? null,
    inflationPeriod: inflation?.date ?? null,
  };
});

const signalRows = (liveSignals.length ? liveSignals : signalDefs).map((signal) => {
  const live = signal as (typeof liveSignals)[number];
  const def = signalDefs.find((d) => d.id === signal.id);
  return {
    id: signal.id,
    name: signal.name,
    economy: signal.economy ?? def?.economy ?? '',
    status: live.status ?? 'Unavailable',
    direction: live.direction ?? 'Unavailable',
    available: live.available ?? false,
    strength: live.strength ?? null,
    percentile: live.percentile ?? null,
    duration: live.duration ?? 0,
    value: live.value ?? null,
    threshold: live.threshold ?? def?.threshold ?? null,
    operator: live.operator ?? def?.operator ?? 'above',
    unit: live.unit ?? def?.unit ?? '',
    category: def?.category ?? 'Macro',
  };
});

const availableSignals = signalRows.filter((s) => s.available);
const unavailableSignals = signalRows.filter((s) => !s.available);

/* Provenance section: one real published series from the snapshot. */
const PROVENANCE_SERIES_ID = 'us.cpi_yoy';
const provenanceRaw = ALL_SERIES.find((s) => s.id === PROVENANCE_SERIES_ID);
const provenanceFreshness = freshness.find((entry) => entry.id === PROVENANCE_SERIES_ID);
const provenancePoints = (provenanceRaw?.points ?? []).slice(-120).map((p) => ({
  date: p.date,
  value: p.value,
  status: p.status ?? 'provisional',
  sourceId: p.sourceId ?? 'unknown',
}));

const provenance = {
  id: PROVENANCE_SERIES_ID,
  label: provenanceFreshness?.label ?? provenanceRaw?.label ?? 'Published series',
  provider: (provenanceFreshness?.sources ?? provenanceRaw?.sourceIds ?? [])
    .map(providerLabel)
    .join(', '),
  latestPeriod: provenanceFreshness?.latestPeriod ?? provenancePoints.at(-1)?.date ?? null,
  frequency: provenanceFreshness?.nativeFrequency ?? 'monthly',
  status: provenanceFreshness?.status ?? 'available',
  observations: provenanceFreshness?.observations ?? provenancePoints.length,
  retrievedAt: provenanceFreshness?.retrievedAt ?? null,
  unit: provenanceFreshness?.unit ?? '',
  points: provenancePoints,
};

const historyEvents = [...events]
  .sort((a, b) => a.start.localeCompare(b.start))
  .map((event) => ({
    id: event.id,
    title: event.title,
    start: event.start,
    end: event.end,
    year: event.start.slice(0, 4),
    region: event.region,
    type: event.type,
    severity: event.severity,
    tier: event.tier,
    summary: event.summary,
    replay: event.tier === 1,
  }));

const replayCount = events.filter((event) => event.tier === 1).length;

const bankingEvent = events.find((event) => event.id === 'banking-stress') ?? events[0];
const researchExample = {
  question: 'What turns a banking shock into a wider economic cost?',
  eventTitle: bankingEvent?.title ?? 'Historical dossier',
  eventHref: `/history/${bankingEvent?.id ?? events[0]?.id ?? ''}`,
  answer: [
    bankingEvent?.trigger ?? '',
    bankingEvent?.channel ?? '',
    bankingEvent?.impact ?? '',
  ].filter(Boolean),
  source: 'Federal Reserve History',
  sourceHref: '/sources#fed-history',
};

export const landingData = {
  snapshot: {
    available: snapshotMeta.available,
    asOf: snapshotMeta.asOf,
    generatedAt: snapshotMeta.generatedAt,
    schemaVersion: snapshotMeta.schemaVersion,
  },
  metrics: {
    providers: providerNames.length,
    providerNames,
    series: ALL_SERIES.length,
    points: TOTAL_POINTS,
    economies: economies.length,
    events: events.length,
    labs: labs.length,
    conditions: signalRows.length,
    conditionsAvailable: availableSignals.length,
    conditionsUnavailable: unavailableSignals.length,
    replays: replayCount,
    sourcedInstruments: marketInstruments.length,
    illustrativeInstruments: illustrativeInstruments.length,
  },
  markets: marketInstruments,
  illustrativeInstruments,
  economies: economyQuadrant,
  signals: signalRows,
  signalSummary: {
    total: signalRows.length,
    available: availableSignals.length,
    unavailable: unavailableSignals.length,
  },
  provenance,
  events: historyEvents,
  research: researchExample,
};
