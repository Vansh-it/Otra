/**
 * OTRA Times data layer.
 *
 * `npm run data:sync` verifies and copies the backend's published newspaper
 * into `generated/times/`. This module is a build-time read-only view: it never
 * fetches at runtime and never invents an edition.
 *
 * The legacy authored editions in `editorial.ts` remain available at
 * `/times/<edition-id>`; they are labelled reconstructions and are not mixed
 * into the live edition's provenance.
 */

import archiveJson from './generated/times/archive.json';
import historyJson from './generated/times/history.json';
import latestJson from './generated/times/latest.json';

export type TimesSource = {
  sourceId?: string;
  name: string;
  title: string;
  url: string;
  publishedAt: string;
  retrievedAt?: string;
  tier?: number;
  official?: boolean;
};

export type TimesChart = {
  title: string;
  subtitle?: string;
  unit: string;
  seriesId: string;
  source: string;
  latestDate: string | null;
  points: { date: string; value: number }[];
  note?: string;
};

export type TimesImage = {
  provider: 'Wikimedia Commons' | string;
  imageKey?: string;
  title: string;
  description?: string;
  url: string;
  thumbUrl: string;
  variants?: Record<string, string>;
  width: number;
  height: number;
  mime: string;
  alt: string;
  caption: string;
  credit: string;
  license: string;
  licenseUrl?: string;
  sourceUrl: string;
  illustrative: boolean;
  confidence?: number;
  reasons?: string[];
  widthRequested?: number;
};

export type TimesDataPoint = {
  label: string;
  value: number | null;
  unit: string;
  date: string | null;
  source: string;
};

export type TimesStory = {
  id: string;
  slug: string;
  headline: string;
  deck: string;
  section: string;
  sectionTitle: string;
  kind: 'feature' | 'brief';
  type: string;
  region: string;
  topics: string[];
  entities: string[];
  publishedAt: string;
  updatedAt: string;
  retrievedAt: string;
  firstSeenAt: string;
  wordCount: number;
  summary: string;
  paragraphs: string[];
  whatHappened: string;
  whyItMatters: string;
  context: string;
  confidence: 'official' | 'corroborated' | 'reported';
  sources: TimesSource[];
  related: {
    series: string[];
    events: string[];
    economy: string;
    market: string;
    region: string;
  };
  chart: TimesChart | null;
  dataPoints: TimesDataPoint[];
  image?: TimesImage | null;
  imageKey?: string;
  score: number;
  ranking: Record<string, number | boolean>;
  publishedInEdition: string;
};

export type TimesSection = {
  id: string;
  title: string;
  deck: string;
  stories: string[];
};

export type TimesIndicator = {
  seriesId: string;
  label: string;
  value: number | null;
  formatted: string;
  unit: string;
  date: string | null;
  sources: string[];
  frequency?: string;
  freshness?: {
    status?: string;
    latest_date?: string | null;
    lag_days?: number | null;
    tolerance_days?: number;
  };
};

export type TimesEdition = {
  schemaVersion: number;
  kind: string;
  id: string;
  coverageDate: string;
  publishedAt: string;
  updatedAt: string;
  version: number;
  status: string;
  masthead: string;
  editorBriefing: string;
  closingView: { title: string; body: string }[];
  sections: TimesSection[];
  stories: TimesStory[];
  dataDesk: TimesIndicator[];
  provenance: {
    generatedBy: string;
    generatedAt: string;
    feeds: {
      id: string;
      name: string;
      url: string;
      ok: boolean;
      items: number;
      error: string | null;
      fetchedAt: string;
    }[];
    snapshotGeneratedAt: string;
    snapshotDigest: string;
    images?: {
      provider: string;
      selected: number;
      withoutImage: number;
      errors: number;
      generatedAt: string;
      note: string;
    };
  };
  stats: {
    stories: number;
    features: number;
    briefs: number;
    sections: number;
    sources: number;
    words: number;
  };
};

export type HistoryEvent = {
  id: string;
  title: string;
  start: string;
  end: string;
  region: string;
  type: string;
  severity: string;
  healthCrisis: boolean;
  summary: string;
  background: string;
  timeline: { date: string; event: string }[];
  marketReaction: string;
  economicImpact: string;
  policyResponse: string;
  aftermath: string;
  sources: { name: string; url: string }[];
  relatedSeries: string[];
  relatedEvents: string[];
  image?: TimesImage | null;
};

export type HistoryYear = {
  year: number;
  coverage: 'data-and-events' | 'data-only' | 'events-only' | 'chronology-only';
  headline: string;
  overview: string;
  sections: { title: string; paragraphs: string[] }[];
  indicators: TimesIndicator[];
  events: string[];
  regionalGrowth: { economy: string; label: string; value: number }[];
  isRetrospective: true;
  originalEdition: false;
};

export type HistoryArchive = {
  schemaVersion: number;
  generatedAt: string;
  snapshotGeneratedAt: string;
  snapshotDigest: string;
  coverage: {
    firstYear: number;
    lastYear: number;
    earliestAnnualData: number | null;
    earliestCuratedEvent: number | null;
    note: string;
    images?: {
      provider: string;
      selected: number;
      events: number;
      note: string;
    };
  };
  series: Record<
    string,
    { label: string; unit: string; sources: string[]; points: [number, number][] }
  >;
  events: HistoryEvent[];
  years: HistoryYear[];
};

const editionModules = import.meta.glob<{ default: TimesEdition }>(
  './generated/times/editions/*.json',
  { eager: true },
);

export const liveEdition = latestJson as unknown as TimesEdition;

export const editions: TimesEdition[] = Object.values(editionModules)
  .map((module) => module.default)
  .sort((a, b) => b.publishedAt.localeCompare(a.publishedAt));

export const liveArchive = archiveJson as unknown as {
  schemaVersion: number;
  generatedAt: string;
  editions: number;
  years: { year: number; editions: { id: string; coverageDate: string; publishedAt: string; status: string; stories: number; words: number; editorBriefing: string }[] }[];
};

export const history = historyJson as unknown as HistoryArchive;

export const storyBySlug = (slug: string): { story: TimesStory; edition: TimesEdition } | null => {
  for (const edition of editions) {
    const story = edition.stories.find((item) => item.slug === slug);
    if (story) return { story, edition };
  }
  return null;
};

export const editionById = (id: string): TimesEdition | null =>
  editions.find((edition) => edition.id === id) ?? null;

export const eventsById = new Map(history.events.map((event) => [event.id, event]));

export const historyYear = (year: number): HistoryYear | null =>
  history.years.find((item) => item.year === year) ?? null;

export const editionsForYear = (year: number): TimesEdition[] =>
  editions.filter((edition) => edition.coverageDate.startsWith(String(year)));

export const liveYears = new Set(liveArchive.years.map((item) => item.year));

export const coverageSummary = {
  firstYear: history.coverage.firstYear,
  lastYear: history.coverage.lastYear,
  earliestAnnualData: history.coverage.earliestAnnualData,
  earliestCuratedEvent: history.coverage.earliestCuratedEvent,
  years: history.years.length,
  events: history.events.length,
  liveEditions: editions.length,
};

export const sectionById = (edition: TimesEdition, id: string): TimesSection | undefined =>
  edition.sections.find((section) => section.id === id);

export const storiesForSection = (edition: TimesEdition, section: TimesSection): TimesStory[] =>
  section.stories
    .map((id) => edition.stories.find((story) => story.id === id))
    .filter((story): story is TimesStory => Boolean(story));

export function formatDate(value: string | null | undefined): string {
  if (!value) return 'Unavailable';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value.slice(0, 10);
  return date.toLocaleDateString('en-GB', {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    timeZone: 'UTC',
  });
}

export function formatDateTime(value: string | null | undefined): string {
  if (!value) return 'Unavailable';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return `${date.toLocaleDateString('en-GB', {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    timeZone: 'UTC',
  })}, ${date.toLocaleTimeString('en-GB', {
    hour: '2-digit',
    minute: '2-digit',
    timeZone: 'UTC',
  })} UTC`;
}

export type TimesSearchHit =
  | { kind: 'story'; title: string; deck: string; href: string; date: string; section: string }
  | { kind: 'year'; title: string; deck: string; href: string; date: string; section: string };

export function searchTimes(query: string, limit = 24): TimesSearchHit[] {
  const terms = query
    .toLowerCase()
    .split(/[^a-z0-9]+/)
    .filter((term) => term.length >= 3);
  if (!terms.length) return [];
  const hits: TimesSearchHit[] = [];
  for (const edition of editions) {
    for (const story of edition.stories) {
      const text = `${story.headline} ${story.deck} ${story.topics.join(' ')} ${story.region}`.toLowerCase();
      if (terms.every((term) => text.includes(term))) {
        hits.push({
          kind: 'story',
          title: story.headline,
          deck: story.deck,
          href: `/times/story/${story.slug}`,
          date: story.publishedAt,
          section: story.sectionTitle,
        });
      }
    }
  }
  for (const year of history.years) {
    const text = `${year.year} ${year.headline} ${year.overview}`.toLowerCase();
    if (terms.every((term) => text.includes(term))) {
      hits.push({
        kind: 'year',
        title: String(year.year),
        deck: year.headline,
        href: `/times/archive/${year.year}`,
        date: `${year.year}-12-31`,
        section: 'Historical archive',
      });
    }
  }
  return hits
    .sort((a, b) => b.date.localeCompare(a.date))
    .slice(0, limit);
}
