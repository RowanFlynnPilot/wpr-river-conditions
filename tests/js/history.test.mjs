// Run with `npm test`.
import test from 'node:test';
import assert from 'node:assert/strict';

import {
  addDays, buildSeries, formatValue, loadDaily, monthTicks, niceScale, parseDailyCsv,
} from '../../src/utils/history.js';

const CSV = `date,flow_cfs,flow_max_cfs,stage_ft,stage_max_ft,n,flow_source
2026-11-29,1800,,,,0,usgs
2026-11-30,1900,2000,13.2,13.3,12,usgs
2026-12-01,2220,2350,13.51,13.6,12,usgs
2026-12-03,2010,2160,13.35,13.46,12,usgs
2026-12-04,2742.5,2870,13.81,13.87,5,archive
`;

test('daily CSV parses to typed rows, oldest first', () => {
  const rows = parseDailyCsv(CSV);
  assert.equal(rows.length, 5);
  assert.deepEqual(rows[0], { date: '2026-11-29', flow: 1800, flowMax: null, stage: null, stageMax: null });
  assert.equal(rows[4].flow, 2742.5);
  assert.deepEqual(parseDailyCsv(''), []);
  assert.deepEqual(parseDailyCsv('<html>Not Found</html>'), []);
});

test('series keeps missing days as gaps and finds the high and low', () => {
  const s = buildSeries(parseDailyCsv(CSV), 90);
  assert.equal(s.key, 'flow');
  assert.equal(s.unit, 'cfs');
  assert.equal(s.points.length, 6);           // Nov 29 to Dec 4, with Dec 2 as a gap
  assert.equal(s.points[3].date, '2026-12-02');
  assert.equal(s.points[3].value, null);
  assert.equal(s.count, 5);
  assert.equal(s.high.date, '2026-12-04');
  assert.equal(s.low.date, '2026-11-29');
});

test('series is cut to the range asked for', () => {
  const s = buildSeries(parseDailyCsv(CSV), 3);
  assert.equal(s.start, '2026-12-03');         // Dec 2 is in range but has no value
  assert.equal(s.points.length, 2);
});

test('stage-only gauges chart gage height', () => {
  const rows = parseDailyCsv(`date,flow_cfs,flow_max_cfs,stage_ft,stage_max_ft,n,flow_source
2026-12-01,,,11.8,11.9,12,
2026-12-02,,,11.9,12.0,12,
`);
  const s = buildSeries(rows, 90);
  assert.equal((s.key, s.unit), 'ft');
  assert.equal(buildSeries(rows.slice(0, 1), 90), null);
  assert.equal(buildSeries([], 90), null);
});

test('axis bounds round outward to plain numbers', () => {
  assert.deepEqual(niceScale(1020, 9870).values, [0, 5000, 10000]);
  assert.deepEqual(niceScale(13.2, 13.9).values, [13, 13.5, 14]);
  const flat = niceScale(50, 50);
  assert.ok(flat.lo < 50 && flat.hi > 50);
});

test('month ticks, date arithmetic and number formatting', () => {
  const s = buildSeries(parseDailyCsv(CSV), 90);
  assert.deepEqual(monthTicks(s.points), [{ index: 2, date: '2026-12-01' }]);
  assert.equal(addDays('2026-02-28', 1), '2026-03-01');
  assert.equal(addDays('2026-01-01', -1), '2025-12-31');
  assert.equal(formatValue(2742.5, 'cfs'), '2,743 cfs');
  assert.equal(formatValue(6.04, 'cfs'), '6.0 cfs');
  assert.equal(formatValue(13.5, 'ft'), '13.50 ft');
});

test('history is fetched once per gauge and a failure is retried', async () => {
  let calls = 0;
  const ok = async () => { calls += 1; return { ok: true, text: async () => CSV }; };
  const a = await loadDaily('t-1', ok);
  const b = await loadDaily('t-1', ok);
  assert.equal(calls, 1);
  assert.equal(a, b);

  let attempts = 0;
  const flaky = async () => {
    attempts += 1;
    return attempts === 1 ? { ok: false, status: 404 } : { ok: true, text: async () => CSV };
  };
  await assert.rejects(loadDaily('t-2', flaky));
  assert.equal((await loadDaily('t-2', flaky)).length, 5);
});
