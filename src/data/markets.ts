import type { Market, Series } from '../types/index';
import { round } from '../calculations';
import { clientLiveSeries } from './snapshot-client';
// Deterministic illustrative series, not downloaded market observations.
export function makeSeries(
  id: string,
  label: string,
  unit: string,
  end: number,
  seed: number,
  kind = 'market',
): Series {
  const points = Array.from({ length: 126 }, (_, i) => {
    const t = i / 125;
    const d = new Date(Date.UTC(2015, 0 + i + 1, 0));
    let value: number;
    if (kind === 'market') {
      const drift = (0.6 + seed * 0.07) * t;
      const cycle = 0.055 * Math.sin(i * 0.49 + seed) + 0.025 * Math.sin(i * 1.91 + seed);
      const covid = -0.3 * Math.exp(-(((i - 62) / 1.8) ** 2));
      const tightening = -0.19 * Math.exp(-(((i - 92) / 6) ** 2));
      value = Math.exp(drift + cycle + covid + tightening);
    } else {
      value =
        end +
        Math.sin(i * 0.12 + seed) * (0.6 + seed * 0.09) +
        Math.sin(i * 0.31) * 0.24 +
        (kind === 'inflation'
          ? 5 * Math.exp(-(((i - 88) / 10) ** 2))
          : kind === 'growth'
            ? -7 * Math.exp(-(((i - 63) / 2) ** 2))
            : kind === 'policy'
              ? 2 * Math.exp(-(((i - 106) / 12) ** 2))
              : 0);
    }
    const date = d.toISOString().slice(0, 10);
    return {
      date,
      value,
      availableAt: date,
      sourceId: 'otra-reference',
      unit,
      status: 'illustrative' as const,
    };
  });
  const delta = points.at(-1)!.value;
  points.forEach(
    (p) => (p.value = round(kind === 'market' ? (p.value / delta) * end : p.value - delta + end)),
  );
  return { id, label, unit, frequency: 'monthly', points, sourceIds: ['otra-reference'] };
}
const seeds: [string, string, string, string, string, string, number, number, string, string, string][] = [
  [
    'sp-500',
    'S&P 500',
    'SPX',
    'Equity',
    'United States',
    'index',
    6173.07,
    1,
    '#8b3147',
    'united-states',
    'Earnings resilience meets a narrow leadership base. Watch the relationship between financing costs and equity duration.',
  ],
  [
    'nasdaq-100',
    'Nasdaq 100',
    'NDX',
    'Equity',
    'United States',
    'index',
    22679.01,
    3,
    '#46678a',
    'united-states',
    'Concentration makes index returns unusually sensitive to a small group of companies and long-duration earnings.',
  ],
  [
    'nifty-50',
    'NIFTY 50',
    'NIFTY',
    'Equity',
    'India',
    'index',
    25517.05,
    2,
    '#9b7743',
    'india',
    'Domestic credit, investment and external capital flows interact. Currency pressure can offset local equity strength.',
  ],
  [
    'nikkei-225',
    'Nikkei 225',
    'N225',
    'Equity',
    'Japan',
    'index',
    40487.39,
    4,
    '#6b6f97',
    'japan',
    'Wage growth and monetary normalization change the balance between exporters, domestic demand and the yen.',
  ],
  [
    'stoxx-600',
    'STOXX Europe 600',
    'SXXP',
    'Equity',
    'Europe',
    'index',
    541.52,
    5,
    '#54796f',
    'eurozone',
    'Industrial momentum and financial conditions pull in different directions across member economies.',
  ],
  [
    'gold',
    'Gold',
    'XAU',
    'Commodity',
    'Global',
    'USD/oz',
    3303.14,
    6,
    '#ab8543',
    'united-states',
    'Real yields, the dollar and demand for reserves interact. Gold is not a stable inflation hedge at every horizon.',
  ],
  [
    'wti-crude',
    'WTI Crude',
    'WTI',
    'Commodity',
    'Global',
    'USD/bbl',
    65.11,
    7,
    '#99786e',
    'china',
    'Supply constraints and demand expectations transmit quickly into inflation and purchasing power.',
  ],
  [
    'dxy',
    'US Dollar Index',
    'DXY',
    'FX',
    'Global',
    'index',
    96.88,
    0,
    '#64778e',
    'united-states',
    'Dollar strength can tighten global financing conditions for borrowers with dollar liabilities.',
  ],
  [
    'bitcoin',
    'Bitcoin',
    'BTC',
    'Digital',
    'Global',
    'USD',
    107135.0,
    10,
    '#b77c46',
    'united-states',
    'Large drawdowns and liquidity sensitivity distinguish digital assets from established macro hedges.',
  ],
  [
    'us-10y',
    'US 10-year Treasury',
    'US10Y',
    'Rates',
    'United States',
    '%',
    4.23,
    2,
    '#496b72',
    'united-states',
    'Policy expectations and the term premium shape the benchmark discount rate for global capital.',
  ],
];
export const markets: Market[] = seeds.map(
  ([id, name, ticker, assetClass, region, unit, value, seed, color, economy, note]) => ({
    id,
    name,
    ticker,
    assetClass,
    region,
    unit,
    color,
    economy,
    note,
    focus:
      assetClass === 'Rates'
        ? 'The price of duration'
        : assetClass === 'Commodity'
          ? 'Real assets, global transmission'
          : 'Price, participation and the macro cycle',
    series: makeSeries(id, name, unit, value, seed, assetClass === 'Rates' ? 'policy' : 'market'),
  }),
);

/**
 * Market id -> published series id.
 *
 * Gold, WTI and the broad dollar index resolve only when a FRED key is
 * configured; without it they keep their explicitly illustrative reference
 * series. The five equity indices are deliberately absent: no free,
 * redistributable daily source was verified, so they are never substituted
 * with a different instrument.
 */
const LIVE_SERIES: Record<string, string> = {
  bitcoin: 'crypto.bitcoin',
  'us-10y': 'mkt.us10y',
  gold: 'mkt.gold',
  'wti-crude': 'mkt.wti',
  dxy: 'mkt.dxy',
};

for (const market of markets) {
  const published = clientLiveSeries(LIVE_SERIES[market.id] ?? '');
  if (!published) continue;
  market.series = {
    ...published,
    id: market.id,
    label: market.name,
    unit: published.unit || market.unit,
  };
}
export const marketById = (id: string) => markets.find((m) => m.id === id)!;
