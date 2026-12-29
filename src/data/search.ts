import { markets } from './markets';
import { economies } from './economies';
import { events } from './history';
import { articles, signals, labs, sources, editions } from './editorial';
import { history, liveEdition } from './times';

export type SearchEntry = {
  name: string;
  group: string;
  href: string;
  meta: string;
  knownAt?: string;
};

/** Build-time index served as /search-index.json and fetched when search opens. */
const coreEventIds = new Set(events.map((event) => event.id));

export const searchIndex: SearchEntry[] = [
  ...markets.map((m) => ({
    name: m.name,
    group: 'Markets',
    href: '/markets/' + m.id,
    meta: m.ticker,
  })),
  ...economies.map((e) => ({
    name: e.name,
    group: 'Economies',
    href: '/economies/' + e.id,
    meta: e.region,
  })),
  ...events.map((e) => ({
    name: e.title,
    group: 'History',
    href: '/history/' + e.id,
    meta: e.start.slice(0, 4),
    knownAt: e.start,
  })),
  ...history.events
    .filter((event) => !coreEventIds.has(event.id))
    .map((event) => ({
      name: event.title,
      group: 'History · archive',
      href: '/times/archive/event/' + event.id,
      meta: 'Archive · ' + event.start.slice(0, 4),
      knownAt: event.start,
    })),
  ...articles.map((a) => ({
    name: a.headline,
    group: 'Times',
    href: '/times/article/' + a.id,
    meta: a.date,
    knownAt: a.date,
  })),
  ...liveEdition.stories.slice(0, 40).map((story) => ({
    name: story.headline,
    group: 'Times · live',
    href: '/times/story/' + story.slug,
    meta: story.sectionTitle,
    knownAt: story.publishedAt,
  })),
  ...signals.map((s) => ({
    name: s.name,
    group: 'Signals',
    href: '/signals/' + s.id,
    meta: s.category,
  })),
  ...labs.map((l) => ({
    name: l[1],
    group: 'Labs',
    href: '/labs/' + l[0],
    meta: 'Quantitative tool',
  })),
  ...editions.map((e) => ({
    name: e.name,
    group: 'Editions',
    href: '/times/' + e.id,
    meta: e.date,
    knownAt: e.date,
  })),
  ...sources.map((s) => ({
    name: s.name,
    group: 'Sources',
    href: '/sources#' + s.id,
    meta: s.publisher,
  })),
  { name: 'The Observatory', group: 'Observatory', href: '/observatory', meta: 'Global intelligence overview' },
  { name: 'The OTRA Times archive', group: 'Times', href: '/times/archive', meta: '1900–2026 year archive' },
  { name: 'Research workbench', group: 'Research', href: '/research', meta: 'Structured reports' },
];
