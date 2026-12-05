import React from 'react';
import RiverScene from './RiverScene';
import { dataAgeMs, isStatusUnknown } from '../utils/freshness';
import { centralMinutes, sceneGauge, skyPhase, stageSentence } from '../utils/scene';

const STATUS_CONFIG = {
  major: {
    label: 'Major Flooding',
    detail: 'Take action — life-threatening flooding likely. Do not drive through flooded roads.',
    mod: 'major',
  },
  moderate: {
    label: 'Moderate Flooding',
    detail: 'Significant flooding of roads and low-lying property.',
    mod: 'moderate',
  },
  minor: {
    label: 'Minor Flooding',
    detail: 'Minor flooding of low-lying areas. Use caution near rivers and streams.',
    mod: 'minor',
  },
  action: {
    label: 'Action Stage',
    detail: 'Rivers approaching flood stage. Monitoring recommended.',
    mod: 'action',
  },
  normal: {
    label: 'All Clear',
    detail: 'River levels are normal across central Wisconsin.',
    mod: 'normal',
  },
};

const SEVERITY_ORDER = ['major', 'moderate', 'minor', 'action', 'normal'];

function worstStatus(gauges) {
  for (const s of SEVERITY_ORDER) {
    if (gauges.some((g) => g.flood_status === s)) return s;
  }
  return 'normal';
}

function formatAge(ms) {
  const hours = Math.round(ms / 3600000);
  if (hours < 48) return `${hours} hours`;
  return `${Math.round(hours / 24)} days`;
}

// Deepest snow across the basins, for the scene's bank.
function snowDepth(snowpack) {
  return Math.max(0, ...(snowpack?.basins || []).map((b) => b.depth_in || 0));
}

export default function HeroStatus({ gauges, generatedAt, sun, snowpack, forecast }) {
  if (!gauges || gauges.length === 0) return null;

  const { phase } = skyPhase(sun, centralMinutes());
  const scene = {
    sun,
    snowDepthIn: snowDepth(snowpack),
    weatherCode: forecast?.[0]?.weather_code,
  };

  const ageMs = dataAgeMs(generatedAt);
  if (isStatusUnknown(generatedAt)) {
    // Too old to claim a level: the scene goes grey and holds still.
    return (
      <div className={`hero hero--unknown hero--${phase}`} role="status">
        <RiverScene {...scene} gauge={null} frozen />
        <div className="hero__text">
          <h1 className="hero__headline">Status unavailable</h1>
          <p className="hero__detail">
            Our river data is {formatAge(ageMs)} old, so we can’t confirm current conditions.
            Check the{' '}
            <a href="https://water.noaa.gov/wfo/grb" target="_blank" rel="noopener noreferrer">
              National Weather Service
            </a>{' '}
            for flood warnings.
          </p>
        </div>
      </div>
    );
  }

  const worst = worstStatus(gauges);
  const conf = STATUS_CONFIG[worst];
  const flooding = gauges.filter((g) =>
    ['minor', 'moderate', 'major'].includes(g.flood_status)
  );
  const action = gauges.filter((g) => g.flood_status === 'action');

  let detail = conf.detail;
  if (flooding.length > 0) {
    detail = `${flooding.map((g) => g.short_name).join(', ')} at flood stage.`;
  } else if (action.length > 0) {
    detail = `${action.map((g) => g.short_name).join(', ')} above action stage — monitoring.`;
  }

  // The scene shows the gauge in the worst state, or Rothschild on a quiet day.
  const pictured = sceneGauge(gauges);
  const stage = pictured?.current?.gage_height_ft;
  const sentence = pictured ? stageSentence(stage, pictured.flood_stages) : null;

  return (
    <div className={`hero hero--${conf.mod} hero--${phase}`} role="status">
      <RiverScene {...scene} gauge={pictured} />
      <div className="hero__text">
        {/* The page h1: the SEO prerender's heading is wiped when React
            mounts, so this is the only top-level heading readers get. */}
        <h1 className="hero__headline">{conf.label}</h1>
        <p className="hero__detail">{detail}</p>
        {pictured && sentence && (
          <p className="hero__reading">
            {pictured.name}: <strong>{stage.toFixed(2)} ft</strong>, {sentence}
          </p>
        )}
      </div>
    </div>
  );
}
