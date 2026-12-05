import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  RANGES, buildSeries, formatDay, formatValue, loadDaily, monthTicks, niceScale,
} from '../utils/history';
import { trackEvent } from '../utils/analytics';

// The card's chart area. "7 days" is the existing two-hourly sparkline
// (passed in as children); "90 days" and "1 year" draw daily values from
// the archive, fetched the first time a reader asks for them.

const W = 480;
const H = 190;
const PAD = { top: 18, right: 10, bottom: 24, left: 10 };
const PLOT_W = W - PAD.left - PAD.right;
const PLOT_H = H - PAD.top - PAD.bottom;

function Chart({ series, actionStage, days }) {
  const [hover, setHover] = useState(null);
  const wrapRef = useRef(null);
  const { points, unit, high } = series;
  const n = points.length;

  const values = points.map((p) => p.value).filter((v) => v != null);
  const scale = niceScale(Math.min(...values), Math.max(...values));
  const x = (i) => PAD.left + (n === 1 ? 0 : (i / (n - 1)) * PLOT_W);
  const y = (v) => PAD.top + PLOT_H - ((v - scale.lo) / (scale.hi - scale.lo)) * PLOT_H;

  // One path segment per unbroken run, so a gap in the record shows as a gap.
  const runs = [];
  let run = [];
  points.forEach((p, i) => {
    if (p.value == null) {
      if (run.length) runs.push(run);
      run = [];
    } else {
      run.push([x(i), y(p.value)]);
    }
  });
  if (run.length) runs.push(run);
  const line = (pts) => pts.map(([px, py], i) => `${i ? 'L' : 'M'}${px.toFixed(1)},${py.toFixed(1)}`).join('');
  const floor = PAD.top + PLOT_H;

  const highIndex = points.indexOf(high);
  const lastIndex = n - 1 - [...points].reverse().findIndex((p) => p.value != null);
  const showAction =
    unit === 'ft' && actionStage != null && actionStage > scale.lo && actionStage < scale.hi;

  const pick = (clientX) => {
    const box = wrapRef.current?.getBoundingClientRect();
    if (!box) return;
    const ratio = ((clientX - box.left) / box.width) * W;
    let i = Math.round(((ratio - PAD.left) / PLOT_W) * (n - 1));
    i = Math.max(0, Math.min(n - 1, i));
    // Snap to the nearest day that has a value.
    for (let d = 0; d < n; d += 1) {
      if (points[i - d]?.value != null) return setHover(i - d);
      if (points[i + d]?.value != null) return setHover(i + d);
    }
    return undefined;
  };

  const onKey = (e) => {
    if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
    e.preventDefault();
    const step = e.key === 'ArrowLeft' ? -1 : 1;
    let i = hover ?? lastIndex;
    do { i += step; } while (i >= 0 && i < n && points[i].value == null);
    if (i >= 0 && i < n) setHover(i);
  };

  const active = hover != null ? points[hover] : null;
  const tipLeft = active ? (x(hover) / W) * 100 : 0;
  const summary = `${days === 365 ? 'Past year' : `Past ${days} days`} of daily ${
    unit === 'cfs' ? 'mean flow' : 'gage height'
  }, ${formatDay(series.start, true)} to ${formatDay(series.end, true)}. High ${formatValue(
    high.value, unit)} on ${formatDay(high.date)}, low ${formatValue(series.low.value, unit)} on ${formatDay(
    series.low.date)}.`;

  return (
    <div
      className="history-chart__plot"
      ref={wrapRef}
      tabIndex={0}
      role="img"
      aria-label={`${summary} Use the left and right arrow keys to read individual days.`}
      onPointerMove={(e) => pick(e.clientX)}
      onPointerDown={(e) => pick(e.clientX)}
      onPointerLeave={() => setHover(null)}
      onBlur={() => setHover(null)}
      onKeyDown={onKey}
    >
      <svg viewBox={`0 0 ${W} ${H}`} aria-hidden="true">
        {scale.values.map((v) => (
          <g key={v}>
            <line className="history-chart__grid" x1={PAD.left} x2={W - PAD.right} y1={y(v)} y2={y(v)} />
            <text className="history-chart__axis" x={PAD.left} y={y(v) - 4}>
              {unit === 'ft' ? v.toFixed(1) : v.toLocaleString('en-US')}
            </text>
          </g>
        ))}
        {monthTicks(points).map((t) => (
          <g key={t.date}>
            <line className="history-chart__tick" x1={x(t.index)} x2={x(t.index)} y1={floor} y2={floor + 4} />
            {/* A month that starts at the right edge has no room for its name. */}
            {x(t.index) < W - PAD.right - 24 && (
            <text className="history-chart__axis" x={x(t.index) + 3} y={H - 6}>
              {new Date(`${t.date}T12:00:00Z`).toLocaleDateString('en-US', { month: 'short', timeZone: 'UTC' })}
            </text>
            )}
          </g>
        ))}
        {showAction && (
          <g>
            <line className="history-chart__action" x1={PAD.left} x2={W - PAD.right} y1={y(actionStage)} y2={y(actionStage)} />
            <text className="history-chart__axis history-chart__axis--end" x={W - PAD.right} y={y(actionStage) - 4}>
              Action stage {actionStage} ft
            </text>
          </g>
        )}
        {runs.map((pts) => (
          <g key={pts[0][0]}>
            <path
              className="history-chart__area"
              d={`${line(pts)}L${pts[pts.length - 1][0].toFixed(1)},${floor}L${pts[0][0].toFixed(1)},${floor}Z`}
            />
            <path className="history-chart__line" d={line(pts)} />
          </g>
        ))}
        <circle className="history-chart__dot history-chart__dot--high" cx={x(highIndex)} cy={y(high.value)} r="4" />
        {/* The tooltip sits where this label does, so it steps aside. */}
        {!active && (
        <text
          className={`history-chart__label${x(highIndex) > W * 0.62 ? ' history-chart__axis--end' : ''}`}
          x={x(highIndex) + (x(highIndex) > W * 0.62 ? -8 : 8)}
          y={Math.max(11, y(high.value) - 6)}
        >
          High {formatValue(high.value, unit)} · {formatDay(high.date)}
        </text>
        )}
        {lastIndex !== highIndex && (
          <circle className="history-chart__dot" cx={x(lastIndex)} cy={y(points[lastIndex].value)} r="4" />
        )}
        {active && (
          <g>
            <line className="history-chart__cross" x1={x(hover)} x2={x(hover)} y1={PAD.top} y2={floor} />
            <circle className="history-chart__dot history-chart__dot--hover" cx={x(hover)} cy={y(active.value)} r="4.5" />
          </g>
        )}
      </svg>
      {active && (
        <div
          className="history-chart__tip"
          style={{ left: `${tipLeft}%`, transform: `translateX(${tipLeft > 70 ? '-100%' : tipLeft < 30 ? '0' : '-50%'})` }}
        >
          <span className="history-chart__tip-date">{formatDay(active.date, true)}</span>
          <strong>{formatValue(active.value, unit)}</strong>
          {unit === 'cfs' && active.stage != null && <span>{formatValue(active.stage, 'ft')}</span>}
        </div>
      )}
    </div>
  );
}

export default function HistoryChart({ gauge, children }) {
  const [range, setRange] = useState('7d');
  const [state, setState] = useState({ status: 'idle', rows: null });
  const days = RANGES.find((r) => r.key === range).days;

  useEffect(() => {
    if (range === '7d' || state.status === 'ready' || state.status === 'loading') return undefined;
    let live = true;
    setState({ status: 'loading', rows: null });
    loadDaily(gauge.id)
      .then((rows) => live && setState({ status: 'ready', rows }))
      .catch(() => live && setState({ status: 'error', rows: null }));
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [range, gauge.id]);

  const series = useMemo(
    () => (state.rows ? buildSeries(state.rows, days) : null),
    [state.rows, days],
  );

  const choose = (key) => {
    setRange(key);
    if (key !== '7d') trackEvent('history_range', { gauge: gauge.id, range: key });
  };

  let body = children;
  if (range !== '7d') {
    if (state.status === 'error') {
      body = <p className="history-chart__note">History isn’t available right now. Try again in a few minutes.</p>;
    } else if (state.status !== 'ready') {
      body = <div className="history-chart__loading" aria-live="polite">Loading history…</div>;
    } else if (!series || series.count < 7) {
      body = <p className="history-chart__note">Not enough history on record for this gauge yet.</p>;
    } else {
      // The archive may hold less than the range asked for (it began in
      // November 2026 for gauges USGS publishes no daily flow for).
      const short = series.count < days * 0.8;
      body = (
        <>
          <Chart series={series} actionStage={gauge.flood_stages?.action} days={days} />
          <p className="history-chart__caption">
            Daily {series.unit === 'cfs' ? 'mean flow' : 'gage height'}
            {short ? ` since ${formatDay(series.start, true)}, as far back as our record goes` : ''}
            . Low {formatValue(series.low.value, series.unit)} on {formatDay(series.low.date)}.
            Recent days are provisional.
          </p>
        </>
      );
    }
  }

  return (
    <div className="history-chart">
      <div className="history-chart__ranges" role="group" aria-label="Chart range">
        {RANGES.map((r) => (
          <button
            key={r.key}
            type="button"
            className="history-chart__range"
            aria-pressed={range === r.key}
            onClick={() => choose(r.key)}
          >
            {r.label}
          </button>
        ))}
      </div>
      {body}
    </div>
  );
}
