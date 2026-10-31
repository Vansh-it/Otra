import type { Edition, Article, Source, Signal } from '../types/index';
import { events } from './history';
export const editions: Edition[] = [
  {
    id: 'current',
    name: 'The reference edition',
    date: '2025-06-30',
    lead: 'the-price-of-resilience',
    subtitle: 'Growth holds. The distribution of risk changes.',
    event: 'inflation-cycle',
  },
  {
    id: 'september-2008',
    name: 'September 2008',
    date: '2008-09-30',
    lead: 'when-trust-broke',
    subtitle: 'The week that rewrote the financial system.',
    event: 'global-financial-crisis',
  },
  {
    id: 'march-2000',
    name: 'March 2000',
    date: '2000-03-31',
    lead: 'the-future-at-any-price',
    subtitle: 'Innovation is real. Valuation still matters.',
    event: 'dot-com',
  },
  {
    id: 'october-1987',
    name: 'October 1987',
    date: '1987-10-31',
    lead: 'one-monday',
    subtitle: 'A market discovers the limits of liquidity.',
    event: 'black-monday',
  },
  {
    id: 'march-2020',
    name: 'March 2020',
    date: '2020-03-31',
    lead: 'the-world-stops',
    subtitle: 'An economic sudden stop without a conventional precedent.',
    event: 'covid-crash',
  },
];
const leadTitles = [
  'The price of resilience',
  'When trust broke',
  'The future, at any price',
  'One Monday. A global reckoning.',
  'When the world stopped',
];
export const articles: Article[] = editions.flatMap((ed, i) => {
  const ev = events.find((e) => e.id === ed.event)!;
  return ['Analysis', 'Policy note', 'Data brief'].map((type, j) => ({
    id: j === 0 ? ed.lead : ed.lead + '-' + (j === 1 ? 'policy' : 'data'),
    headline:
      j === 0
        ? leadTitles[i]
        : j === 1
          ? [
              'The long road from restraint to relief',
              'A backstop for a system without trust',
              'Easing after the technology boom',
              'Liquidity after the closing bell',
              'Policy across an economic sudden stop',
            ][i]
          : [
              'Resilience beneath the aggregate',
              'The collateral behind the crisis',
              'A valuation is a set of assumptions',
              'When portfolio insurance met the market',
              'Reading a discontinuity in the data',
            ][i],
    deck: j === 0 ? ed.subtitle : j === 1 ? ev.policy : ev.vulnerability,
    type,
    edition: ed.id,
    date: ed.date,
    event: ev.id,
    economy: 'united-states',
    market: 'sp-500',
    paragraphs:
      j === 1
        ? [
            ev.policy,
            'Policy operates through several channels: the cost of funding, the availability of liquidity and the willingness to bear risk. ' +
              ev.channel,
            'The initial constraint matters when assessing the response. ' +
              ev.trigger +
              ' A measure that supports funding cannot by itself remove every underlying balance-sheet loss.',
            ev.impact + ' The distribution and timing of support shape the path back to activity.',
            ev.consequence +
              ' This note is retrospective; the numerical reconstruction illustrates the mechanism rather than reproducing official policy observations.',
          ]
        : j === 2
          ? [
              ev.vulnerability,
              'A market price compresses assumptions about future cash flows, discount rates and liquidity into a single observation. ' +
                ev.trigger,
              'Read the trajectory alongside its scale and sampling frequency. The event chart starts at 100 and uses seven constructed frames; it cannot resolve the day-to-day sequence of transactions.',
              ev.channel +
                ' This is the economic hypothesis behind the visual, not a statistical claim established by the path.',
              'The reconstruction is deliberately separate from an official data series. Compare its shape with another episode, then examine the funding structures and policy constraints that the same shape can hide.',
            ]
          : j === 0 && i === 0
            ? [
                'An expansion can continue even while the balance of risks changes. The reference dataset places growth and inflation on different paths across the six economies: domestic demand remains stronger in some regions, while balance-sheet repair limits the recovery elsewhere.',
                'Aggregate market performance can conceal this divergence. A rising equity index is not evidence that every sector or household is benefiting equally. Financing costs, cash buffers and the timing of refinancing determine how policy reaches the real economy.',
                'The useful question is therefore not simply whether markets are higher. It is which conditions support those gains, which contradict them, and how a change in one part of the system might transmit to another.',
                'Historical episodes offer a disciplined vocabulary for these relationships. They cannot establish a forecast. Policy frameworks, market structure and the distribution of leverage differ materially between periods.',
              ]
            : [
                ev.summary,
                ev.trigger + ' ' + ev.vulnerability,
                ev.channel + ' ' + ev.impact,
                ev.policy,
                ev.consequence,
                'This is an original retrospective reconstruction. The accompanying paths are illustrative and should not be interpreted as a point-in-time historical data release.',
              ],
  }));
});
export const sources: Source[] = [
  {
    id: 'otra-reference',
    name: 'OTRA reference dataset',
    publisher: 'OTRA',
    url: '/methodology',
    coverage:
      'Every numerical series without a published provider observation: deterministic illustrative reference data, 2015–June 2025. Crisis paths are separate illustrative reconstructions.',
    frequency: 'Monthly / event frames',
    units: 'Index, %, USD; specified per series',
    revisions: 'Version 1.0, frozen 30 Jun 2025. No release vintages; no live feed.',
  },
  {
    id: 'fred',
    name: 'Economic time series',
    publisher: 'Federal Reserve Bank of St. Louis',
    url: 'https://fred.stlouisfed.org/',
    coverage:
      'Live ingestion through the backend pipeline: effective fed funds rate (DFF and monthly FEDFUNDS), CPI-U percent change from a year ago, WTI crude, broad dollar index and US M2. Requires a free API key held outside the repository.',
    frequency: 'Daily to annual',
    units: 'Dataset dependent',
    revisions: 'Many macro series are revised; ALFRED maintains vintages.',
  },
  {
    id: 'fed-history',
    name: 'Financial and economic history',
    publisher: 'Federal Reserve History',
    url: 'https://www.federalreservehistory.org/essays',
    coverage:
      'Historical context and crisis chronology. Narrative reference, not the source of synthetic chart values.',
    frequency: 'Editorial',
    units: 'Not applicable',
    revisions: 'Historical essays may be updated.',
  },
  {
    id: 'imf',
    name: 'World Economic Outlook',
    publisher: 'International Monetary Fund',
    url: 'https://www.imf.org/en/Publications/WEO',
    coverage: 'Reference for international macro definitions; no live WEO figures are reproduced.',
    frequency: 'Semiannual',
    units: '%, national currency, USD',
    revisions: 'Estimates and projections are revised between editions.',
  },
  {
    id: 'bis',
    name: 'Credit and financial statistics',
    publisher: 'Bank for International Settlements',
    url: 'https://data.bis.org/',
    coverage: 'Reference for credit, exchange rates and property-price methodology.',
    frequency: 'Monthly / quarterly',
    units: 'Indices, %, currency',
    revisions: 'Reporting and methodological revisions occur.',
  },
];
export const signals: Signal[] = [
  {
    id: 'restrictive-rates',
    name: 'Restrictive real rates',
    category: 'Policy',
    definition: 'Policy rate exceeds consumer inflation by more than one percentage point.',
    indicator: 'real',
    economy: 'united-states',
    market: 'us-10y',
    threshold: 1,
    operator: 'above',
    unit: 'pp',
    caveat: 'An ex-post real rate is not a measure of the neutral rate.',
  },
  {
    id: 'disinflation',
    name: 'Disinflation pressure',
    category: 'Inflation',
    definition: 'Annual consumer inflation is below 2.5%.',
    indicator: 'inflation',
    economy: 'eurozone',
    market: 'stoxx-600',
    threshold: 2.5,
    operator: 'below',
    unit: '% YoY',
    caveat: 'A low level does not by itself establish a falling inflation trend.',
  },
  {
    id: 'labour-softening',
    name: 'Labour softening',
    category: 'Labour',
    definition: 'Unemployment exceeds 4% in the reference series.',
    indicator: 'labour',
    economy: 'united-states',
    market: 'sp-500',
    threshold: 4,
    operator: 'above',
    unit: '%',
    caveat: 'Participation changes and structural unemployment affect interpretation.',
  },
  {
    id: 'credit-expansion',
    name: 'Credit expansion',
    category: 'Credit',
    definition: 'Private credit growth exceeds 8% year over year.',
    indicator: 'credit',
    economy: 'india',
    market: 'nifty-50',
    threshold: 8,
    operator: 'above',
    unit: '% YoY',
    caveat: 'Credit quality and the distribution of lending are not captured.',
  },
  {
    id: 'housing-contraction',
    name: 'Housing contraction',
    category: 'Credit',
    definition: 'House-price growth is negative.',
    indicator: 'housing',
    economy: 'china',
    market: 'wti-crude',
    threshold: 0,
    operator: 'below',
    unit: '% YoY',
    caveat: 'An aggregate price index does not capture transaction volumes.',
  },
  {
    id: 'liquidity-expansion',
    name: 'Liquidity expansion',
    category: 'Liquidity',
    definition: 'Money supply growth exceeds 6% year over year.',
    indicator: 'liquidity',
    economy: 'china',
    market: 'gold',
    threshold: 6,
    operator: 'above',
    unit: '% YoY',
    caveat: 'Money growth and market funding liquidity are different concepts.',
  },
  {
    id: 'inflation-persistence',
    name: 'Inflation persistence',
    category: 'Inflation',
    definition: 'Consumer inflation remains above 3%.',
    indicator: 'inflation',
    economy: 'united-kingdom',
    market: 'dxy',
    threshold: 3,
    operator: 'above',
    unit: '% YoY',
    caveat: 'Base effects can move annual inflation without a change in underlying pressure.',
  },
  {
    id: 'external-deficit',
    name: 'External funding need',
    category: 'External',
    definition: 'The current-account deficit exceeds 3% of GDP.',
    indicator: 'trade',
    economy: 'united-states',
    market: 'dxy',
    threshold: -3,
    operator: 'below',
    unit: '% GDP',
    caveat: 'Reserve-currency status and capital-flow composition change the risk.',
  },
];
export const labs = [
  ['correlation', 'Correlation Lab', 'When do markets move together?', '01'],
  ['condition-scanner', 'Condition Scanner', 'Find the historical months that meet your conditions.', '02'],
  ['drawdowns', 'Drawdown Explorer', 'Measure the depth and duration of market losses.', '03'],
  ['yield-curve', 'Yield Curve Lab', 'Read the shape of policy expectations.', '04'],
  ['regimes', 'Regime Lab', 'Classify growth and inflation through time.', '05'],
  ['macro-relationships', 'Macro Relationships', 'Examine associations, leads and lags.', '06'],
];
