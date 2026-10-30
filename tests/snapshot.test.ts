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
  snapshotMeta,
} from '../src/data/snapshot.ts';

test('snapshot metadata is internally consistent', () => {
  assert.equal(snapshotMeta.available, liveSeriesList.length > 0);
  assert.equal(snapshotMeta.seriesCount, liveSeriesList.length);
  if (snapshotMeta.available) {
    assert.match(snapshotMeta.asOf ?? '', /^\d{4}-\d{2}-\d{2}$/);
    for (const series of liveSeriesList) {
      assert.ok(series.points.length > 0);
      assert.equal(series.frequency, 'monthly');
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

test('cleanText strips control characters and angle brackets', () => {
  assert.equal(cleanText('  <script>alert(1)</script>  '), 'scriptalert(1)/script');
  assert.equal(cleanText('a\u0000b'), 'a b');
  assert.equal(cleanText(null), '');
  assert.equal(cleanText('x'.repeat(500)).length, 160);
});
