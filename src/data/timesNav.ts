import type { TimesEdition, TimesStory } from './times';

export type TimesNavEntry = {
  id: string;
  title: string;
  short: string;
  deck: string;
  href: string;
  kind: 'front' | 'section' | 'data' | 'archive';
};

export const timesNav: TimesNavEntry[] = [
  {
    id: 'front',
    title: 'Front Page',
    short: 'Front Page',
    deck: 'The edition at a glance.',
    href: '/times',
    kind: 'front',
  },
  {
    id: 'global-brief',
    title: 'Global Brief',
    short: 'Global Brief',
    deck: 'What moved the world this edition.',
    href: '/times/section/global-brief',
    kind: 'section',
  },
  {
    id: 'world-markets',
    title: 'World Markets',
    short: 'World Markets',
    deck: 'Equities, bonds, currencies, commodities and crypto.',
    href: '/times/section/world-markets',
    kind: 'section',
  },
  {
    id: 'central-banks',
    title: 'Central Banks',
    short: 'Central Banks',
    deck: 'Rate decisions, inflation, liquidity and policy.',
    href: '/times/section/central-banks',
    kind: 'section',
  },
  {
    id: 'global-economy',
    title: 'Global Economy',
    short: 'Global Economy',
    deck: 'Growth, employment, trade, debt and recession risk.',
    href: '/times/section/global-economy',
    kind: 'section',
  },
  {
    id: 'banking-finance',
    title: 'Banking & Finance',
    short: 'Banking',
    deck: 'Lenders, credit, regulation and the plumbing of finance.',
    href: '/times/section/banking-finance',
    kind: 'section',
  },
  {
    id: 'corporate-world',
    title: 'Corporate World',
    short: 'Companies',
    deck: 'Earnings, deals, business and the corporate cycle.',
    href: '/times/section/corporate-world',
    kind: 'section',
  },
  {
    id: 'asia-emerging',
    title: 'Asia & Emerging Markets',
    short: 'Asia',
    deck: 'China, India, Japan, Southeast Asia and the emerging world.',
    href: '/times/section/asia-emerging',
    kind: 'section',
  },
  {
    id: 'europe-americas',
    title: 'Europe & the Americas',
    short: 'Europe',
    deck: 'Regional economic and financial coverage.',
    href: '/times/section/europe-americas',
    kind: 'section',
  },
  {
    id: 'middle-east-africa',
    title: 'Middle East & Africa',
    short: 'Middle East',
    deck: 'Energy, capital and economies across the Gulf and Africa.',
    href: '/times/section/middle-east-africa',
    kind: 'section',
  },
  {
    id: 'energy-commodities',
    title: 'Energy & Commodities',
    short: 'Energy',
    deck: 'Oil, gas, metals, gold and food.',
    href: '/times/section/energy-commodities',
    kind: 'section',
  },
  {
    id: 'technology-finance',
    title: 'Technology & Finance',
    short: 'Technology',
    deck: 'Platforms, semiconductors, fintech and digital assets.',
    href: '/times/section/technology-finance',
    kind: 'section',
  },
  {
    id: 'trade-geopolitics',
    title: 'Trade & Geopolitics',
    short: 'Trade',
    deck: 'Tariffs, sanctions and developments with financial consequences.',
    href: '/times/section/trade-geopolitics',
    kind: 'section',
  },
  {
    id: 'data-desk',
    title: 'Data Desk',
    short: 'Data Desk',
    deck: 'Dated observations, charts and the evidence behind the edition.',
    href: '/times/section/data-desk',
    kind: 'data',
  },
  {
    id: 'archive',
    title: 'Historical Archive',
    short: 'Archive',
    deck: 'The long financial record, 1900 to the present.',
    href: '/times/archive',
    kind: 'archive',
  },
];

export const sectionNav = timesNav.filter((entry) => entry.kind === 'section' || entry.kind === 'data');

const TECHNOLOGY_ENTITIES = new Set([
  'nvidia',
  'apple',
  'microsoft',
  'alphabet',
  'amazon',
  'meta',
  'tesla',
  'openai',
]);

function unique(stories: TimesStory[]): TimesStory[] {
  return [...new Map(stories.map((story) => [story.id, story])).values()];
}

/**
 * Resolve a section page against the current edition. The edition's own
 * sections stay authoritative; the additional newspaper desks are filters
 * over the same validated stories, never separately fabricated content.
 */
export function storiesForNav(edition: TimesEdition, id: string): TimesStory[] {
  const all = edition.stories;
  switch (id) {
    case 'banking-finance':
      return all.filter(
        (story) => story.topics.includes('banking') || story.section === 'corporate-world',
      );
    case 'middle-east-africa':
      return all.filter((story) => ['middle-east', 'africa'].includes(story.region));
    case 'asia-emerging':
      return all.filter(
        (story) =>
          ['india', 'china', 'japan', 'southeast-asia'].includes(story.region),
      );
    case 'technology-finance':
      return all.filter(
        (story) =>
          story.topics.includes('crypto') ||
          story.entities.some((entity) => TECHNOLOGY_ENTITIES.has(entity)),
      );
    case 'trade-geopolitics':
      return all.filter(
        (story) =>
          story.section === 'geopolitics-finance' ||
          story.topics.includes('trade') ||
          story.topics.includes('geopolitics'),
      );
    case 'data-desk':
      return [];
    default:
      return all.filter((story) => story.section === id);
  }
}

export function navEntry(id: string): TimesNavEntry | undefined {
  return timesNav.find((entry) => entry.id === id);
}

export function sectionHref(id: string): string {
  const entry = navEntry(id);
  return entry?.href ?? '/times';
}

export function sectionLabel(id: string): string {
  return navEntry(id)?.title ?? id;
}

export function uniqueStories(stories: TimesStory[]): TimesStory[] {
  return unique(stories);
}
