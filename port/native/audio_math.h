// Pure audio helpers shared by the native host-mixer math (no SDL, no
// allocation) so they can be unit-tested standalone: see
// tools/test_audio_math.c. The web mirror of the whammy correction
// lives in port/web/audio_math.js (same constants, tested by
// tools/test_audio_math.mjs).
#ifndef GH_AUDIO_MATH_H
#define GH_AUDIO_MATH_H

#include <math.h>
#include <stdint.h>

// ---- whammy drift correction --------------------------------------------
// Only the guitar stem bends, so every whammy hold leaves its read
// position ahead of the band (chart) position by the integrated bend.
// When the bend is neutral the guitar position eases back toward the
// band position. The correction is a per-source-sample advance
// offset: proportional to the drift (source frames) with a hard cap,
// so the rate offset never exceeds +-2% (~34 cents, masked under the
// band) no matter how long the hold was. Drifts above the hosts'
// 80 ms jump threshold take a faster path instead (a 25 ms
// crossfade-resync of the guitar position, in host.c/main.js), so
// this gentle path only ever handles small remainders. (The previous
// cap of 0.25 samples/sample was a +-25% rate offset -- a long,
// obvious pitch sag after every whammy release -- and the web host
// had no correction at all, leaving the guitar permanently ahead.)
#define GH_WH_DRIFT_PER_FRAME 0.002
#define GH_WH_MAX_OFFSET 0.02

// Per-output-sample correction (source frames to add to the guitar
// advance) for a drift of `band_frames - guitar_frames` at `speed`
// (tempo ratio) with the output device running `rate_scale` source
// frames per output sample (44100/out_sr).
static inline double gh_whammy_correction(double drift_frames, double speed, double rate_scale) {
    double c = drift_frames * GH_WH_DRIFT_PER_FRAME;
    if (c > GH_WH_MAX_OFFSET) c = GH_WH_MAX_OFFSET;
    if (c < -GH_WH_MAX_OFFSET) c = -GH_WH_MAX_OFFSET;
    return c * speed * rate_scale;
}

// ---- final-stage soft limiter -------------------------------------------
// The stem sum (band+guitar at unity bus gains, each stem peak-scaled
// individually by vgs2wav) peaks ~1.2-1.34 FS on loud songs, and SFX
// add on top, so the raw mix regularly exceeded int16 range and hard-
// clipped. Below the knee the mix is bit-identical; above it a tanh
// curve bends smoothly toward full scale (never exceeding it), so
// only rare transient peaks are shaved audibly-free instead of
// squared off. Input/output are int16 sample units.
#define GH_SOFT_KNEE 27852.0 // ~0.85 FS

static inline int32_t gh_soft_clip16(double x) {
    double ax = x < 0.0 ? -x : x;
    double y;
    if (ax <= GH_SOFT_KNEE) {
        y = ax;
    } else {
        double span = 32767.0 - GH_SOFT_KNEE;
        y = GH_SOFT_KNEE + span * tanh((ax - GH_SOFT_KNEE) / span);
    }
    int32_t v = (int32_t)(x < 0.0 ? -y : y);
    if (v > 32767) v = 32767;
    if (v < -32768) v = -32768;
    return v;
}

// Per-sample one-pole alpha for a gain halflife at `sr` Hz (matches
// the Blood-side smoothing shape at the device rate).
static inline float gh_gain_alpha(int sr, double halflife_ms) {
    if (sr <= 0 || halflife_ms <= 0.0) return 1.0f;
    double tau_samples = halflife_ms * (double)sr / 1000.0 / 0.6931471805599453;
    return (float)(1.0 / (tau_samples + 1.0));
}

#endif // GH_AUDIO_MATH_H
