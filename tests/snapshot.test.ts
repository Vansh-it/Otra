/**
 * Snapshot data-contract tests.
 *
 * These run both in a fresh clone (empty placeholder) and after
 * `npm run data:sync` has copied a verified backend snapshot, so they assert
 * invariants that must hold either way rather than a fixed empty state.
 */
import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  cleanText,
  freshness,
  liveSeries,
  liveSignals,
  liveSeriesList,
  pointStatus,
  snapshotMeta,
} from '../src/data/snapshot.ts';

/** The four point states the backend is allowed to publish. */
const POINT_STATES = ['observed', 'revised', 'provisional', 'illustrative'];
/** Native cadences a provider may declare; the month-end grid is not one. */
const CADENCES = ['daily', 'weekly', 'monthly', 'quarterly', 'annual', 'event'];

test('snapshot metadata is internally consistent', () => {
  assert.equal(snapshotMeta.available, liveSeriesList.length > 0);
  assert.equal(snapshotMeta.seriesCount, liveSeriesList.length);
  if (snapshotMeta.available) {
    assert.match(snapshotMeta.asOf ?? '', /^\d{4}-\d{2}-\d{2}$/);
    for (const series of liveSeriesList) {
      assert.ok(series.points.length > 0);
      // The cadence is the provider's own; the month-end grid is declared
      // separately so a shared axis never re-labels an annual series.
      assert.ok(CADENCES.includes(series.frequency), `${series.id}: ${series.frequency}`);
      assert.equal(series.alignment, 'monthly');
      assert.equal(series.status, 'available');
    }
  } else {
    assert.equal(snapshotMeta.asOf, null);
    assert.equal(snapshotMeta.generatedAt, null);
    assert.equal(liveSeries('us.inflation'), null);
    assert.deepEqual(liveSignals, []);
    assert.deepEqual(freshness, []);
  }
});

test('missing series resolve to null rather than a fabricated series', () => {
  assert.equal(liveSeries('does.not.exist'), null);
  assert.equal(liveSeries(''), null);
});

test('published points are finite, dated and gap-free', () => {
  for (const series of liveSeriesList) {
    for (const point of series.points) {
      assert.match(point.date, /^\d{4}-\d{2}-\d{2}$/);
      assert.ok(Number.isFinite(point.value));
      assert.ok(point.availableAt >= point.date);
      assert.ok(point.sourceId.length > 0);
    }
  }
});

test('published signals never claim a value they do not have', () => {
  for (const signal of liveSignals) {
    if (signal.available) assert.ok(signal.value !== null);
    else assert.equal(signal.value, null);
  }
});

test('published points are strictly chronological', () => {
  for (const series of liveSeriesList) {
    const dates = series.points.map((p) => p.date);
    for (let i = 1; i < dates.length; i++) {
      assert.ok(dates[i] > dates[i - 1], `${series.id}: ${dates[i - 1]} -> ${dates[i]}`);
    }
  }
});

test('published points carry an explicit state and a non-negative revision', () => {
  for (const series of liveSeriesList) {
    for (const point of series.points) {
      assert.ok(POINT_STATES.includes(point.status), `${series.id}: ${point.status}`);
      assert.ok((point.revision ?? 0) >= 0, `${series.id}: ${point.revision}`);
      // A point backed by a provider can never be synthetic reference data.
      if (point.sourceId !== 'otra-reference') {
        assert.notEqual(point.status, 'illustrative', `${series.id}: ${point.date}`);
      }
    }
  }
});

test('pointStatus passes every published state through unchanged', () => {
  for (const state of POINT_STATES) assert.equal(pointStatus(state), state);
});

test('pointStatus never invents observed for an unknown state', () => {
  const unknowns: unknown[] = ['final', 'settled', 'PROVISIONAL', '', null, undefined, 42, {}];
  for (const value of unknowns) {
    assert.equal(pointStatus(value), 'provisional', String(value));
  }
});

test('cleanText strips control characters and angle brackets', () => {
  assert.equal(cleanText('  <script>alert(1)</script>  '), 'scriptalert(1)/script');
  assert.equal(cleanText('a\u0000b'), 'a b');
  assert.equal(cleanText(null), '');
  assert.equal(cleanText('x'.repeat(500)).length, 160);
});
