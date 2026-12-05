import React from 'react';
import {
  centralMinutes,
  levelFraction,
  precipKind,
  skyPhase,
  waveSeconds,
} from '../utils/scene';

// The picture behind the hero headline: a river bank drawn from the data.
//   water height  = the gauge's stage on its own flood-stage staff
//   water speed   = today's flow against normal for the date
//   water colour  = flood status (clear teal, then silted amber and red)
//   sky and light = the actual time of day in Wausau
//   bank          = snow cover from the snow analysis, rain or snow falling
// It is decoration for assistive tech: the headline, detail and reading
// beside it say everything the picture does.
//
// Geometry is in CSS (see .river-scene in index.css). The component only
// sets custom properties, so there is no layout work per frame.

export default function RiverScene({ gauge, sun, snowDepthIn, weatherCode, frozen = false }) {
  const stages = gauge?.flood_stages;
  const stage = gauge?.current?.gage_height_ft;
  const { phase, dayFraction } = skyPhase(sun, centralMinutes());
  const level = frozen ? 0.4 : levelFraction(stage, stages);
  const status = frozen ? 'unknown' : gauge?.flood_status || 'normal';
  const falling = frozen ? null : precipKind(weatherCode);
  const snowy = (snowDepthIn || 0) >= 1;

  // Sun travels a shallow arc across the right two thirds of the scene,
  // clear of the headline.
  const sunStyle =
    dayFraction == null
      ? undefined
      : {
          left: `${38 + dayFraction * 54}%`,
          top: `${16 + (1 - Math.sin(dayFraction * Math.PI)) * 34}%`,
        };

  const style = {
    '--level': level.toFixed(4),
    '--wave-s': `${waveSeconds(gauge?.normal_flow?.class)}s`,
    '--mark-action': stages ? levelFraction(stages.action, stages).toFixed(4) : 0,
    '--mark-flood': stages ? levelFraction(stages.minor, stages).toFixed(4) : 0,
  };

  const classes = [
    'river-scene',
    `river-scene--${phase}`,
    `river-scene--${status}`,
    snowy ? 'river-scene--snow' : '',
  ].filter(Boolean).join(' ');

  return (
    <div className={classes} style={style} aria-hidden="true">
      <div className="river-scene__sky" />
      {phase === 'night' ? (
        <div className="river-scene__moon" />
      ) : (
        sunStyle && <div className="river-scene__sun" style={sunStyle} />
      )}
      <div className="river-scene__hills" />
      <div className="river-scene__trees" />
      <div className="river-scene__bank" />

      {stages && !frozen && (
        <div className="river-scene__staff">
          <div className="river-scene__staff-board" />
          <div className="river-scene__mark river-scene__mark--flood">
            <span>Flood {stages.minor} ft</span>
          </div>
          <div className="river-scene__mark river-scene__mark--action">
            <span>Action {stages.action} ft</span>
          </div>
        </div>
      )}

      <div className="river-scene__water">
        <div className="river-scene__wave river-scene__wave--back" />
        <div className="river-scene__wave river-scene__wave--front" />
        <div className="river-scene__body" />
        {stage != null && !frozen && (
          <div className="river-scene__reading">
            <strong>{stage.toFixed(2)}</strong> ft
          </div>
        )}
      </div>

      {falling && <div className={`river-scene__fall river-scene__fall--${falling}`} />}
    </div>
  );
}
