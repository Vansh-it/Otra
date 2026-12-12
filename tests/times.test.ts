import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { storiesForNav, timesNav } from '../src/data/timesNav.ts';
import type { TimesEdition } from '../src/data/times.ts';

const read = (name: string) =>
  JSON.parse(readFileSync(new URL(`../src/data/generated/times/${name}`, import.meta.url), 'utf8'));

const latest = read('latest.json') as TimesEdition;
const history = read('history.json') as {
  coverage: { images?: { provider: string } };
  events: { image?: { provider: string; thumbUrl: string; sourceUrl: string; credit: string } | null }[];
};

test('every newspaper desk resolves against the live edition', () => {
  assert.ok(timesNav.length >= 12);
  assert.equal(new Set(timesNav.map((entry) => entry.href)).size, timesNav.length);
  for (const entry of timesNav) {
    assert.match(entry.href, /^\/times/);
    if (entry.kind === 'section') {
      assert.ok(storiesForNav(latest, entry.id).length > 0, `${entry.id} has no live stories`);
    }
  }
});

test('live edition images are attributed Wikimedia Commons photographs', () => {
  const images = latest.stories.flatMap((story) => (story.image ? [story.image] : []));
  assert.ok(images.length > 0);
  for (const image of images) {
    assert.equal(image.provider, 'Wikimedia Commons');
    assert.match(image.thumbUrl, /^https:\/\/(?:upload|thumb)\.wikimedia\.org\//);
    assert.match(image.sourceUrl, /^https:\/\/commons\.wikimedia\.org\/wiki\/File:/);
    for (const field of ['alt', 'caption', 'credit', 'license'] as const) {
      assert.ok(image[field].trim().length > 0, `${image.title}: missing ${field}`);
    }
    assert.equal(image.illustrative, false);
  }
});

test('historical images use the same licence and attribution contract', () => {
  const images = history.events.flatMap((event) => (event.image ? [event.image] : []));
  assert.equal(history.coverage.images?.provider, 'Wikimedia Commons');
  for (const image of images) {
    assert.equal(image.provider, 'Wikimedia Commons');
    assert.match(image.thumbUrl, /^https:\/\/(?:upload|thumb)\.wikimedia\.org\//);
    assert.match(image.sourceUrl, /^https:\/\/commons\.wikimedia\.org\/wiki\/File:/);
    assert.ok(image.credit.trim().length > 0);
  }
});

test('the live edition and the retrospective archive remain separate', () => {
  assert.equal(latest.kind, 'live');
  assert.ok(history.events.length > 0);
  assert.ok(latest.stories.every((story) => story.publishedInEdition.length > 0));
  assert.ok(latest.stories.every((story) => story.kind === 'feature' || story.kind === 'brief'));
});
