import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  normalize,
  drawdowns,
  correlation,
  percentile,
  available,
  readContext,
  periodReturn,
  returns,
  stdev,
  episodeList,
  classify,
  nextFrame,
  similarity,
  dateLabel,
  fmt,
} from '../src/calculations/index.ts';
import { markets } from '../src/data/markets.ts';
import { economies, dimensions } from '../src/data/economies.ts';
import { events } from '../src/data/history.ts';
import { signals, articles, editions } from '../src/data/editorial.ts';
import { signalReading } from '../src/services/signals.ts';
test('normalization rebases correctly', () =>
  assert.deepEqual(normalize([20, 22, 18]), [100, 110.00000000000001, 90]));
test('zero baseline is unavailable, not infinite', () => assert.deepEqual(normalize([0, 1]), []));
test('empty normalization', () => assert.deepEqual(normalize([]), []));
test('drawdown uses running peak', () =>
  assert.deepEqual(drawdowns([100, 80, 120, 90]), [0, -19.999999999999996, 0, -25]));
test('drawdown never positive', () => assert.ok(drawdowns([100, 120, 110, 130]).every((v) => v <= 0)));
test('positive correlation', () => assert.equal(correlation([1, 2, 3], [2, 4, 6]), 1));
test('negative correlation', () => assert.equal(correlation([1, 2, 3], [6, 4, 2]), -1));
test('constant data has no defined correlation', () => assert.equal(correlation([1, 1, 1], [2, 3, 4]), null));
test('small samples have no correlation', () => assert.equal(correlation([1, 2], [3, 4]), null));
test('percentiles use inclusive count', () => assert.equal(percentile([1, 2, 3, 4], 2), 50));
test('empty percentile', () => assert.equal(percentile([], 3), 0));
test('sample standard deviation', () => assert.equal(stdev([1, 2, 3]), 1));
test('returns have one fewer observation', () =>
  assert.deepEqual(returns([100, 110, 110]), [10.000000000000009, 0]));
test('period return', () => assert.equal(periodReturn([100, 110, 120], 2), 19.999999999999996));
test('Time Machine defaults to frozen reference date', () =>
  assert.equal(readContext('').date, '2025-06-30'));
test('Time Machine retains mode', () =>
  assert.deepEqual(readContext('?t=2020-03-31&mode=then'), {
    date: '2020-03-31',
    mode: 'then',
    active: true,
  }));
test('future dates rejected', () => assert.equal(readContext('?t=2030-01-01').active, false));
test('malformed dates rejected', () => assert.equal(readContext('?t=potato').active, false));
test('availableAt respects Visible Then', () => {
  const points = [
    {
      date: '2020-01-31',
      availableAt: '2020-03-01',
      value: 1,
      sourceId: 'x',
      unit: '%',
      status: 'illustrative' as const,
    },
  ];
  assert.equal(available(points, readContext('?t=2020-02-29&mode=then')).length, 0);
  assert.equal(available(points, readContext('?t=2020-02-29&mode=later')).length, 1);
});
test('Known Later does not change observation cutoff', () =>
  assert.equal(
    available(markets[0].series.points, readContext('?t=2020-03-31&mode=later')).at(-1)?.date,
    '2020-03-31',
  ));
test('signal boundary state', () => {
  assert.equal(classify(4, 3, 'above'), 'Active');
  assert.equal(classify(2, 3, 'above'), 'Inactive');
  assert.equal(classify(3, 3, 'above'), 'Watch');
});
test('replay clamps both ends', () => {
  assert.equal(nextFrame(0, 7, -1), 0);
  assert.equal(nextFrame(6, 7), 6);
  assert.equal(nextFrame(2, 7), 3);
});
test('identical path has perfect descriptive similarity', () =>
  assert.equal(similarity([1, 2, 3], [2, 4, 6]), 100));
test('drawdown episode recovers', () => {
  const e = episodeList([100, 80, 85, 101], ['a', 'b', 'c', 'd'], -10);
  assert.equal(e.length, 1);
  assert.equal(e[0].recovered, true);
  assert.equal(e[0].months, 2);
});
test('unrecovered episode remains marked open', () =>
  assert.equal(episodeList([100, 80, 70], ['a', 'b', 'c'], -10)[0].recovered, false));
test('formatting is explicit', () => {
  assert.equal(fmt(1234.5), '1,234.50');
  assert.equal(fmt(undefined), 'Not available');
  assert.equal(dateLabel('2020-03-31'), '31 Mar 2020');
});
test('ten canonical markets with decade histories', () => {
  assert.equal(markets.length, 10);
  for (const m of markets) {
    const sourced = !m.series.sourceIds.includes('otra-reference');
    if (sourced) {
      // A published series: real points only, ordered, finite, correctly dated.
      assert.ok(m.series.points.length > 1, m.id);
      assert.ok(m.series.points.every((p) => Number.isFinite(p.value)), m.id);
      assert.ok(m.series.points.every((p) => /^\d{4}-\d{2}-\d{2}$/.test(p.date)), m.id);
      assert.ok(m.series.points.every((p) => p.status !== 'illustrative'), m.id);
      const dates = m.series.points.map((p) => p.date);
      assert.deepEqual(dates, [...dates].sort(), m.id);
    } else {
      assert.equal(m.series.points.length, 126, m.id);
      assert.equal(m.series.points.at(-1)!.date, '2025-06-30', m.id);
      assert.ok(m.series.points.every((p) => Number.isFinite(p.value)), m.id);
      assert.ok(m.series.points.every((p) => p.status === 'illustrative'), m.id);
    }
  }
});
test('six economies have every required macro dimension', () => {
  assert.equal(economies.length, 6);
  for (const e of economies)
    for (const [d] of dimensions) {
      const series = e.indicators[d];
      assert.ok(series, `${e.id}.${d} is missing`);
      assert.ok(series.points.length > 0, `${e.id}.${d} has no observations`);
      assert.ok(series.points.every((p) => Number.isFinite(p.value)), `${e.id}.${d}`);
      assert.ok(series.unit.length > 0, `${e.id}.${d} must declare a unit`);
    }
});
test('historical entities have meaningful causal fields', () => {
  assert.equal(events.length, 13);
  for (const e of events) {
    assert.ok(e.trigger && e.channel && e.policy && e.consequence);
    assert.equal(e.frames.length, 7);
    assert.equal(e.frames[0].date, e.start);
    assert.equal(e.frames.at(-1)!.date, e.end);
  }
});
test('editorial references resolve', () => {
  for (const a of articles) {
    assert.ok(events.some((e) => e.id === a.event));
    assert.ok(editions.some((e) => e.id === a.edition));
  }
  for (const e of editions) assert.ok(articles.some((a) => a.id === e.lead));
});
test('signal values derive from canonical data', () => {
  let computable = 0;
  for (const s of signals) {
    const r = signalReading(s, readContext(''));
    // An input with no observation in range yields 'Unavailable' — never a
    // fabricated number. A computable reading must be finite and bounded.
    if (r.value !== undefined) {
      computable++;
      assert.ok(Number.isFinite(r.value), s.id);
      assert.equal(r.status === 'Unavailable', false, s.id);
    } else {
      assert.equal(r.status, 'Unavailable', s.id);
    }
    assert.ok(r.strength >= 0 && r.strength <= 100, s.id);
    assert.ok(r.duration >= 0, s.id);
  }
  assert.ok(computable > 0, 'at least one signal must be computable from reference data');
});
test('earlier than 2015 has no fabricated signals', () => {
  // Illustrative reference series begin in 2015, so a signal must either be
  // Unavailable then, or be computed entirely from published provider
  // observations (the FRED policy/CPI history reaches back to 1954). What must
  // never happen is an illustrative series being extrapolated backwards.
  const ctx = readContext('?t=2008-09-30&mode=then');
  for (const s of signals) {
    const r = signalReading(s, ctx);
    if (r.value === undefined) {
      assert.equal(r.status, 'Unavailable', s.id);
      continue;
    }
    assert.ok(r.points.length > 0, s.id);
    assert.ok(
      r.points.every((p) => p.status !== 'illustrative'),
      `${s.id} must not be computed from illustrative data before 2015`,
    );
  }
});
