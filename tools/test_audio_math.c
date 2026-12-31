// Standalone test for port/native/audio_math.h (soft limiter +
// whammy drift correction + gain alpha). No SDL needed:
//   clang -O2 -Wall -o /tmp/test_audio_math tools/test_audio_math.c -lm
//   /tmp/test_audio_math
#include <stdio.h>
#include <stdlib.h>
#include <math.h>
#include "../port/native/audio_math.h"

static int failures = 0;
#define CHECK(cond, ...) do { \
    if (!(cond)) { fprintf(stderr, "FAIL %s:%d: ", __FILE__, __LINE__); fprintf(stderr, __VA_ARGS__); fprintf(stderr, "\n"); failures++; } \
} while (0)

int main(void) {
    // --- soft limiter: identity below the knee ---
    CHECK(gh_soft_clip16(0.0) == 0, "zero");
    CHECK(gh_soft_clip16(10000.0) == 10000, "below knee identity positive");
    CHECK(gh_soft_clip16(-20000.0) == -20000, "below knee identity negative");
    CHECK(gh_soft_clip16(GH_SOFT_KNEE) == (int32_t)GH_SOFT_KNEE, "at knee identity");
    // --- above the knee: monotonic, bounded, smooth ---
    int32_t prev = gh_soft_clip16(GH_SOFT_KNEE);
    for (double x = GH_SOFT_KNEE + 1.0; x <= 400000.0; x *= 1.3) {
        int32_t y = gh_soft_clip16(x);
        CHECK(y >= prev, "monotonic at %g: %d < %d", x, y, prev);
        CHECK(y <= 32767, "bounded at %g: %d", x, y);
        CHECK(gh_soft_clip16(-x) == -y, "odd symmetry at %g", x);
        prev = y;
    }
    // Full-scale input is shaved but not squared; extreme input
    // saturates near FS without exceeding it.
    CHECK(gh_soft_clip16(32767.0) < 32767 && gh_soft_clip16(32767.0) > 30000,
          "FS input softened: %d", gh_soft_clip16(32767.0));
    CHECK(gh_soft_clip16(40000.0) > gh_soft_clip16(34000.0), "still rising past FS");
    CHECK(gh_soft_clip16(1e9) <= 32767 && gh_soft_clip16(1e9) > 32700, "saturates near FS");
    CHECK(gh_soft_clip16(-1e9) >= -32768 && gh_soft_clip16(-1e9) < -32700, "negative saturation");

    // --- whammy correction: proportional, capped, signed ---
    CHECK(gh_whammy_correction(0.0, 1.0, 1.0) == 0.0, "no drift no correction");
    double small = gh_whammy_correction(5.0, 1.0, 1.0); // 5 frames: proportional region
    CHECK(small > 0.0 && small < GH_WH_MAX_OFFSET, "small drift proportional: %g", small);
    CHECK(fabs(small - 5.0 * GH_WH_DRIFT_PER_FRAME) < 1e-12, "small drift exact: %g", small);
    CHECK(gh_whammy_correction(-5.0, 1.0, 1.0) == -small, "sign flips with drift");
    // Large drift (a long whammy hold): capped at +-2% -- NOT the
    // old 0.25 (25%) pitch sag. (Drifts >80 ms take the hosts'
    // crossfade-resync path instead; this bounds the gentle path.)
    CHECK(gh_whammy_correction(20000.0, 1.0, 1.0) == GH_WH_MAX_OFFSET, "cap positive");
    CHECK(gh_whammy_correction(-20000.0, 1.0, 1.0) == -GH_WH_MAX_OFFSET, "cap negative");
    // Scales with tempo and device rate.
    CHECK(fabs(gh_whammy_correction(5.0, 0.5, 1.0) - small * 0.5) < 1e-12, "tempo scale");
    CHECK(fabs(gh_whammy_correction(5.0, 1.0, 44100.0 / 48000.0) - small * (44100.0 / 48000.0)) < 1e-12, "rate scale");
    // A typical post-bend drift (200 ms) decays without ever
    // exceeding a 2% rate offset, and reaches <1 ms.
    // Simulate directly: guitar_pos ahead by D0; each sample the
    // correction moves it toward the band by gh_whammy_correction(band-guitar).
    double ahead = 200.0 * 44.1;
    double maxc = 0.0;
    for (int i = 0; i < 44100 * 30 && ahead > 0.5; i++) {
        double c = gh_whammy_correction(-ahead, 1.0, 1.0);
        if (c < 0) { if (-c > maxc) maxc = -c; }
        CHECK(c <= 0.0, "correction slows an ahead guitar");
        ahead += c;
    }
    CHECK(ahead < 44.1, "drift decays below 1 ms within 30 s: %g frames", ahead);
    CHECK(maxc <= GH_WH_MAX_OFFSET + 1e-12, "max rate offset capped: %g", maxc);

    // --- gain alpha: 12 ms halflife at 44100 ~ old GAIN_ALPHA ---
    float a44 = gh_gain_alpha(44100, 12.0);
    CHECK(a44 > 0.0012f && a44 < 0.0014f, "12 ms halflife alpha at 44100: %f", a44);
    float a48 = gh_gain_alpha(48000, 12.0);
    CHECK(a48 < a44 && a48 > a44 * 0.85f, "alpha scales with device rate: %f vs %f", a48, a44);
    CHECK(gh_gain_alpha(0, 12.0) == 1.0f, "bad sr -> immediate");

    if (failures) { fprintf(stderr, "test_audio_math: %d failures\n", failures); return 1; }
    printf("test_audio_math: all assertions passed "
           "(soft clip FS->%d, whammy cap %.4f, drift 200ms->%.1f frames, alpha44=%.5f)\n",
           gh_soft_clip16(32767.0), GH_WH_MAX_OFFSET, ahead, a44);
    return 0;
}
