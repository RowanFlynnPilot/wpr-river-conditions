// Daily history for the 90-day and 1-year charts. The files live on the
// repo's `data` branch (written by scripts/archive_history.py) and are read
// straight from GitHub, which serves them with open CORS.

export const ARCHIVE_BASE =
  'https://raw.githubusercontent.com/RowanFlynnPilot/wpr-river-conditions/data';

export const RANGES = [
  { key: '7d', label: '7 days', days: 7 },
  { key: '90d', label: '90 days', days: 90 },
  { key: '1y', label: '1 year', days: 365 },
];

const num = (text) => {
  if (text == null || text === '') return null;
  const n = Number(text);
  return Number.isFinite(n) ? n : null;
};

// daily/<gauge>.csv -> [{date, flow, flowMax, stage, stageMax}] oldest first.
export function parseDailyCsv(text) {
  const lines = (text || '').trim().split(/\r?\n/);
  if (lines.length < 2) return [];
  const cols = lines[0].split(',');
  const at = (name) => cols.indexOf(name);
  const [d, f, fm, s, sm] = ['date', 'flow_cfs', 'flow_max_cfs', 'stage_ft', 'stage_max_ft'].map(at);
  if (d < 0) return [];
  return lines
    .slice(1)
    .map((line) => {
      const c = line.split(',');
      return { date: c[d], flow: num(c[f]), flowMax: num(c[fm]), stage: num(c[s]), stageMax: num(c[sm]) };
    })
    .filter((r) => /^\d{4}-\d{2}-\d{2}$/.test(r.date))
    .sort((a, b) => (a.date < b.date ? -1 : 1));
}

const cache = new Map();

// One request per gauge per page view; a failure is not cached.
export function loadDaily(gaugeId, fetcher = fetch) {
  if (!cache.has(gaugeId)) {
    const request = fetcher(`${ARCHIVE_BASE}/daily/${gaugeId}.csv`)
      .then((res) => {
        if (!res.ok) throw new Error(`history ${res.status}`);
        return res.text();
      })
      .then(parseDailyCsv)
      .catch((err) => {
        cache.delete(gaugeId);
        throw err;
      });
    cache.set(gaugeId, request);
  }
  return cache.get(gaugeId);
}

const DAY_MS = 86400000;
const toUtc = (date) => Date.parse(`${date}T00:00:00Z`);
export const addDays = (date, n) => new Date(toUtc(date) + n * DAY_MS).toISOString().slice(0, 10);

/**
 * The series a chart draws: the last `days` days ending at the newest row,
 * on flow where the gauge has it and stage otherwise. Days with no value
 * stay in as nulls so the line breaks instead of bridging a gap.
 */
export function buildSeries(rows, days) {
  if (!rows?.length) return null;
  const key = rows.some((r) => r.flow != null) ? 'flow' : 'stage';
  const valued = rows.filter((r) => r[key] != null);
  if (valued.length < 2) return null;

  const end = valued[valued.length - 1].date;
  const start = addDays(end, -(days - 1));
  const byDate = new Map(rows.map((r) => [r.date, r]));
  const first = valued.find((r) => r.date >= start)?.date;
  if (!first) return null;

  const points = [];
  for (let date = first; date <= end; date = addDays(date, 1)) {
    const row = byDate.get(date);
    points.push({ date, value: row?.[key] ?? null, stage: row?.stage ?? null, flow: row?.flow ?? null });
  }
  const real = points.filter((p) => p.value != null);
  if (real.length < 2) return null;
  const high = real.reduce((a, b) => (b.value > a.value ? b : a));
  const low = real.reduce((a, b) => (b.value < a.value ? b : a));
  return { key, unit: key === 'flow' ? 'cfs' : 'ft', points, high, low, start: first, end, count: real.length };
}

// Round axis bounds outward to a 1/2/5 step so gridlines land on plain numbers.
export function niceScale(min, max, ticks = 3) {
  if (min === max) {
    const pad = Math.abs(min) * 0.1 || 1;
    return niceScale(min - pad, max + pad, ticks);
  }
  const raw = (max - min) / ticks;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 5, 10].map((m) => m * mag).find((s) => s >= raw);
  const lo = Math.floor(min / step) * step;
  const hi = Math.ceil(max / step) * step;
  const values = [];
  for (let v = lo; v <= hi + step / 2; v += step) values.push(Number(v.toFixed(6)));
  return { lo, hi, step, values };
}

// First-of-month positions inside the series, for the x axis.
export function monthTicks(points) {
  const out = [];
  points.forEach((p, i) => {
    if (p.date.endsWith('-01')) out.push({ index: i, date: p.date });
  });
  return out;
}

export function formatValue(value, unit) {
  if (value == null) return '—';
  if (unit === 'ft') return `${value.toFixed(2)} ft`;
  const shown = value < 10 ? value.toFixed(1) : Math.round(value).toLocaleString('en-US');
  return `${shown} cfs`;
}

export function formatDay(date, withYear = false) {
  return new Date(`${date}T12:00:00Z`).toLocaleDateString('en-US', {
    month: 'short',
    day: 'numeric',
    ...(withYear ? { year: 'numeric' } : {}),
    timeZone: 'UTC',
  });
}
