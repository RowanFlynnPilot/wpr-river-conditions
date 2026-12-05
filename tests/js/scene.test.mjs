// Run with `npm test`.
import test from 'node:test';
import assert from 'node:assert/strict';

import {
  clockToMinutes, levelFraction, precipKind, sceneGauge, skyPhase, stageSentence, waveSeconds,
} from '../../src/utils/scene.js';

const ROTHSCHILD = { action: 18, minor: 25, moderate: 27, major: 28 };
const SUN = { civil_dawn: '6:47 AM', sunrise: '7:20 AM', sunset: '4:17 PM', civil_dusk: '4:50 PM' };

test('clock strings parse to minutes', () => {
  assert.equal(clockToMinutes('7:20 AM'), 440);
  assert.equal(clockToMinutes('12:05 AM'), 5);
  assert.equal(clockToMinutes('12:30 PM'), 750);
  assert.equal(clockToMinutes('4:17 PM'), 977);
  assert.equal(clockToMinutes('soon'), null);
  assert.equal(clockToMinutes(undefined), null);
});

test('sky phase follows the day in Wausau', () => {
  const at = (clock) => skyPhase(SUN, clockToMinutes(clock)).phase;
  assert.equal(at('3:00 AM'), 'night');
  assert.equal(at('7:00 AM'), 'dawn');
  assert.equal(at('7:40 AM'), 'dawn');
  assert.equal(at('12:00 PM'), 'day');
  assert.equal(at('4:00 PM'), 'dusk');
  assert.equal(at('4:30 PM'), 'dusk');
  assert.equal(at('9:00 PM'), 'night');
  assert.equal(skyPhase(null, 300).phase, 'day');
});

test('the sun crosses from sunrise to sunset', () => {
  assert.equal(skyPhase(SUN, clockToMinutes('7:20 AM')).dayFraction, 0);
  const noon = skyPhase(SUN, clockToMinutes('11:48 AM')).dayFraction;
  assert.ok(noon > 0.49 && noon < 0.51);
  assert.equal(skyPhase(SUN, clockToMinutes('9:00 PM')).dayFraction, null);
});

test('water level sits on the same scale as the staff marks', () => {
  assert.equal(levelFraction(0, ROTHSCHILD), 0);
  assert.ok(Math.abs(levelFraction(13.86, ROTHSCHILD) - 0.4304) < 0.001);
  assert.ok(levelFraction(18, ROTHSCHILD) < levelFraction(25, ROTHSCHILD));
  assert.equal(levelFraction(40, ROTHSCHILD), 1);
  assert.equal(levelFraction(5, null), 0);
  assert.equal(levelFraction(null, ROTHSCHILD), 0);
});

test('the scene pictures the worst gauge, else Rothschild', () => {
  const g = (id, status, stage = 5) => ({
    id, flood_status: status, flood_stages: ROTHSCHILD, current: { gage_height_ft: stage },
  });
  const quiet = [g('04074950', 'normal'), g('05398000', 'normal')];
  assert.equal(sceneGauge(quiet).id, '05398000');
  assert.equal(sceneGauge([...quiet, g('05396000', 'action'), g('05399500', 'minor')]).id, '05399500');
  // A gauge with no thresholds or no reading can't be drawn.
  assert.equal(sceneGauge([{ id: 'x', flood_status: 'major', flood_stages: null, current: {} }]), null);
  assert.equal(sceneGauge([]), null);
});

test('stage is described against the next threshold', () => {
  assert.equal(stageSentence(13.86, ROTHSCHILD), '4.1 ft below action stage');
  assert.equal(stageSentence(20, ROTHSCHILD), '5.0 ft below flood stage');
  assert.equal(stageSentence(25.6, ROTHSCHILD), '0.6 ft above flood stage');
  assert.equal(stageSentence(null, ROTHSCHILD), null);
});

test('waves speed up with flow, and weather codes map to rain or snow', () => {
  assert.ok(waveSeconds('much_above') < waveSeconds('normal'));
  assert.ok(waveSeconds('normal') < waveSeconds('much_below'));
  assert.equal(waveSeconds(undefined), waveSeconds('normal'));
  assert.equal(precipKind(63), 'rain');
  assert.equal(precipKind(73), 'snow');
  assert.equal(precipKind(86), 'snow');
  assert.equal(precipKind(2), null);
  assert.equal(precipKind(undefined), null);
});
