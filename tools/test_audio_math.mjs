#!/usr/bin/env node
// Node test for port/web/audio_math.js (whammy drift correction,
// mirror of port/native/audio_math.h gh_whammy_correction).
// Run: node tools/test_audio_math.mjs   (exit 0 = pass)
import assert from 'node:assert/strict';
import { whammyCorrectionFactor } from '../port/web/audio_math.js';

// No drift -> unity.
assert.equal(whammyCorrectionFactor(0), 1);
// Proportional region: driftMs * 44.1 frames/ms * 0.002 = driftMs * 0.0882.
assert.ok(Math.abs(whammyCorrectionFactor(0.1) - (1 - 0.1 * 0.0882)) < 1e-12,
  `0.1ms ahead factor ${whammyCorrectionFactor(0.1)}`);
// Guitar ahead (drift > 0) -> factor < 1 (slow the guitar source).
assert.ok(whammyCorrectionFactor(10) < 1);
// Guitar behind -> factor > 1.
assert.ok(whammyCorrectionFactor(-10) > 1);
// Cap at +-2% for long-hold drifts.
assert.equal(whammyCorrectionFactor(200), 0.98);
assert.equal(whammyCorrectionFactor(-200), 1.02);
assert.equal(whammyCorrectionFactor(100000), 0.98);

// Feedback-loop simulation at frame rate: bend +2 semitones for
// 2 s (drift grows at ~12.2% of real time once ramped; simplified
// as constant 0.122 x 2000 ms here), then neutral with correction.
// Assert the drift decays below 2 ms and the rate offset never
// exceeds the 2% cap. (In the hosts, drifts >80 ms take the
// crossfade-resync path; this tests the gentle factor alone.)
{
  let drift = 0;
  const dt = 16; // ms per frame
  for (let t = 0; t < 2000; t += dt) drift += 0.12246 * dt; // bent, no correction
  assert.ok(drift > 200 && drift < 280, `drift after 2s bend ${drift} ms`);
  let maxOff = 0;
  for (let t = 0; t < 60000 && Math.abs(drift) > 2; t += dt) {
    const cmd = 1.0 * whammyCorrectionFactor(drift); // neutral whammy, tempo 1
    maxOff = Math.max(maxOff, Math.abs(cmd - 1));
    drift += (cmd - 1) * dt;
    assert.ok(cmd >= 0.98 && cmd <= 1.02, `correction within cap: ${cmd}`);
  }
  assert.ok(Math.abs(drift) <= 2, `drift decayed to ${drift} ms`);
  assert.ok(maxOff <= 0.0200001, `max offset ${maxOff}`);
  console.log(`ok whammy feedback decay: drift -> ${drift.toFixed(2)} ms, max offset ${(maxOff * 100).toFixed(2)}%`);
}

console.log('test_audio_math: all assertions passed');
