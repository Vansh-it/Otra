import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, resolve } from 'node:path';

import { markets } from '../src/data/markets.ts';
import { economies, dimensions } from '../src/data/economies.ts';
import { events } from '../src/data/history.ts';
import { signals, labs } from '../src/data/editorial.ts';
import { explanationIds } from '../src/data/explanations.ts';
import { glossary } from '../src/data/glossary.ts';

/**
 * BACKEND-01 completion test.
 *
 * The Python registry (backend/config/metrics.json) claims to map *every*
 * frontend data dependency. This test reads the real frontend datasets and
 * asserts the registry actually covers them, so the mapping cannot silently
 * drift out of sync with the code it claims to describe.
 */

const here = dirname(fileURLToPath(import.meta.url));
const metricsPath = resolve(here, '..', 'backend', 'config', 'metrics.json');
const sourcesPath = resolve(here, '..', 'backend', 'config', 'data_sources.json');

type Market = { id: string };
type Economy = { id: string };
type Event = { id: string };
type Signal = { id: string };

const registry = JSON.parse(readFileSync(metricsPath, 'utf8')) as {
  markets: Market[];
  economy_dimensions: { id: string }[];
  economies: Economy[];
  signals: Signal[];
  labs: { id: string }[];
  historical_events: Event[];
  derived_metrics: unknown[];
  curated_content: unknown[];
  gaps: { id: string; affects: string[] }[];
};
const sources = JSON.parse(readFileSync(sourcesPath, 'utf8')) as {
  sources: { id: string; tier: string; transport: { scheme: string; verify_tls: boolean } }[];
};

const marketIds = new Set(registry.markets.map((m) => m.id));
const dimensionIds = new Set(registry.economy_dimensions.map((d) => d.id));
const economyIds = new Set(registry.economies.map((e) => e.id));
const signalIds = new Set(registry.signals.map((s) => s.id));
const labIds = new Set(registry.labs.map((l) => l.id));
const eventIds = new Set(registry.historical_events.map((e) => e.id));
const sourceIds = new Set(sources.sources.map((s) => s.id));

test('registry covers every frontend market', () => {
  const missing = markets.map((m: Market) => m.id).filter((id: string) => !marketIds.has(id));
  assert.deepEqual(missing, [], `unmapped markets: ${missing.join(', ')}`);
  assert.equal(markets.length, 10);
  assert.equal(registry.markets.length, 10);
});

test('registry covers every economy and dimension', () => {
  const missingEconomies = economies
    .map((e: Economy) => e.id)
    .filter((id: string) => !economyIds.has(id));
  // `dimensions` is a tuple array: [id, label, unit].
  const missingDimensions = dimensions
    .map((d) => d[0])
    .filter((id: string) => !dimensionIds.has(id));
  assert.deepEqual(missingEconomies, []);
  assert.deepEqual(missingDimensions, []);
  assert.equal(registry.economies.length, 6);
  assert.equal(registry.economy_dimensions.length, 10);
});

test('registry covers every historical event', () => {
  const missing = events.map((e: Event) => e.id).filter((id: string) => !eventIds.has(id));
  assert.deepEqual(missing, [], `unmapped events: ${missing.join(', ')}`);
  assert.equal(registry.historical_events.length, events.length);
});

test('registry covers every signal', () => {
  const missing = signals.map((s: Signal) => s.id).filter((id: string) => !signalIds.has(id));
  assert.deepEqual(missing, [], `unmapped signals: ${missing.join(', ')}`);
  assert.equal(registry.signals.length, signals.length);
});

test('registry covers every lab', () => {
  const missing = labs.map((lab) => lab[0]).filter((id) => !labIds.has(id));
  assert.deepEqual(missing, [], `unmapped labs: ${missing.join(', ')}`);
  assert.equal(registry.labs.length, labs.length);
});

test('every frontend source reference resolves to a real source', () => {
  for (const market of registry.markets) {
    const typed = market as unknown as { source: string | null; fallback_source: string | null };
    if (typed.source) assert.ok(sourceIds.has(typed.source), typed.source);
    if (typed.fallback_source) assert.ok(sourceIds.has(typed.fallback_source), typed.fallback_source);
  }
});

test('no registry source permits plaintext or disabled TLS', () => {
  for (const source of sources.sources) {
    assert.equal(source.transport.scheme, 'https', source.id);
    assert.equal(source.transport.verify_tls, true, source.id);
  }
});

test('explanations and glossary remain authored content, not sourced metrics', () => {
  // These are editorial (class E). The registry must NOT claim a data source for
  // them; it records them once, under curated_content, as a single block.
  assert.ok(explanationIds.length > 0);
  assert.ok(Object.keys(glossary).length > 0);
  assert.equal(registry.curated_content.length, 7);
  const hasExplanations = registry.curated_content.some((c) =>
    JSON.stringify(c).includes('explanations'),
  );
  const hasGlossary = registry.curated_content.some((c) => JSON.stringify(c).includes('glossary'));
  assert.ok(hasExplanations, 'explanations must be recorded as curated content');
  assert.ok(hasGlossary, 'glossary must be recorded as curated content');
});

test('unsupported markets are explicitly documented as gaps, not silently dropped', () => {
  const q1 = registry.gaps.find((g) => g.id === 'Q1');
  assert.ok(q1, 'the equity-index gap must be documented');
  const unsupported = registry.markets
    .filter((m) => (m as unknown as { status: string }).status === 'unsupported')
    .map((m) => m.id);
  assert.deepEqual(unsupported.sort(), ['nasdaq-100', 'nifty-50', 'nikkei-225', 'sp-500', 'stoxx-600']);
  for (const id of unsupported) assert.ok(q1.affects.includes(id), `${id} not listed in Q1`);
});
