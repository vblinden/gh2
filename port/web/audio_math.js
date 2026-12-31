// Pure audio math for the web host (no DOM/WebAudio), mirrored by
// the native host in port/native/audio_math.h and tested by
// tools/test_audio_math.mjs (native: tools/test_audio_math.c).

// Whammy drift correction: only the guitar stem bends (varispeed
// rate = tempo x whammy on web, pitch = whammy in the pitch-correct
// worklet), so every whammy hold leaves the guitar read position
// ahead of the band/chart position by the integrated bend. When the
// bend is neutral, scale the guitar rate by this factor to ease the
// drift back: proportional to the drift (ms) with a hard cap of
// +-2% (~34 cents, masked under the band). Drifts above the hosts'
// 80 ms jump threshold take a faster path instead (a 25 ms
// crossfade-resync of the guitar source in main.js), so this gentle
// factor only handles small remainders. driftMs > 0 means the
// guitar is AHEAD of the band.
// Native mirror: gh_whammy_correction (per-source-sample offset
// 0.002/frame capped at 0.02 == driftMs * 0.0882 capped likewise).
export function whammyCorrectionFactor(driftMs) {
  let c = driftMs * 0.0882;
  if (c > 0.02) c = 0.02;
  if (c < -0.02) c = -0.02;
  return 1 - c;
}
