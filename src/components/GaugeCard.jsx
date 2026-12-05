import React from 'react';
import Sparkline from './Sparkline';
import HistoryChart from './HistoryChart';
import GaugeMap from './GaugeMap';
import LureSuggestions from './LureSuggestions';
import { computeTrend, trendText, TREND_ARROWS } from '../utils/trend';
import { tempStyle } from '../utils/waterTemp';

const REC_STATUS = {
  ideal:     { label: 'Ideal', css: 'ideal' },
  caution:   { label: 'Caution', css: 'caution' },
  dangerous: { label: 'Dangerous', css: 'dangerous' },
  low:       { label: 'Low Flow', css: 'low' },
  cold:      { label: 'Cold water', css: 'cold', tip: 'Water is under 50°F — cold-shock risk. Dress for immersion.' },
};

const ACTIVITY_LABELS = {
  kayaking: 'Kayaking',
  tubing: 'Tubing',
};

const CLARITY_CONFIG = {
  clear:    { label: 'Clear', css: 'clear' },
  good:     { label: 'Good', css: 'good' },
  moderate: { label: 'Moderate', css: 'moderate' },
  murky:    { label: 'Murky', css: 'murky' },
  poor:     { label: 'Poor', css: 'poor' },
};

const STATUS_CONFIG = {
  normal:   { label: 'Normal',      css: 'normal' },
  action:   { label: 'Action',      css: 'action' },
  minor:    { label: 'Minor Flood', css: 'minor' },
  moderate: { label: 'Moderate',    css: 'moderate' },
  major:    { label: 'Major Flood', css: 'major' },
};

// "Today vs. normal" flow comparison, keyed to the USGS WaterWatch percentile class.
const NORMAL_FLOW_CONFIG = {
  much_below: { label: 'Much below normal', css: 'much-below' },
  below:      { label: 'Below normal',      css: 'below' },
  normal:     { label: 'Near normal',       css: 'normal' },
  above:      { label: 'Above normal',      css: 'above' },
  much_above: { label: 'Much above normal', css: 'much-above' },
};

// Flows under 10 cfs keep their decimal; larger ones get thousands separators.
function fmtCfs(v) {
  return v < 10 ? String(v) : Math.round(v).toLocaleString('en-US');
}

// The label is a percentile class, so it's paired with the range that class
// is measured against. (It used to sit beside "% of median", and the two
// disagreed on skewed days: "Near normal · 179%" next to "Much above · 178%".)
function VsNormal({ normalFlow }) {
  if (!normalFlow || normalFlow.pct_of_median == null) return null;
  const conf = NORMAL_FLOW_CONFIG[normalFlow.class] || NORMAL_FLOW_CONFIG.normal;
  const hasRange = normalFlow.typical_low_cfs != null && normalFlow.typical_high_cfs != null;
  const tip = `${normalFlow.years ? `${normalFlow.years} median` : 'Median'} for today: `
    + `${normalFlow.median_cfs.toLocaleString('en-US')} cfs`
    + (normalFlow.count ? ` (${normalFlow.count} years of record)` : '');
  return (
    <div className={`gauge-card__vs-normal vs-normal--${conf.css}`} title={tip}>
      <span className="vs-normal__dot" aria-hidden="true" />
      <span className="vs-normal__text">
        {conf.label} for this date
        {hasRange ? (
          <>
            {' · typical '}
            <strong>
              {fmtCfs(normalFlow.typical_low_cfs)}–{fmtCfs(normalFlow.typical_high_cfs)} cfs
            </strong>
          </>
        ) : (
          <> · median <strong>{fmtCfs(normalFlow.median_cfs)} cfs</strong></>
        )}
      </span>
    </div>
  );
}

function formatCrestTime(isoStr) {
  if (!isoStr) return '';
  try {
    const d = new Date(isoStr);
    return d.toLocaleString('en-US', {
      weekday: 'short',
      hour: 'numeric',
      minute: '2-digit',
    });
  } catch {
    return '';
  }
}

function formatTimestamp(isoStr) {
  if (!isoStr) return 'No data';
  try {
    const d = new Date(isoStr);
    return d.toLocaleString('en-US', {
      month: 'short',
      day: 'numeric',
      hour: 'numeric',
      minute: '2-digit',
      timeZoneName: 'short',
    });
  } catch {
    return isoStr;
  }
}

function formatNumber(val, decimals = 1) {
  if (val == null) return '\u2014';
  return Number(val).toLocaleString('en-US', {
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  });
}

function FloodStageBar({ gageHeight, stages }) {
  if (!stages || gageHeight == null) return null;

  const maxVal = stages.major * 1.15;
  const pct = (v) => Math.min(100, Math.max(0, (v / maxVal) * 100));

  const currentPct = pct(gageHeight);
  const actionPct = pct(stages.action);
  const minorPct = pct(stages.minor);

  let fillClass = 'stage-bar__fill--normal';
  if (gageHeight >= stages.major) fillClass = 'stage-bar__fill--major';
  else if (gageHeight >= stages.moderate) fillClass = 'stage-bar__fill--moderate';
  else if (gageHeight >= stages.minor) fillClass = 'stage-bar__fill--minor';
  else if (gageHeight >= stages.action) fillClass = 'stage-bar__fill--action';

  return (
    <div className="stage-bar">
      <div className="stage-bar__track">
        <div className="stage-bar__marker stage-bar__marker--action" style={{ left: `${actionPct}%` }} title={`Action: ${stages.action} ft`} />
        <div className="stage-bar__marker stage-bar__marker--minor" style={{ left: `${minorPct}%` }} title={`Minor flood: ${stages.minor} ft`} />
        <div className={`stage-bar__fill ${fillClass}`} style={{ width: `${currentPct}%` }} />
        <div className="stage-bar__current" style={{ left: `${currentPct}%` }} />
      </div>
      <div className="stage-bar__labels">
        <span className="stage-bar__label-left">{formatNumber(gageHeight, 1)} ft</span>
        <span className="stage-bar__label-right">Action {stages.action} &middot; Flood {stages.minor} ft</span>
      </div>
    </div>
  );
}

const TREND_LABELS = { rising: 'Rising', falling: 'Falling', steady: 'Steady' };

function Chevron() {
  return (
    <svg className="gauge-card__chevron" viewBox="0 0 20 20" fill="none" aria-hidden="true">
      <path d="M5 7.5l5 5 5-5" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

// Cards are compact by default (name, readings, trend, a week's sparkline)
// and open in place to the full detail. `expanded` and `onToggle` come from
// App so the glance table, the map and deep links can open a card too.
export default function GaugeCard({ gauge, statusUnknown = false, expanded = true, onToggle }) {
  const { current, history, flood_status, flood_stages } = gauge;
  const hasData = current && (current.gage_height_ft != null || current.streamflow_cfs != null);
  const statusConf = STATUS_CONFIG[flood_status] || STATUS_CONFIG.normal;
  const isAlert = ['minor', 'moderate', 'major'].includes(flood_status);
  const trend = computeTrend(history);

  const cardClass = [
    'gauge-card',
    flood_status !== 'normal' ? `gauge-card--${statusConf.css}` : '',
    expanded || !hasData ? 'gauge-card--open' : '',
  ].filter(Boolean).join(' ');
  const detailsId = `gauge-details-${gauge.id}`;
  const sparkKey = (history || []).some((h) => h.streamflow_cfs != null)
    ? 'streamflow_cfs'
    : 'gage_height_ft';
  const badge = hasData && flood_stages && (
    <span
      className={`gauge-card__status-badge badge--${statusUnknown ? 'stale' : statusConf.css}`}
      title={statusUnknown ? 'Last known status — this reading is more than 6 hours old' : undefined}
    >
      {statusConf.label}
    </span>
  );
  const title = (
    <div>
      <div className="gauge-card__name">{gauge.short_name}</div>
      <div className="gauge-card__description">{gauge.description}</div>
    </div>
  );

  return (
    <div className={cardClass}>
      {hasData ? (
        <button
          type="button"
          className="gauge-card__toggle"
          aria-expanded={expanded}
          aria-controls={detailsId}
          onClick={() => onToggle?.(gauge.id)}
        >
          {title}
          <span className="gauge-card__toggle-side">
            {badge}
            <Chevron />
          </span>
        </button>
      ) : (
        <div className="gauge-card__header">{title}</div>
      )}

      {hasData ? (
        <>
          <div className="gauge-card__summary">
          <div className="gauge-card__readings">
            {current.gage_height_ft != null && (
              <div className="gauge-card__reading">
                <div className="gauge-card__reading-label">Gage Height</div>
                <div className={`gauge-card__reading-value ${isAlert ? 'reading-value--alert' : ''}`}>
                  {formatNumber(current.gage_height_ft, 2)}
                  <span className="gauge-card__reading-unit">ft</span>
                </div>
              </div>
            )}
            {current.streamflow_cfs != null && (
              <div className="gauge-card__reading">
                <div className="gauge-card__reading-label">Streamflow</div>
                <div className="gauge-card__reading-value">
                  {formatNumber(current.streamflow_cfs, 0)}
                  <span className="gauge-card__reading-unit">cfs</span>
                </div>
              </div>
            )}
            {current.water_temp_f != null && (() => {
              const ts = tempStyle(current.water_temp_f);
              const fromWvic = current.water_temp_source === 'wvic';
              const tip = fromWvic
                ? `Daily reading from WVIC (provisional)${current.water_temp_date ? `, ${current.water_temp_date}` : ''}`
                : undefined;
              return (
                <div className="gauge-card__reading" title={tip}>
                  <div className="gauge-card__reading-label">
                    Water Temp{fromWvic ? ' (daily)' : ''}
                  </div>
                  <div className="gauge-card__reading-value" style={{ color: ts.color }}>
                    {formatNumber(current.water_temp_f, 1)}
                    <span className="gauge-card__reading-unit">&deg;F</span>
                  </div>
                  <div className="gauge-card__temp-context" style={{ color: ts.color }}>
                    {ts.label}
                  </div>
                  {fromWvic && (
                    <div className="gauge-card__reading-source">WVIC · provisional</div>
                  )}
                </div>
              );
            })()}
            {current.water_temp_f == null && gauge.has_temp_sensor && (
              <div className="gauge-card__reading">
                <div className="gauge-card__reading-label">Water Temp</div>
                <div className="gauge-card__reading-value" style={{ color: 'var(--wpr-ink-muted)', fontSize: '0.85rem' }}>
                  Offline
                </div>
              </div>
            )}
          </div>

          {history && history.length >= 2 && (
            <div className="gauge-card__mini">
              <Sparkline data={history} valueKey={sparkKey} width={96} height={30} />
            </div>
          )}
          </div>

          {trend && (
            <div className={`gauge-card__trend gauge-card__trend--${trend.dir}`}>
              <span aria-hidden="true">{TREND_ARROWS[trend.dir]}</span>{' '}
              {TREND_LABELS[trend.dir]}
              {trend.dir !== 'steady' && <> · {trendText(trend)}</>}
            </div>
          )}

          <div className="gauge-card__details" id={detailsId}>
          <div className="gauge-card__details-inner">

          {/* Shown only where the forecast has held up against the gauge
              (nwm_forecast.trusted, scored from the archive). */}
          {gauge.nwm_forecast?.trusted && gauge.nwm_forecast.next24h_pct != null && (() => {
            const f = gauge.nwm_forecast;
            const dir = f.class || 'steady';
            const tip = `NOAA National Water Model flow forecast${
              f.issued ? `, issued ${formatCrestTime(f.issued)}` : ''
            }${f.carried_forward ? ` — latest run available (${f.age_h}h old)` : ''}${
              f.baseline === 'model' ? ' (vs. the model’s own current estimate)' : ''
            }${
              f.skill?.model_err_pct != null
                ? `. Over the past month its forecasts here were typically within ${Math.round(f.skill.model_err_pct)}% of the reading.`
                : ''
            }`;
            return (
              <div className={`gauge-card__nwm gauge-card__nwm--${dir}`} title={tip}>
                <span className="gauge-card__nwm-label">Forecast</span>
                <span aria-hidden="true">{TREND_ARROWS[dir]}</span>{' '}
                {(() => {
                  if (dir === 'steady') return 'Holding steady';
                  const horizon = f.horizon_h || 24;
                  // Percentages off a tiny base read as alarming ("+245%" on
                  // a 4 cfs trout stream is a 10 cfs ripple) — show the
                  // absolute target instead on very low flows.
                  const flow = current.streamflow_cfs;
                  // Same for swings past ±60%: after a storm spike the
                  // model's "-96%" is true but says less than "to ~30 cfs".
                  // next24h_pct is measured from the observed flow to the
                  // forecast at `horizon`, so this recovers that forecast
                  // value — not the extreme of the whole 3-day series.
                  const bigSwing = Math.abs(f.next24h_pct) >= 60;
                  if (flow != null && f.baseline !== 'model' && (flow < 25 || bigSwing)) {
                    const target = flow * (1 + f.next24h_pct / 100);
                    // The model recedes much faster than these rivers do
                    // (it had Big Rib falling from 936 to 28 cfs in 16h, in
                    // a week whose low was 72). A target under the week's
                    // observed low isn't credible enough to print.
                    const weekFlows = (gauge.history || [])
                      .map((h) => h.streamflow_cfs)
                      .filter((v) => v != null);
                    if (weekFlows.length && target < Math.min(...weekFlows)) {
                      return `Falling over the next ${horizon}h`;
                    }
                    const shown = target < 10
                      ? Math.round(target * 10) / 10
                      : Math.round(target).toLocaleString('en-US');
                    return `to ~${shown} cfs in ${horizon}h`;
                  }
                  return `${f.next24h_pct > 0 ? '+' : ''}${f.next24h_pct}% next ${horizon}h`;
                })()}
                {f.carried_forward && (
                  <span className="gauge-card__nwm-age"> · model run {f.age_h}h old</span>
                )}
              </div>
            );
          })()}

          {gauge.upstream_rain?.inches >= 0.1 && (
            <div
              className={`gauge-card__rain${gauge.upstream_rain.inches >= 0.75 ? ' gauge-card__rain--heavy' : ''}`}
              title={`24-hour rainfall forecast for the ${gauge.upstream_rain.label}, upstream of this gauge`}
            >
              <span aria-hidden="true">🌧️</span> {gauge.upstream_rain.inches.toFixed(2)} in
              forecast upstream (24h)
            </div>
          )}

          {current.precip_24h_in != null && current.precip_24h_in > 0 && (
            <div className="gauge-card__precip">
              <span aria-hidden="true">💧</span> Last 24h precip:{' '}
              <span className="gauge-card__precip-value">
                {formatNumber(current.precip_24h_in, 2)} in
              </span>
            </div>
          )}

          {current.ice_affected && (
            <div className="gauge-card__ice">
              <span aria-hidden="true">❄️</span> Ice-affected — USGS flags this reading as
              unreliable. Ice backs water up, so the level can read high.
            </div>
          )}

          <VsNormal normalFlow={gauge.normal_flow} />

          <FloodStageBar gageHeight={current.gage_height_ft} stages={flood_stages} />

          {gauge.nws_forecast && (
            <div className="gauge-card__forecast">
              <span className="gauge-card__forecast-label">NWS Forecast</span>
              <span className="gauge-card__forecast-value">
                Crest {formatNumber(gauge.nws_forecast.peak_stage, 1)}{' '}
                {gauge.nws_forecast.units || 'ft'}
              </span>
              {gauge.nws_forecast.peak_time && (
                <span className="gauge-card__forecast-time">
                  {formatCrestTime(gauge.nws_forecast.peak_time)}
                </span>
              )}
            </div>
          )}

          <HistoryChart gauge={gauge}>
          {history && history.length >= 2 && (() => {
            const hasFlow = history.some((h) => h.streamflow_cfs != null);
            const sparkKey = hasFlow ? 'streamflow_cfs' : 'gage_height_ft';
            const vals = history.map((h) => h[sparkKey]).filter((v) => v != null);
            if (vals.length < 2) return null;
            // NWM forecast tail (flow plots only — the forecast is cfs).
            const fcst = hasFlow && gauge.nwm_forecast?.trusted
              ? (gauge.nwm_forecast.points || []).map((p) => p.cfs)
              : [];
            const sparkLabel = hasFlow
              ? (fcst.length ? '7-day flow + 3-day outlook' : '7-day flow trend')
              : '7-day gage height trend';
            const lo = Math.min(...vals, ...(fcst.length ? fcst : [Infinity]));
            const hi = Math.max(...vals, ...(fcst.length ? fcst : [-Infinity]));
            const fmtV = (v) =>
              hasFlow ? Math.round(v).toLocaleString('en-US') : v.toFixed(1);
            // Dashed action-stage reference line (stage plots only — flow
            // plots can't share the ft-based threshold axis).
            const refValue = !hasFlow && flood_stages ? flood_stages.action : null;
            return (
              <div className="gauge-card__sparkline-wrap">
                <div className="gauge-card__sparkline-label">
                  <span>{sparkLabel}</span>
                  <span className="gauge-card__sparkline-range">
                    {fmtV(lo)}–{fmtV(hi)} {hasFlow ? 'cfs' : 'ft'}
                  </span>
                </div>
                <div className="gauge-card__sparkline">
                  <Sparkline
                    data={history}
                    valueKey={sparkKey}
                    refValue={refValue}
                    forecast={fcst}
                  />
                </div>
              </div>
            );
          })()}
          </HistoryChart>

          {(gauge.recreation || gauge.water_clarity) && (
            <div className="gauge-card__recreation">
              {gauge.water_clarity && (() => {
                const cl = CLARITY_CONFIG[gauge.water_clarity.rating] || CLARITY_CONFIG.moderate;
                return (
                  <span className={`gauge-card__rec-badge gauge-card__rec-badge--${cl.css}`}
                    title={gauge.water_clarity.description}>
                    Clarity: {cl.label}
                  </span>
                );
              })()}
              {gauge.recreation && Object.entries(gauge.recreation).map(([activity, status]) => {
                const conf = REC_STATUS[status] || REC_STATUS.caution;
                return (
                  <span key={activity} className={`gauge-card__rec-badge gauge-card__rec-badge--${conf.css}`} title={conf.tip}>
                    {ACTIVITY_LABELS[activity] || activity}: {conf.label}
                  </span>
                );
              })}
            </div>
          )}

          {gauge.current_lures && gauge.current_lures.length > 0 && (
            <LureSuggestions lures={gauge.current_lures} />
          )}

          <GaugeMap gauge={gauge} />

          <div className="gauge-card__timestamp">
            <span>{formatTimestamp(current.timestamp)}</span>
            <span className="gauge-card__links">
              <a className="gauge-card__usgs-link" href={gauge.usgs_url} target="_blank" rel="noopener noreferrer">USGS</a>
              {gauge.nws_url && (
                <>{' \u00b7 '}<a className="gauge-card__usgs-link" href={gauge.nws_url} target="_blank" rel="noopener noreferrer">NWS</a></>
              )}
            </span>
          </div>
          </div>
          </div>
        </>
      ) : (
        <div className="gauge-card__reading gauge-card__reading--na">
          <div className="gauge-card__reading-value" style={{ color: 'var(--wpr-ink-muted)', fontSize: '1rem' }}>No current data</div>
          {gauge.nwm_forecast?.trusted && gauge.nwm_forecast.next24h_pct != null && (
            <div className={`gauge-card__nwm gauge-card__nwm--${gauge.nwm_forecast.class || 'steady'}`}
              title="NOAA National Water Model estimate — no live gauge here">
              <span className="gauge-card__nwm-label">Model</span>
              <span aria-hidden="true">{TREND_ARROWS[gauge.nwm_forecast.class || 'steady']}</span>{' '}
              {gauge.nwm_forecast.class === 'steady'
                ? 'Holding steady'
                : `${gauge.nwm_forecast.next24h_pct > 0 ? '+' : ''}${gauge.nwm_forecast.next24h_pct}% next ${gauge.nwm_forecast.horizon_h || 24}h`}
            </div>
          )}
          <div className="gauge-card__timestamp" style={{ marginTop: '0.5rem' }}>
            <span>
              {gauge.discontinued
                ? 'USGS discontinued real-time reporting at this site'
                : 'Gauge may be offline or seasonal'}
            </span>
            <a className="gauge-card__usgs-link" href={gauge.usgs_url} target="_blank" rel="noopener noreferrer">USGS &rarr;</a>
          </div>
        </div>
      )}
    </div>
  );
}
