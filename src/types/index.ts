export type Point = {
  date: string;
  value: number;
  availableAt: string;
  sourceId: string;
  unit: string;
  /**
   * Point state, published verbatim by the backend pipeline:
   * - 'observed'   settled provider data that has never been revised;
   * - 'revised'    settled provider data revised at least once;
   * - 'provisional' sourced but not yet settled (provider marks it provisional
   *                 or our validation has not accepted it);
   * - 'illustrative' deterministic reference data, never a measurement.
   */
  status: 'observed' | 'revised' | 'provisional' | 'illustrative';
  /** How many times the provider revised this observation (0 = never). */
  revision?: number;
};
export type Series = {
  id: string;
  label: string;
  unit: string;
  /**
   * The provider's own cadence ('daily' | 'weekly' | 'monthly' | 'quarterly' |
   * 'annual'). For a mixed-cadence series this is the most common native
   * cadence; `nativeFrequency` lists every cadence present. It is **not** the
   * month-end alignment grid - see `alignment`.
   */
  frequency: string;
  points: Point[];
  sourceIds: string[];
  /** Every native cadence present in the series when rows are mixed. */
  nativeFrequency?: string | string[];
  /**
   * The grid point `date`s sit on. OTRA aligns points to calendar month-ends
   * so cross-series comparison has a shared axis; alignment never changes the
   * provider's cadence.
   */
  alignment?: string;
  /** 'unavailable' means no real observation exists yet — never zero-filled. */
  status?: 'available' | 'unavailable';
};
export type Market = {
  id: string;
  name: string;
  ticker: string;
  assetClass: string;
  region: string;
  unit: string;
  color: string;
  series: Series;
  economy: string;
  focus: string;
  note: string;
};
export type Economy = {
  id: string;
  name: string;
  code: string;
  region: string;
  regime: string;
  summary: string;
  indicators: Record<string, Series>;
  markets: string[];
  policy: string;
  vulnerability: string;
};
export type Crisis = {
  id: string;
  title: string;
  start: string;
  end: string;
  region: string;
  type: string;
  severity: string;
  tier: 1 | 2 | 3;
  lat: number;
  lon: number;
  summary: string;
  trigger: string;
  channel: string;
  impact: string;
  policy: string;
  consequence: string;
  vulnerability: string;
  markets: string[];
  economies: string[];
  frames: ReplayFrame[];
  source: string;
};
export type ReplayFrame = {
  date: string;
  headline: string;
  value: number;
  growth: number;
  rate: number;
  policy: string;
  region: string;
};
export type Signal = {
  id: string;
  name: string;
  category: string;
  definition: string;
  indicator: string;
  economy: string;
  market: string;
  threshold: number;
  operator: 'above' | 'below';
  unit: string;
  caveat: string;
};
export type Article = {
  id: string;
  headline: string;
  deck: string;
  type: string;
  edition: string;
  date: string;
  event: string;
  economy: string;
  market: string;
  paragraphs: string[];
};
export type Edition = {
  id: string;
  name: string;
  date: string;
  lead: string;
  subtitle: string;
  event: string;
};
export type Source = {
  id: string;
  name: string;
  publisher: string;
  url: string;
  coverage: string;
  frequency: string;
  units: string;
  revisions: string;
};
export type TimeContext = { date: string; mode: 'then' | 'later'; active: boolean };
export type ChartSeries = {
  name: string;
  data: (number | number[] | { x?: number; y?: number; name?: string; color?: string })[];
  color?: string;
  type?: string;
  dashStyle?: string;
};
