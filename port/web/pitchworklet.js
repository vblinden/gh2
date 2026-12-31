// Practice pitch-correct slice stretcher (AudioWorklet processor).
//
// Loaded by port/web/main.js via the pitch-correct practice path
// (goal-practicepitch). Mirrors the native host's slice engine
// (port/native/host.c) and the original mechanism: sound.dtb
// pitch_correct tuning (slice_frames=3, attack/release 5 ms,
// linear_*=FALSE) sets track pitch = 1/tempo (FUN_001224f0) while the
// game clock runs at the tempo, and the streams are re-sliced every
// slice_frames ticks (FUN_00121ce0) — tempo x pitch = 1.0 source rate
// with slice repeats/drops at each hop boundary, crossfaded over the
// attack/release envelope. The chart position (this.chartPos, source
// frames) advances at the tempo ratio, so loop/seek sync matches the
// varispeed path exactly; the main thread keeps its own position
// model (currentPlayMs) on the same tempo basis.
//
// Messages (port -> processor):
//   {type:'load', left, right, loopStart, loopEnd, start}  (samples,
//    Float32Arrays, transferred; starts playback at `start`)
//   {type:'seek', pos}                                    (samples)
//   {type:'params', speed, pitch, correct, hop, attackMs,
//    releaseMs, linearAttack, linearRelease}
//   {type:'stop'}
// `pitch` is the per-stem pitch multiplier beyond the correction
// (1 for the band stem, the whammy ratio for the guitar stem).
// With correct=false the processor falls back to plain varispeed
// (source rate = speed x pitch), matching the BufferSource path.
//
// The class is also loadable in Node for tools/test_pitchworklet.mjs
// (AudioWorkletProcessor/registerProcessor stubs + module.exports).

class GhPitchStretchProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.bufL = null;
    this.bufR = null;
    this.len = 0;
    this.loopStart = 0;
    this.loopEnd = 0;
    this.chartPos = 0;
    this.readPos = 0;
    this.fadeFrom = 0;
    this.fadeLeft = 0;
    this.fadeLen = 0;
    this.fadeLinear = false;
    this.sliceCountdown = 0;
    this.speed = 1;
    this.speedCur = 1;
    this.pitch = 1;
    this.pitchCur = 1;
    this.correct = true;
    this.hop = 551;
    this.attackMs = 5;
    this.releaseMs = 5;
    this.linearAttack = false;
    this.linearRelease = false;
    this.running = false;
    this.sr = (typeof sampleRate !== 'undefined' && sampleRate > 0) ? sampleRate : 44100;
    if (this.port) {
      this.port.onmessage = (e) => this.onMessage(e.data);
    }
  }

  seek(pos) {
    this.chartPos = pos;
    this.readPos = pos;
    this.fadeFrom = pos;
    this.fadeLeft = 0;
    this.sliceCountdown = this.hop;
  }

  onMessage(m) {
    if (!m || !m.type) return;
    if (m.type === 'load') {
      this.bufL = m.left;
      this.bufR = m.right;
      this.len = m.left ? m.left.length : 0;
      this.loopStart = m.loopStart | 0;
      this.loopEnd = m.loopEnd | 0;
      if (m.sr) this.sr = m.sr;
      this.seek(m.start | 0);
      this.running = true;
    } else if (m.type === 'seek') {
      this.seek(m.pos | 0);
      if (this.bufL) this.running = true; // resume after a stop
    } else if (m.type === 'loop') {
      // Section changed for the already-loaded song: update bounds
      // and re-anchor (avoids re-copying the buffers).
      this.loopStart = m.loopStart | 0;
      this.loopEnd = m.loopEnd | 0;
      this.seek(m.start | 0);
      if (this.bufL) this.running = true;
    } else if (m.type === 'params') {
      if (typeof m.speed === 'number') this.speed = Math.max(0.25, Math.min(1.5, m.speed));
      if (typeof m.pitch === 'number') this.pitch = Math.max(0.25, Math.min(2.5, m.pitch));
      if (typeof m.correct === 'boolean' && m.correct !== this.correct) {
        this.correct = m.correct;
        // Mode switch: re-anchor the read position to the chart so
        // varispeed and stretch hand over without a jump.
        this.seek(this.chartPos);
      }
      if (typeof m.hop === 'number' && m.hop >= 16) this.hop = Math.min(8192, m.hop | 0);
      if (typeof m.attackMs === 'number') this.attackMs = Math.max(0, Math.min(1000, m.attackMs));
      if (typeof m.releaseMs === 'number') this.releaseMs = Math.max(0, Math.min(1000, m.releaseMs));
      if (typeof m.linearAttack === 'boolean') this.linearAttack = m.linearAttack;
      if (typeof m.linearRelease === 'boolean') this.linearRelease = m.linearRelease;
    } else if (m.type === 'stop') {
      this.running = false;
    }
  }

  sampleAt(buf, pos) {
    if (!buf || pos < 0 || pos + 1 >= this.len) return 0;
    const p = Math.floor(pos);
    const f = pos - p;
    // Catmull-Rom cubic (neighbours clamped), matching the native
    // host's stem_at_f: far less HF loss/aliasing than linear when
    // resampling at non-unity rates (whammy bends, varispeed).
    const i0 = p > 0 ? p - 1 : p;
    const i2 = p + 2 < this.len ? p + 2 : p + 1;
    const p0 = buf[i0], p1 = buf[p], p2 = buf[p + 1], p3 = buf[i2];
    const f2 = f * f, f3 = f2 * f;
    return 0.5 * ((2 * p1) + (-p0 + p2) * f +
      (2 * p0 - 5 * p1 + 4 * p2 - p3) * f2 +
      (-p0 + 3 * p1 - 3 * p2 + p3) * f3);
  }

  // One per-sample envelope step (attack rising / release falling),
  // identical in shape to gh.ui_practice.pitch_envelope_step and the
  // native env_smooth_speed: exponential one-pole with tau =
  // attack/release ms, or constant-rate (full range per tau) linear.
  envStep(cur, target) {
    if (cur === target) return cur;
    const rising = target > cur;
    const tauMs = rising ? this.attackMs : this.releaseMs;
    const linear = rising ? this.linearAttack : this.linearRelease;
    if (tauMs <= 0.01) return target;
    const tauSamples = tauMs * this.sr / 1000;
    if (linear) {
      const maxDelta = 1 / tauSamples;
      const d = target - cur;
      if (d > maxDelta) return cur + maxDelta;
      if (d < -maxDelta) return cur - maxDelta;
      return target;
    }
    const alpha = 1 / (tauSamples + 1);
    return cur + (target - cur) * alpha;
  }

  sliceBoundary() {
    const attackSide = this.speed < 1;
    const tauMs = attackSide ? this.attackMs : this.releaseMs;
    let flen = Math.round(tauMs * this.sr / 1000);
    if (flen < 16) flen = 16;
    if (flen > this.hop) flen = this.hop;
    this.fadeFrom = this.readPos;
    this.readPos = this.chartPos;
    this.fadeLen = flen;
    this.fadeLeft = flen;
    this.fadeLinear = attackSide ? this.linearAttack : this.linearRelease;
  }

  process(inputs, outputs) {
    const out = outputs[0];
    const outL = out[0];
    const outR = out.length > 1 ? out[1] : null;
    const n = outL.length;
    if (!this.running || !this.bufL) {
      for (let i = 0; i < n; i++) { outL[i] = 0; if (outR) outR[i] = 0; }
      return true;
    }
    for (let i = 0; i < n; i++) {
      this.speedCur = this.envStep(this.speedCur, this.speed);
      this.pitchCur = this.envStep(this.pitchCur, this.pitch);
      const stretch = this.correct && (this.speedCur < 0.9995 || this.speedCur > 1.0005);
      if (!stretch) {
        const rate = this.speedCur * this.pitchCur;
        outL[i] = this.sampleAt(this.bufL, this.readPos);
        if (outR) outR[i] = this.sampleAt(this.bufR, this.readPos);
        this.readPos += rate;
        this.chartPos += this.speedCur;
      } else {
        if (--this.sliceCountdown <= 0) {
          this.sliceBoundary();
          this.sliceCountdown = this.hop;
        }
        // Source rate tempo x (1/tempo) x pitch = pitch (band: 1.0).
        const rate = this.pitchCur;
        if (this.fadeLeft > 0 && this.fadeLen > 0) {
          const p = 1 - this.fadeLeft / this.fadeLen;
          let w;
          if (this.fadeLinear) {
            w = p;
          } else {
            w = (1 - Math.exp(-4 * p)) / (1 - Math.exp(-4));
          }
          const aL = this.sampleAt(this.bufL, this.fadeFrom);
          const bL = this.sampleAt(this.bufL, this.readPos);
          outL[i] = aL * (1 - w) + bL * w;
          if (outR) {
            const aR = this.sampleAt(this.bufR, this.fadeFrom);
            const bR = this.sampleAt(this.bufR, this.readPos);
            outR[i] = aR * (1 - w) + bR * w;
          }
          this.fadeFrom += rate;
          this.readPos += rate;
          this.fadeLeft--;
        } else {
          outL[i] = this.sampleAt(this.bufL, this.readPos);
          if (outR) outR[i] = this.sampleAt(this.bufR, this.readPos);
          this.readPos += rate;
        }
        this.chartPos += this.speedCur;
      }
      if (this.loopEnd > this.loopStart && this.chartPos >= this.loopEnd) {
        this.chartPos = this.loopStart + (this.chartPos - this.loopEnd);
        if (stretch) {
          // Crossfade the wrap over ~5 ms (the stretch branch's
          // fade machinery) instead of hard-jumping readPos: the
          // section boundary is arbitrary music, and the click was
          // audible in pitch-correct practice loops. The fade
          // continues from the pre-wrap read position.
          this.fadeFrom = this.readPos;
          this.fadeLen = Math.min(256, this.hop);
          this.fadeLeft = this.fadeLen;
          this.fadeLinear = this.linearAttack;
        } else {
          this.fadeLeft = 0;
        }
        this.readPos = this.chartPos;
        this.sliceCountdown = this.hop;
      }
    }
    return true;
  }
}

if (typeof registerProcessor !== 'undefined') {
  registerProcessor('gh-pitch-stretch', GhPitchStretchProcessor);
}
if (typeof module !== 'undefined' && module.exports) {
  module.exports = { GhPitchStretchProcessor };
}
