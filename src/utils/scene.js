// Pure helpers for the hero river scene: everything the picture shows is
// derived here from the payload, so it can be tested without a browser.

const SEVERITY = ['major', 'moderate', 'minor', 'action'];

// "7:20 AM" -> minutes after midnight (null if unparseable).
export function clockToMinutes(text) {
  const m = /^(\d{1,2}):(\d{2})\s*([AP]M)$/i.exec((text || '').trim());
  if (!m) return null;
  const hour = (Number(m[1]) % 12) + (m[3].toUpperCase() === 'PM' ? 12 : 0);
  return hour * 60 + Number(m[2]);
}

// Minutes after midnight in Wausau, whatever zone the reader is in.
export function centralMinutes(now = new Date()) {
  const parts = new Intl.DateTimeFormat('en-US', {
    timeZone: 'America/Chicago',
    hour: 'numeric',
    minute: 'numeric',
    hourCycle: 'h23',
  }).formatToParts(now);
  const get = (type) => Number(parts.find((p) => p.type === type)?.value);
  return get('hour') * 60 + get('minute');
}

/**
 * Sky phase and where the sun sits. `sun` carries the payload's sunrise,
 * sunset, civil_dawn and civil_dusk strings. Without them it is "day".
 * dayFraction runs 0 at sunrise to 1 at sunset (null outside daylight).
 */
export function skyPhase(sun, minutes) {
  const rise = clockToMinutes(sun?.sunrise);
  const set = clockToMinutes(sun?.sunset);
  if (rise == null || set == null || set <= rise) return { phase: 'day', dayFraction: 0.5 };
  const dawn = clockToMinutes(sun?.civil_dawn) ?? rise - 30;
  const dusk = clockToMinutes(sun?.civil_dusk) ?? set + 30;

  if (minutes < dawn || minutes >= dusk) return { phase: 'night', dayFraction: null };
  if (minutes < rise) return { phase: 'dawn', dayFraction: null };
  if (minutes >= set) return { phase: 'dusk', dayFraction: null };
  const dayFraction = (minutes - rise) / (set - rise);
  // The half hour either side of the horizon is still coloured light.
  if (minutes - rise < 40) return { phase: 'dawn', dayFraction };
  if (set - minutes < 40) return { phase: 'dusk', dayFraction };
  return { phase: 'day', dayFraction };
}

/**
 * The gauge the scene depicts: the one in the worst flood state, else the
 * Wisconsin River at Rothschild (the Wausau gauge), else the first gauge
 * that has both a stage reading and flood stages.
 */
export function sceneGauge(gauges) {
  const usable = (gauges || []).filter(
    (g) => g.flood_stages?.major && g.current?.gage_height_ft != null,
  );
  for (const status of SEVERITY) {
    const hit = usable.find((g) => g.flood_status === status);
    if (hit) return hit;
  }
  return usable.find((g) => g.id === '05398000') || usable[0] || null;
}

// The staff runs from zero to a little past major flood stage, the same
// scale the stage bar on each card uses.
export function staffTop(stages) {
  return stages.major * 1.15;
}

export function levelFraction(value, stages) {
  if (value == null || !stages?.major) return 0;
  return Math.min(1, Math.max(0, value / staffTop(stages)));
}

// Seconds for one wave to cross its tile: fast water in high flow.
const WAVE_SECONDS = { much_below: 15, below: 12, normal: 9, above: 6.5, much_above: 4.5 };
export function waveSeconds(flowClass) {
  return WAVE_SECONDS[flowClass] || WAVE_SECONDS.normal;
}

// WMO weather code -> what is falling, if anything.
export function precipKind(code) {
  if (code == null) return null;
  if ((code >= 71 && code <= 77) || code === 85 || code === 86) return 'snow';
  if ((code >= 51 && code <= 67) || (code >= 80 && code <= 82) || code >= 95) return 'rain';
  return null;
}

// "4.1 ft below action stage" / "0.6 ft above flood stage".
export function stageSentence(value, stages) {
  if (value == null || !stages) return null;
  const fmt = (n) => Math.abs(n).toFixed(1);
  if (value >= stages.minor) return `${fmt(value - stages.minor)} ft above flood stage`;
  if (value >= stages.action) return `${fmt(stages.minor - value)} ft below flood stage`;
  return `${fmt(stages.action - value)} ft below action stage`;
}
