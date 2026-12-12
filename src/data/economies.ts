import type { Economy } from '../types/index';
import { makeSeries } from './markets';
import { clientLiveSeries } from './snapshot-client';
export const dimensions = [
  ['growth', 'Real GDP growth', '% YoY'],
  ['inflation', 'Consumer inflation', '% YoY'],
  ['policy', 'Policy rate', '%'],
  ['labour', 'Unemployment', '%'],
  ['credit', 'Private credit growth', '% YoY'],
  ['liquidity', 'Money supply growth', '% YoY'],
  ['housing', 'House-price growth', '% YoY'],
  ['trade', 'Current account', '% GDP'],
  ['fiscal', 'Fiscal balance', '% GDP'],
  ['currency', 'Currency index', 'index'],
] as const;
const seeds: [string, string, string, string, string, number[], string, string, string[]][] = [
  [
    'united-states',
    'United States',
    'US',
    'Americas',
    'Late expansion',
    [2.4, 2.7, 4.33, 4.1, 4.8, 4.2, 3.6, -3.8, -6.4, 96.88],
    'Consumption remains resilient while the price of capital stays restrictive. Inflation and labour data send an incomplete signal.',
    'Financing costs can reach households and smaller companies with a lag.',
    ['sp-500', 'nasdaq-100', 'us-10y'],
  ],
  [
    'india',
    'India',
    'IN',
    'Asia',
    'Domestic acceleration',
    [6.5, 3.2, 5.5, 5.1, 10.2, 9.4, 4.7, -0.8, -5.1, 101.3],
    'Domestic investment and service demand support a faster growth path. Imported energy remains a key external sensitivity.',
    'Higher oil prices can widen the external deficit and reduce purchasing power.',
    ['nifty-50', 'wti-crude'],
  ],
  [
    'china',
    'China',
    'CN',
    'Asia',
    'Disinflationary repair',
    [4.8, 0.1, 3.0, 5.0, 6.8, 7.1, -4.2, 2.1, -6.8, 98.2],
    'Industrial capacity supports production while property-related balance-sheet repair restrains domestic demand.',
    'Housing collateral and local-government finance remain linked.',
    ['wti-crude', 'gold'],
  ],
  [
    'japan',
    'Japan',
    'JP',
    'Asia',
    'Policy normalization',
    [1.2, 3.3, 0.5, 2.5, 2.6, 1.2, 3.1, 4.3, -3.2, 92.5],
    'Nominal growth and wages challenge a long period of low rates. The currency shapes imported prices and export earnings.',
    'Rapid currency moves can transmit through imported inflation and hedging costs.',
    ['nikkei-225', 'us-10y'],
  ],
  [
    'eurozone',
    'Eurozone',
    'EU',
    'Europe',
    'Uneven recovery',
    [1.1, 2.0, 2.0, 6.3, 2.8, 3.8, 2.7, 2.9, -3.1, 103.7],
    'Services and easing inflation offer support while industry remains exposed to external demand and energy costs.',
    'A single policy rate meets different national credit cycles.',
    ['stoxx-600', 'gold'],
  ],
  [
    'united-kingdom',
    'United Kingdom',
    'GB',
    'Europe',
    'Sticky disinflation',
    [1.3, 3.4, 4.25, 4.6, 2.2, 3.0, 2.1, -2.6, -5.4, 102.2],
    'Service-sector prices slow the return to stable inflation. Mortgage refinancing keeps policy transmission active.',
    'Domestic price persistence limits the pace of policy easing.',
    ['dxy', 'stoxx-600'],
  ],
];
export const economies: Economy[] = seeds.map(
  ([id, name, code, region, regime, v, summary, vulnerability, ms], k) => ({
    id,
    name,
    code,
    region,
    regime,
    summary,
    vulnerability,
    markets: ms,
    policy:
      'Monitor the gap between the policy rate and consumer inflation, then test the effect on credit and demand.',
    indicators: Object.fromEntries(
      dimensions.map(([key, label, unit], j) => [
        key,
        makeSeries(id + '-' + key, label, unit, v[j], k + j, key),
      ]),
    ),
  }),
);

/**
 * Economy id -> dimension -> published series id.
 *
 * Only dimensions backed by an ingested provider are listed. A dimension that
 * is absent keeps its illustrative reference series, and the UI's existing
 * 'illustrative' labels stay accurate. The Eurozone maps only inflation (EA20
 * HICP from Eurostat); Germany's national series is never used as a proxy.
 */
const LIVE_SERIES: Record<string, Record<string, string>> = {
  'united-states': {
    growth: 'us.gdp_growth',
    // Monthly CPI year-over-year is published alongside the annual World Bank
    // figure; the monthly series is the better measure of current inflation,
    // so it is the one the dossier shows. Both carry unit '% YoY'.
    inflation: 'us.cpi_yoy',
    labour: 'us.unemployment',
    policy: 'us.policy_rate',
    // Trade and fiscal are published as World Bank % of GDP balances, which is
    // exactly what the dimension labels claim - a balance, not a growth rate.
    trade: 'us.current_account',
    fiscal: 'us.fiscal_balance',
  },
  'united-kingdom': {
    growth: 'gb.gdp_growth',
    inflation: 'gb.inflation',
    labour: 'gb.unemployment',
    trade: 'gb.current_account',
    fiscal: 'gb.fiscal_balance',
  },
  japan: {
    growth: 'jp.gdp_growth',
    inflation: 'jp.inflation',
    labour: 'jp.unemployment',
    // World Bank publishes no general-government balance for Japan in this
    // indicator set, so the fiscal dimension keeps its reference series.
    trade: 'jp.current_account',
  },
  china: {
    growth: 'cn.gdp_growth',
    inflation: 'cn.inflation',
    labour: 'cn.unemployment',
    trade: 'cn.current_account',
  },
  india: {
    growth: 'in.gdp_growth',
    inflation: 'in.inflation',
    labour: 'in.unemployment',
    trade: 'in.current_account',
    fiscal: 'in.fiscal_balance',
  },
  eurozone: { inflation: 'ea20.hicp_inflation' },
};

for (const economy of economies) {
  const mapping = LIVE_SERIES[economy.id] ?? {};
  for (const [key, label, unit] of dimensions) {
    const published = clientLiveSeries(mapping[key] ?? '');
    if (!published) continue;
    economy.indicators[key] = {
      ...published,
      id: economy.id + '-' + key,
      label,
      // The provider's own unit wins: a level in % of GDP must never be
      // displayed as a year-over-year growth rate.
      unit: published.unit || unit,
    };
  }
}
export const economyById = (id: string) => economies.find((e) => e.id === id)!;
