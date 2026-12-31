#!/usr/bin/env node
// Node test for port/web/pitchworklet.js (goal-practicepitch).
//
// Stubs AudioWorkletProcessor/registerProcessor, loads the processor
// module, feeds a pure sine through the slice stretcher at 60%
// tempo with pitch correction on, and asserts:
//   - the chart position advances at the tempo ratio (60% of output)
//   - the output pitch is preserved (zero-crossing rate ~ input),
//     unlike varispeed fallback mode which drops it to 60%
//   - loop wrap re-anchors to the loop start
//   - envStep smoothing is monotonic without overshoot
// Run: node tools/test_pitchworklet.mjs   (exit 0 = pass)
import { createRequire } from 'node:module';
import assert from 'node:assert/strict';

globalThis.AudioWorkletProcessor = class {
  constructor() { this.port = { onmessage: null, postMessage() {} }; }
};
globalThis.sampleRate = 44100;
const require = createRequire(import.meta.url);
const { GhPitchStretchProcessor } = require(new URL('../port/web/pitchworklet.js', import.meta.url).pathname);

function makeProcessor({ correct = true, speed = 0.6, pitch = 1, freq = 440, seconds = 4, loop = null }) {
  const sr = 44100;
  const len = Math.floor(sr * seconds);
  const L = new Float32Array(len);
  const R = new Float32Array(len);
  for (let i = 0; i < len; i++) {
    const v = Math.sin(2 * Math.PI * freq * i / sr);
    L[i] = v; R[i] = v;
  }
  const p = new GhPitchStretchProcessor();
  p.onMessage({
    type: 'load', left: L, right: R,
    loopStart: loop ? Math.floor(loop[0] * sr) : 0,
    loopEnd: loop ? Math.floor(loop[1] * sr) : 0,
    start: loop ? Math.floor(loop[0] * sr) : 0,
    sr,
  });
  p.onMessage({
    type: 'params', speed, pitch, correct,
    hop: 551, attackMs: 5, releaseMs: 5, linearAttack: false, linearRelease: false,
  });
  // Fast-forward the envelope smoothing to steady state.
  p.speedCur = speed;
  p.pitchCur = pitch;
  return { p, sr, len };
}

function run(p, frames) {
  const outL = [];
  const chunk = 128;
  let remaining = frames;
  while (remaining > 0) {
    const n = Math.min(chunk, remaining);
    const oL = new Float32Array(128);
    const oR = new Float32Array(128);
    p.process([], [[oL, oR]]);
    for (let i = 0; i < n; i++) outL.push(oL[i]);
    remaining -= n;
  }
  return outL;
}

function zeroCrossingFreq(samples, sr) {
  let crossings = 0;
  // Skip the first 0.25 s (slice-transient settle).
  const start = Math.floor(sr * 0.25);
  for (let i = start + 1; i < samples.length; i++) {
    if ((samples[i - 1] < 0 && samples[i] >= 0)) crossings++;
  }
  const secs = (samples.length - start) / sr;
  return crossings / secs;
}

// 1) Pitch-correct at 60%: chart advances ~60%, pitch preserved.
{
  const { p, sr } = makeProcessor({ correct: true, speed: 0.6 });
  const frames = sr; // 1 s of output
  const out = run(p, frames);
  const ratio = p.chartPos / frames;
  assert.ok(Math.abs(ratio - 0.6) < 0.02, `chart advance ratio ${ratio} != ~0.6`);
  const f = zeroCrossingFreq(out, sr);
  assert.ok(Math.abs(f - 440) < 25, `pitch-correct freq ${f} != ~440`);
  console.log(`ok pitch-correct 60%: chart ratio ${ratio.toFixed(3)}, freq ${f.toFixed(1)} Hz`);
}

// 2) Varispeed fallback (correct=false): pitch drops to 60%.
{
  const { p, sr } = makeProcessor({ correct: false, speed: 0.6 });
  const out = run(p, sr);
  const f = zeroCrossingFreq(out, sr);
  assert.ok(Math.abs(f - 440 * 0.6) < 20, `varispeed freq ${f} != ~264`);
  console.log(`ok varispeed 60% fallback: freq ${f.toFixed(1)} Hz`);
}

// 3) Loop wrap: chartPos stays inside [loopStart, loopEnd).
{
  const { p, sr } = makeProcessor({ correct: true, speed: 0.6, loop: [1.0, 2.0] });
  run(p, sr * 3);
  const lo = Math.floor(1.0 * sr), hi = Math.floor(2.0 * sr);
  assert.ok(p.chartPos >= lo - 1 && p.chartPos < hi + sr * 0.01, `loop chartPos ${p.chartPos} outside [${lo}, ${hi})`);
  console.log(`ok loop wrap: chartPos ${Math.round(p.chartPos)} in [${lo}, ${hi})`);
}

// 4) Whammy pitch on guitar stem: pitch=1.12246 at tempo 0.6 correct
//    -> output freq bent +2 semitones, chart still at 60%.
{
  const { p, sr } = makeProcessor({ correct: true, speed: 0.6, pitch: Math.pow(2, 2 / 12) });
  const frames = sr;
  const out = run(p, frames);
  const f = zeroCrossingFreq(out, sr);
  const expect = 440 * Math.pow(2, 2 / 12);
  assert.ok(Math.abs(f - expect) < 30, `whammy freq ${f} != ~${expect.toFixed(1)}`);
  assert.ok(Math.abs(p.chartPos / frames - 0.6) < 0.02, 'chart ratio with whammy');
  console.log(`ok whammy bend in stretch: freq ${f.toFixed(1)} Hz (expect ${expect.toFixed(1)})`);
}

// 5) Envelope step: monotonic, no overshoot, settles.
{
  const p = new GhPitchStretchProcessor();
  p.attackMs = 50; p.releaseMs = 50; p.linearAttack = false; p.linearRelease = false; p.sr = 44100;
  let cur = 1.0;
  let prev = cur;
  for (let i = 0; i < 44100; i++) {
    cur = p.envStep(cur, 1.6667);
    assert.ok(cur >= prev - 1e-12, 'envelope monotonic rising');
    assert.ok(cur <= 1.6667, 'envelope no overshoot');
    prev = cur;
  }
  assert.ok(Math.abs(cur - 1.6667) < 0.001, `envelope settles: ${cur}`);
  // Linear: constant rate, reaches target in finite steps.
  p.linearAttack = true;
  cur = 1.0;
  for (let i = 0; i < 44100 && cur < 1.6667; i++) cur = p.envStep(cur, 1.6667);
  assert.equal(cur, 1.6667);
  console.log('ok envelope step (exponential settle + linear reach)');
}

// 6) Loop-message bound change + stop/seek resume (web section switch).
{
  const { p, sr } = makeProcessor({ correct: true, speed: 0.6, loop: [1.0, 2.0] });
  run(p, sr / 2);
  p.onMessage({ type: 'loop', loopStart: Math.floor(2.0 * sr), loopEnd: Math.floor(3.0 * sr), start: Math.floor(2.0 * sr) });
  assert.equal(p.loopStart, Math.floor(2.0 * sr));
  assert.equal(p.loopEnd, Math.floor(3.0 * sr));
  assert.equal(p.chartPos, Math.floor(2.0 * sr));
  p.onMessage({ type: 'stop' });
  assert.equal(p.running, false);
  const silent = run(p, 256);
  assert.ok(silent.every(v => v === 0), 'stopped processor outputs silence');
  p.onMessage({ type: 'seek', pos: Math.floor(2.0 * sr) });
  assert.equal(p.running, true);
  const loud = run(p, 256);
  assert.ok(loud.some(v => v !== 0), 'seek resumes output');
  console.log('ok loop message + stop/seek resume');
}

// 7) Cubic interpolation in sampleAt: a fractional-position read of
// a 3 kHz sine tracks the analytic value far closer than linear.
{
  const p = new GhPitchStretchProcessor();
  const sr = 44100, freq = 3000;
  const len = sr;
  const buf = new Float32Array(len);
  for (let i = 0; i < len; i++) buf[i] = Math.sin(2 * Math.PI * freq * i / sr);
  p.len = len;
  let errCubic = 0, errLinear = 0, n = 0;
  for (let pos = 100.37; pos < 2000; pos += 7.77) {
    const exact = Math.sin(2 * Math.PI * freq * pos / sr);
    const c = p.sampleAt(buf, pos);
    const pp = Math.floor(pos), fr = pos - pp;
    const lin = buf[pp] + (buf[pp + 1] - buf[pp]) * fr;
    errCubic += Math.abs(c - exact);
    errLinear += Math.abs(lin - exact);
    n++;
  }
  errCubic /= n; errLinear /= n;
  assert.ok(errCubic < errLinear * 0.5, `cubic MAE ${errCubic} not << linear ${errLinear}`);
  console.log(`ok cubic sampleAt: MAE ${errCubic.toFixed(5)} vs linear ${errLinear.toFixed(5)}`);
}

// 8) Loop wrap in stretch mode crossfades (no hard jump): run a
// section loop whose content is discontinuous at the boundary and
// assert the largest sample-to-sample step near the wrap is well
// below the step a hard jump would produce (the raw discontinuity).
{
  const sr = 44100;
  const len = sr * 3;
  const L = new Float32Array(len), R = new Float32Array(len);
  for (let i = 0; i < len; i++) { const v = Math.sin(2 * Math.PI * 200 * i / sr) * 0.3; L[i] = v; R[i] = v; }
  // Ramp the loop tail to +0.8 and the loop head from -0.8 (smooth
  // inside the loop, discontinuous only across the wrap: a hard
  // jump would step by ~1.6 between samples there).
  const ramp = Math.floor(sr * 0.05);
  const loS = Math.floor(1.0 * sr), hiS = Math.floor(2.0 * sr);
  for (let i = 0; i < ramp; i++) {
    const t0 = i / ramp, t1 = 1 - i / ramp;
    L[loS + i] = -0.8 * t1 + L[loS + i] * t0;
    L[hiS - ramp + i] = L[hiS - ramp + i] * t1 + 0.8 * t0;
    R[loS + i] = L[loS + i]; R[hiS - ramp + i] = L[hiS - ramp + i];
  }
  // The stretch read position briefly overshoots the source
  // loop-end before the chart clock wraps; keep the post-loop
  // material continuous with the tail so the only discontinuity
  // in the buffer is across the wrap itself.
  for (let i = 0; i < 2000; i++) {
    const t = i / 2000;
    L[hiS + i] = 0.8 * (1 - t) + Math.sin(2 * Math.PI * 200 * (hiS + i) / sr) * 0.3 * t;
    R[hiS + i] = L[hiS + i];
  }
  const p = new GhPitchStretchProcessor();
  p.onMessage({
    type: 'load', left: L, right: R,
    loopStart: Math.floor(1.0 * sr), loopEnd: Math.floor(2.0 * sr),
    start: Math.floor(1.0 * sr), sr,
  });
  p.onMessage({
    type: 'params', speed: 0.6, pitch: 1, correct: true,
    hop: 551, attackMs: 5, releaseMs: 5, linearAttack: false, linearRelease: false,
  });
  p.speedCur = 0.6; p.pitchCur = 1;
  const out = run(p, Math.ceil(sr * 2.5));
  let maxStep = 0;
  for (let i = 1; i < out.length; i++) maxStep = Math.max(maxStep, Math.abs(out[i] - out[i - 1]));
  assert.ok(maxStep < 0.4, `loop wrap max step ${maxStep} (hard jump would be ~1.6)`);
  console.log(`ok loop wrap crossfade: max step ${maxStep.toFixed(3)}`);
}

console.log('test_pitchworklet: all assertions passed');
