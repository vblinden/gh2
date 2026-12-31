#define SDL_MAIN_HANDLED
#include <SDL.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include "audio_math.h"

#define STB_VORBIS_HEADER_ONLY
#include "stb_vorbis.c"
void gh_audio_stop(void);
static void load_stop(void);

#define SCR_W 960
#define SCR_H 540
#define AUDIO_SR 44100
// Source stems/SFX are decoded at AUDIO_SR; the output device may run
// at a different rate (open_audio allows a frequency change instead
// of failing on 48 kHz-only hardware). g_out_sr is the device rate
// and g_rate_scale = AUDIO_SR/g_out_sr source frames per output
// sample: every per-output-sample advance in the callback scales by
// it, while ms<->frame conversions at play/seek time stay in source
// frames. At 44100 (dummy driver and most hardware) it is exactly 1.
static int g_out_sr = AUDIO_SR;
static double g_rate_scale = 1.0;
// Per-sample gain-smoothing alpha at the device rate (12 ms halflife,
// matching the Blood-side guitar smoothing and the web host's 15 ms
// setTargetAtTime tau); recomputed in open_audio.
static float g_gain_alpha = 0.00131f; // 12 ms halflife at 44100; set from g_out_sr in open_audio

static SDL_Window *g_win = NULL;
static SDL_Renderer *g_ren = NULL;
static SDL_Texture *g_tex = NULL;
static SDL_AudioDeviceID g_audio_dev = 0;
static int g_inited = 0;

// Song stems by role (G2-audio four-layer playback): 0 drums (or
// the legacy band stem in two-stem mode), 1 guitar (the performer
// core-1 stem), 2 bass, 3 rhythm. Absent layers are NULL and skipped;
// the roles partition the disc channels (tools/build_audio.py
// --layers), so layers sum to the two-stem mix. Gain/rate law per
// role mirrors gh.audio_events.stem_gain_milli/stem_source_rate_milli:
// guitar rides g_guitar_gain + the whammy bend, the rest ride
// g_band_gain at the shared chart clock g_pos.
#define STEM_COUNT 4
#define STEM_GUITAR_ROLE 1
static int16_t *g_stems[STEM_COUNT] = { NULL, NULL, NULL, NULL };
static uint64_t g_frames = 0;
// Preview->preview crossfade (sound.dtb song_select fade_rate 1.0):
// when a load happens while a looped preview is playing, the outgoing
// stem set moves into this slot and keeps rendering (full speed, no
// slice stretch — preview is varispeed-free and whammy-neutral) while
// its envelope falls and the incoming set's g_fade_in_env rises over
// the same span. Buffers are freed under the device lock on the next
// load/stop/shutdown, never in the callback.
typedef struct {
    int16_t *buf[STEM_COUNT];
    uint64_t frames;
    double pos;
    double loop_start, loop_end;
    int loop;
    float band_gain, guitar_gain;
    float env, env_step;
    int active;
} FadeSlot;
static FadeSlot g_fade;
static float g_fade_in_env = 1.0f;
static float g_fade_in_step = 0.0f;
static double g_pos = 0.0;
static double g_wait = 0.0; // source frames of silence before the music (song intro)
// Whammy pitch bend (audio-engine): the band stem read position (g_pos)
// is the song clock and never bends, so gh_audio_pos_ms() stays exact.
// The guitar stem has its own read position advanced by the smoothed
// playback ratio each frame (varispeed resampling, linear interp), so
// only the lead stem bends. When the bend is neutral the guitar position
// eases back toward the band position (capped +-2% rate offset, see
// gh_whammy_correction in audio_math.h) to erase the drift a bend
// leaves behind instead of snapping (web host mirrors this).
static double g_guitar_pos = 0.0;
// Guitar-position resync crossfade (varispeed path only): when a
// whammy hold left the guitar >80 ms ahead of the band and the bend
// is neutral, the guitar position snaps to the band position while
// this fade blends the old stream out over 25 ms -- far less
// audible than either the offset itself or a 2%-rate-offset ease
// over many seconds. Reset by slice_reset_all (play/seek/load/loop).
static double g_guitar_fade_from = 0.0;
static int g_guitar_fade_left = 0;
static int g_guitar_fade_len = 0;
static volatile float g_pitch = 1.0f;
static float g_pitch_cur = 1.0f;
// Practice-mode varispeed (feat-practice-audio): both stems advance by
// this ratio (gh_stat 95/100 while phase 2/3 is a MODE_PRACTICE run,
// 1.0 otherwise; see main.c). The band position stays the chart clock
// (g_pos is in source frames), so gh_audio_pos_ms() still reports chart
// time. The guitar stem advances by speed*pitch (practice tempo times
// whammy bend). g_speed_cur ramps toward g_speed per sample with
// SPEED_ALPHA (~57 ms tau at 44100 Hz): positions are continuous, so a
// speed change made mid-song (in-play arrows, practice pause) sweeps
// the tempo gradually instead of clicking. Play/load snap the current
// ratio to the target, since playback is restarting there anyway.
static volatile float g_speed = 1.0f;
static float g_speed_cur = 1.0f;
// Lose slow-music (game.dtb game_lost -> slow_music over
// LOSE_MUSIC_SLOW_SEC 2 s): stem varispeed decays toward 0 (pitch
// sagging with tempo) instead of the host hard-stopping on the
// results transition. g_slow_gain fades the stems out over the
// last part so the halt itself does not click. Set by main.c via
// gh_audio_slow_stop when a fail cue (SFX 12) is queued at the
// phase-4 transition; cleared by play/stop/load.
static volatile int g_slow_stop = 0;
static float g_slow_gain = 1.0f;
static float g_slow_decay = 0.9999622f; // per-sample speed factor, tau 0.6 s at 44100; set in open_audio
#define SPEED_ALPHA 0.0004f
static float g_speed_alpha = SPEED_ALPHA; // recomputed per device rate in open_audio
// Practice pitch-correct state (goal-practicepitch; setters near the
// bottom of this file, gh_audio_set_practice_pitch_correct).
static volatile int g_pitch_correct = 0;
static volatile float g_env_attack_ms = 5.0f;
static volatile float g_env_release_ms = 5.0f;
static volatile int g_env_linear_attack = 0;
static volatile int g_env_linear_release = 0;
static volatile int g_slice_hop = 551;
static volatile int g_mono = 0;
static int g_playing = 0;
static int g_loop = 0;
static double g_loop_start = 0.0, g_loop_end = 0.0;
// Gain targets are written from the main thread each frame; the audio
// callback ramps the *_cur values toward them per sample (12 ms halflife,
// matching the Blood-side guitar smoothing and the web host's 15 ms
// setTargetAtTime tau) so duck/option changes do not click.
static volatile float g_guitar_gain = 1.0f;
static volatile float g_band_gain = 1.0f;
static volatile float g_volume = 0.85f;
static float g_guitar_cur = 1.0f;
static float g_band_cur = 1.0f;
static float g_volume_cur = 0.85f;
static volatile float g_sfx_gain = 1.0f;
static float g_sfx_cur = 1.0f;
// (GAIN_ALPHA is g_gain_alpha above, recomputed per device rate.)

// ---- SFX one-shots/loops (audio-engine) ----------------------------------
// Short OGGs decoded on demand (stb_vorbis, resampled to AUDIO_SR at load)
// into a small cache keyed by event name, then mixed from the audio
// callback as up to SFX_MAX_VOICES voices next to the two song stems.
// Missing files are cached as failed (warned once) and stay silent, so a
// build without data/sfx/ still runs. All cache/voice mutation happens
// under SDL_LockAudioDevice; cache entries are only appended (never
// freed) while the device runs, so the callback can read them lock-free.
#define SFX_MAX_FILES 640 // fixed real-SFX names (incl. g3 sp_awarded/sp_gemhit/meter_slide) + panel loops + per-venue crowd/encore streams + venue-bank reactions/big-notes/win/claps (48) + tutorial VO (125); worst-case distinct requestable names ~420, headroom over the old 512
#define SFX_MAX_VOICES 16
typedef struct { char name[64]; int16_t *pcm; uint64_t frames; int failed; } SfxFile;
// env/fade: loop voices may fade in over fade_ms (synth.dtb fade_rate
// 1.0 = 1 s) and fade out over the same span on stop instead of
// clicking off; env_step is the per-sample envelope increment.
// loop_start/loop_end are frame bounds (loop_end 0 = file end); the
// callback crossfades LOOPS_XFADE samples across the loop boundary.
// pan is -1..1 constant-power (sfx_pan_centi/100; 0 = centre).
typedef struct {
    int file_idx; double pos; float gain; float gain_cur; float pan; int loop; int active;
    float env; float env_step; int fade_out;
    double loop_start; double loop_end;
    uint32_t seq; // start order, for voice stealing when all slots are busy
} SfxVoice;
static uint32_t g_sfx_seq = 0;
#define LOOPS_XFADE 256.0 // ~5.8 ms seamless-loop crossfade
static SfxFile g_sfx_files[SFX_MAX_FILES];
static int g_sfx_files_n = 0;
static SfxVoice g_sfx_voices[SFX_MAX_VOICES];

static uint32_t g_prev_keys = 0;
static uint32_t g_repeat_edges = 0;
static int g_prev_mouse = 0;
static SDL_Scancode g_sc_a = SDL_SCANCODE_A, g_sc_s = SDL_SCANCODE_S, g_sc_d = SDL_SCANCODE_D;
static SDL_Scancode g_sc_f = SDL_SCANCODE_F, g_sc_g = SDL_SCANCODE_G, g_sc_j = SDL_SCANCODE_J;

static void init_keymap(void) {
    int fa = 0, fs = 0, fd = 0, ff = 0, fg = 0, fj = 0;
    for (int sc = 0; sc < SDL_NUM_SCANCODES; sc++) {
        SDL_Keycode k = SDL_GetKeyFromScancode((SDL_Scancode)sc);
        if (k == SDLK_a && !fa) { g_sc_a = (SDL_Scancode)sc; fa = 1; }
        else if (k == SDLK_s && !fs) { g_sc_s = (SDL_Scancode)sc; fs = 1; }
        else if (k == SDLK_d && !fd) { g_sc_d = (SDL_Scancode)sc; fd = 1; }
        else if (k == SDLK_f && !ff) { g_sc_f = (SDL_Scancode)sc; ff = 1; }
        else if (k == SDLK_g && !fg) { g_sc_g = (SDL_Scancode)sc; fg = 1; }
        else if (k == SDLK_j && !fj) { g_sc_j = (SDL_Scancode)sc; fj = 1; }
    }
}
static int g_mouse_x = 0, g_mouse_y = 0;

// ---- SDL game controllers (players 1 + 2) ---------------------------------
// Standard-mapping pads: slot 0 = player 1, slot 1 = player 2 (opened
// by controller index; hot-plug handled by re-opening detached slots).
// Mapping (same in the web host): A/B/X/Y/LB = frets 0..4, RB = strum,
// START or right-stick click = star power, LT axis (or left-stick
// click) = whammy, d-pad = menu/select navigation.  Output uses the
// host mask layout (frets held 0..4 + edges 8..12, strum held 5 +
// edge 13, star edge 22, whammy held 27, nav edges 16..19).
static SDL_GameController *g_pads[2] = { NULL, NULL };
static uint32_t g_pad_prev[2] = { 0, 0 };

static void pads_refresh(void) {
    if (!g_inited && !g_win) return;
    SDL_GameControllerUpdate();
    for (int slot = 0; slot < 2; slot++) {
        if (g_pads[slot] && !SDL_GameControllerGetAttached(g_pads[slot])) {
            SDL_GameControllerClose(g_pads[slot]);
            g_pads[slot] = NULL;
            g_pad_prev[slot] = 0;
        }
        if (!g_pads[slot] && slot < SDL_NumJoysticks()) {
            if (SDL_IsGameController(slot)) g_pads[slot] = SDL_GameControllerOpen(slot);
        }
    }
}

static uint32_t pad_mask(int slot) {
    if (slot < 0 || slot > 1) return 0;
    pads_refresh();
    SDL_GameController *c = g_pads[slot];
    if (!c) return 0;
    uint32_t held = 0;
    if (SDL_GameControllerGetButton(c, SDL_CONTROLLER_BUTTON_A)) held |= 1u;
    if (SDL_GameControllerGetButton(c, SDL_CONTROLLER_BUTTON_B)) held |= 1u << 1;
    if (SDL_GameControllerGetButton(c, SDL_CONTROLLER_BUTTON_X)) held |= 1u << 2;
    if (SDL_GameControllerGetButton(c, SDL_CONTROLLER_BUTTON_Y)) held |= 1u << 3;
    if (SDL_GameControllerGetButton(c, SDL_CONTROLLER_BUTTON_LEFTSHOULDER)) held |= 1u << 4;
    if (SDL_GameControllerGetButton(c, SDL_CONTROLLER_BUTTON_RIGHTSHOULDER)) held |= 1u << 5;
    if (SDL_GameControllerGetButton(c, SDL_CONTROLLER_BUTTON_START) ||
        SDL_GameControllerGetButton(c, SDL_CONTROLLER_BUTTON_RIGHTSTICK)) held |= 1u << 22;
    // BACK (button 8) is tracked in bit 31 of `held` (masked out of
    // the returned held bits) so its edge can emit the ESC bit (15):
    // either pad can pause, including player 2 in multiplayer.
    if (SDL_GameControllerGetButton(c, SDL_CONTROLLER_BUTTON_BACK)) held |= 1u << 31;
    if (SDL_GameControllerGetButton(c, SDL_CONTROLLER_BUTTON_DPAD_UP)) held |= 1u << 16;
    if (SDL_GameControllerGetButton(c, SDL_CONTROLLER_BUTTON_DPAD_DOWN)) held |= 1u << 17;
    if (SDL_GameControllerGetButton(c, SDL_CONTROLLER_BUTTON_DPAD_LEFT)) held |= 1u << 18;
    if (SDL_GameControllerGetButton(c, SDL_CONTROLLER_BUTTON_DPAD_RIGHT)) held |= 1u << 19;
    uint32_t out = held & 63u;
    if (SDL_GameControllerGetAxis(c, SDL_CONTROLLER_AXIS_TRIGGERLEFT) > 12000 ||
        SDL_GameControllerGetButton(c, SDL_CONTROLLER_BUTTON_LEFTSTICK)) out |= 1u << 27;
    uint32_t newbits = held & ~g_pad_prev[slot];
    out |= (newbits & 31u) << 8;
    if (newbits & 32u) out |= 1u << 13;
    if (newbits & (1u << 31)) out |= 1u << 15;
    out |= newbits & ((1u << 22) | (0xfu << 16));
    g_pad_prev[slot] = held;
    return out;
}

static uint32_t keybit(SDL_Scancode sc, uint32_t prev, uint32_t bit) {
    return (SDL_GetKeyboardState(NULL)[sc] ? 1u : 0u);
}

// Catmull-Rom cubic interpolation for the varispeed stem reads
// (practice tempo / whammy bend): far less aliasing/HF loss than the
// old linear interpolation when resampling 32000/32250 Hz song
// channels up to 44100 Hz at non-unity ratios. Neighbours clamp at
// the buffer edges.
static double cubic_interp(double p0, double p1, double p2, double p3, double t) {
    double t2 = t * t, t3 = t2 * t;
    return 0.5 * ((2.0 * p1) + (-p0 + p2) * t
                + (2.0 * p0 - 5.0 * p1 + 4.0 * p2 - p3) * t2
                + (-p0 + 3.0 * p1 - 3.0 * p2 + p3) * t3);
}

static double stem_at_f(const int16_t *buf, uint64_t frames, double pos, int ch, double gain) {
    if (!buf || pos < 0.0 || pos + 1.0 >= (double)frames) return 0.0;
    uint64_t p = (uint64_t)pos;
    double fr = pos - (double)p;
    uint64_t i0 = p > 0 ? p - 1 : 0;
    uint64_t i2 = p + 2 < frames ? p + 2 : frames - 1;
    double s0 = buf[i0 * 2 + ch] * gain;
    double s1 = buf[p * 2 + ch] * gain;
    double s2 = buf[(p + 1) * 2 + ch] * gain;
    double s3 = buf[i2 * 2 + ch] * gain;
    return cubic_interp(s0, s1, s2, s3, fr);
}

// ---- practice pitch-correct slice engine (goal-practicepitch) -------------
// Per-stem slice-repeat/drop renderer (see
// gh_audio_set_practice_pitch_correct). Each stem keeps an active read
// position advancing at its pitch-corrected rate (band 1.0, guitar
// whammy). Every g_slice_hop output samples the read position is
// re-anchored to the chart position (g_pos / g_guitar_pos, which
// advance at the tempo ratio), producing the tempo change by
// repeating (slowdown) or dropping (speedup) the same span the
// original re-slices every slice_frames ticks. The jump is hidden by
// a crossfade from the continuing stream to the re-anchored stream
// over the attack/release window (exponential weight unless the
// tuning's linear flag selects a linear ramp). State is touched only
// by the audio callback, except resets under SDL_LockAudioDevice in
// play/seek/load (same discipline as g_pos/g_guitar_pos).
typedef struct { double pos; double fade_from; int fade_left; int fade_len; int fade_linear; } SliceStem;
static SliceStem g_slice[STEM_COUNT];
static int g_slice_countdown = 0; // source-unit hop countdown (legacy int view)
static double g_slice_countdown_d = 0.0; // decremented by g_rate_scale per output sample
static int g_slice_prev_active = 0;

static void slice_reset_stem(SliceStem *st, double pos) {
    st->pos = pos;
    st->fade_from = pos;
    st->fade_left = 0;
    st->fade_len = 0;
    st->fade_linear = 0;
}

static double stem_target_pos(int role) {
    return role == STEM_GUITAR_ROLE ? g_guitar_pos : g_pos;
}

static void slice_reset_all(void) {
    g_guitar_fade_left = 0;
    for (int r = 0; r < STEM_COUNT; r++) slice_reset_stem(&g_slice[r], stem_target_pos(r));
    g_slice_countdown = g_slice_hop > 0 ? g_slice_hop : 551;
    g_slice_countdown_d = (double)g_slice_countdown;
    g_slice_prev_active = 0;
}

// Envelope smoothing for the practice speed ratio (see setter comment).
static float env_smooth_speed(float cur, float target) {
    if (cur == target) return cur;
    int rising = target > cur;
    float tau_ms = rising ? g_env_attack_ms : g_env_release_ms;
    int linear = rising ? g_env_linear_attack : g_env_linear_release;
    if (tau_ms <= 0.01f) return target;
    float tau_samples = tau_ms * (float)g_out_sr / 1000.0f;
    if (linear) {
        float max_delta = 1.0f / tau_samples; // full ratio range per tau
        float d = target - cur;
        if (d > max_delta) return cur + max_delta;
        if (d < -max_delta) return cur - max_delta;
        return target;
    }
    float alpha = 1.0f / (tau_samples + 1.0f);
    return cur + (target - cur) * alpha;
}

// One stereo sample frame from a slice stem at read `rate` (source
// frames/output sample), applying the boundary crossfade when active.
// Positions advance exactly once per call (not per channel).
static void slice_sample(const int16_t *buf, SliceStem *st, double rate, double gain, double out[2]) {
    if (st->fade_left > 0 && st->fade_len > 0) {
        double p = 1.0 - (double)st->fade_left / (double)st->fade_len;
        double w;
        if (st->fade_linear) {
            w = p;
        } else {
            // Exponential-approach weight normalized to reach 1.
            w = (1.0 - exp(-4.0 * p)) / (1.0 - exp(-4.0));
        }
        for (int ch = 0; ch < 2; ch++) {
            double a = stem_at_f(buf, g_frames, st->fade_from, ch, gain);
            double b = stem_at_f(buf, g_frames, st->pos, ch, gain);
            out[ch] = a * (1.0 - w) + b * w;
        }
        st->fade_from += rate;
        st->pos += rate;
        st->fade_left--;
        return;
    }
    for (int ch = 0; ch < 2; ch++) out[ch] = stem_at_f(buf, g_frames, st->pos, ch, gain);
    st->pos += rate;
}

// Re-anchor both stems to the chart positions and start the boundary
// crossfade (attack envelope when the tempo is below 1, i.e. the
// pitch-correction ratio is above 1 and rising; release otherwise).
static void slice_boundary(void) {
    float tau_ms = (g_speed < 1.0f) ? g_env_attack_ms : g_env_release_ms;
    int linear = (g_speed < 1.0f) ? g_env_linear_attack : g_env_linear_release;
    // Fade length counts output samples at the device rate; the hop
    // cap converts the source-unit hop to output samples.
    int flen = (int)(tau_ms * (float)g_out_sr / 1000.0f);
    int hop_out = (int)((double)g_slice_hop * (double)g_out_sr / (double)AUDIO_SR);
    if (flen < 16) flen = 16;
    if (flen > hop_out) flen = hop_out;
    for (int s = 0; s < STEM_COUNT; s++) {
        g_slice[s].fade_from = g_slice[s].pos;
        g_slice[s].pos = stem_target_pos(s);
        g_slice[s].fade_len = flen;
        g_slice[s].fade_left = flen;
        g_slice[s].fade_linear = linear;
    }
}

// The song position moves a whole buffer at a time, so the clock the game sees
// runs on between callbacks. See gh_audio_pos_ms.
static double g_clock_from = 0.0, g_clock_to = 0.0; // position before and after the last buffer
static double g_clock_at = 0.0;                     // when that buffer was filled, ms
static int g_clock_set = 0;                         // 0 after a seek, until the next buffer

static double song_position(void) { return g_wait > 0.0 ? -g_wait : g_pos; }

double gh_host_now_exact(void) {
    return (double)SDL_GetPerformanceCounter() * 1000.0 / (double)SDL_GetPerformanceFrequency();
}

static void mix_audio(Uint8 *stream, int len);

static void audio_callback(void *userdata, Uint8 *stream, int len) {
    (void)userdata;
    g_clock_from = song_position();
    mix_audio(stream, len);
    g_clock_to = song_position();
    g_clock_at = gh_host_now_exact();
    g_clock_set = 1;
}

static void mix_audio(Uint8 *stream, int len) {
    int16_t *out = (int16_t *)stream;
    int frames = len / 4;
    for (int i = 0; i < frames; i++) {
        double l = 0.0, r = 0.0;
        // A hit opens the guitar at once (4x faster); a miss fades it out.
        g_guitar_cur += (g_guitar_gain - g_guitar_cur) * (g_guitar_gain > g_guitar_cur ? 4.0f * g_gain_alpha : g_gain_alpha);
        g_band_cur += (g_band_gain - g_band_cur) * g_gain_alpha;
        g_volume_cur += (g_volume - g_volume_cur) * g_gain_alpha;
        g_sfx_cur += (g_sfx_gain - g_sfx_cur) * g_gain_alpha;
        // Smooth the whammy ratio per sample too, so bend changes made
        // once per game frame cannot zipper/click in the stems.
        g_pitch_cur += (double)(g_pitch - g_pitch_cur) * g_gain_alpha;
        if (g_pitch_cur < 0.5) g_pitch_cur = 0.5f;
        if (g_pitch_cur > 2.0) g_pitch_cur = 2.0f;
        // Practice tempo ratio: in pitch-correct mode it follows the
        // tuning's attack/release envelope (5 ms tau shipped); plain
        // varispeed keeps the slower ~57 ms ramp so steps never click.
        if (g_slow_stop) {
            // Lose slowdown overrides the practice target: decay
            // exponentially (tau ~0.6 s; ~5% left after 1.8 s) and
            // fade the stems out once nearly stopped.
            g_speed_cur *= g_slow_decay;
            if (g_speed_cur < 0.12f) {
                g_slow_gain *= (1.0f - 1.0f / (0.15f * (float)g_out_sr));
                if (g_slow_gain < 0.0f) g_slow_gain = 0.0f;
            }
            if (g_speed_cur < 0.005f && g_slow_gain < 0.05f) {
                g_playing = 0;
                g_slow_stop = 0;
            }
        } else if (g_pitch_correct) {
            g_speed_cur = env_smooth_speed(g_speed_cur, g_speed);
        } else {
            g_speed_cur += (g_speed - g_speed_cur) * g_speed_alpha;
        }
        if (!g_slow_stop && g_speed_cur < 0.25f) g_speed_cur = 0.25f;
        if (g_speed_cur > 1.5f) g_speed_cur = 1.5f;
        // Preview crossfade envelopes (per sample): the incoming stem
        // set fades in while the outgoing set in g_fade fades out.
        if (g_fade_in_env < 1.0f) {
            g_fade_in_env += g_fade_in_step;
            if (g_fade_in_env > 1.0f) g_fade_in_env = 1.0f;
        }
        if (g_fade.active) {
            // Outgoing preview set at full speed (its captured gains,
            // no slice stretch and no whammy: previews are neutral).
            if (g_fade.loop && g_fade.loop_end > g_fade.loop_start &&
                g_fade.pos >= g_fade.loop_end) {
                g_fade.pos = g_fade.loop_start;
            }
            if (g_fade.pos < (double)g_fade.frames) {
                for (int role = 0; role < STEM_COUNT; role++) {
                    if (!g_fade.buf[role]) continue;
                    double fg = (role == STEM_GUITAR_ROLE)
                        ? (double)g_fade.guitar_gain : (double)g_fade.band_gain;
                    fg *= (double)g_fade.env * (double)g_volume_cur;
                    double v0 = stem_at_f(g_fade.buf[role], g_fade.frames, g_fade.pos, 0, fg);
                    double v1 = stem_at_f(g_fade.buf[role], g_fade.frames, g_fade.pos, 1, fg);
                    l += v0; r += v1;
                }
                g_fade.pos += g_rate_scale;
            }
            g_fade.env -= g_fade.env_step;
            if (g_fade.env <= 0.0f) g_fade.active = 0;
        }
        if (g_playing && g_wait > 0.0) {
            g_wait -= g_rate_scale;
        } else if (g_playing && g_frames > 0) {
            if (g_loop && g_loop_end > g_loop_start && g_pos >= g_loop_end) {
                g_pos = g_loop_start;
                g_guitar_pos = g_loop_start;
                slice_reset_all();
            }
            if (g_pos < (double)g_frames) {
                // Pitch-correct stretch is active only in a practice
                // run with tempo != 1 (identity at full speed, and
                // normal play keeps the exact direct varispeed path).
                int stretch = g_pitch_correct && (g_speed_cur < 0.9995f || g_speed_cur > 1.0005f);
                if (stretch && !g_slice_prev_active) {
                    slice_reset_all();
                }
                g_slice_prev_active = stretch;
                if (stretch) {
                    g_slice_countdown_d -= g_rate_scale;
                    if (g_slice_countdown_d <= 0) {
                        slice_boundary();
                        g_slice_countdown = g_slice_hop;
                        g_slice_countdown_d = (double)g_slice_hop;
                    }
                }
                if (stretch) {
                    // Band-like source rate tempo x (1/tempo) = 1.0
                    // (pitch preserved); guitar adds the whammy bend.
                    // Every present role renders through its own slice
                    // stem at its source rate (stem_source_rate_milli).
                    for (int role = 0; role < STEM_COUNT; role++) {
                        if (!g_stems[role]) continue;
                        double rate = (role == STEM_GUITAR_ROLE ? (double)g_pitch_cur : 1.0) * g_rate_scale;
                        double gain = (role == STEM_GUITAR_ROLE
                            ? (double)g_guitar_cur : (double)g_band_cur)
                            * (double)g_fade_in_env * (double)g_volume_cur * (double)g_slow_gain;
                        double sv[2];
                        slice_sample(g_stems[role], &g_slice[role], rate, gain, sv);
                        l += sv[0]; r += sv[1];
                    }
                } else {
                    for (int role = 0; role < STEM_COUNT; role++) {
                        if (!g_stems[role]) continue;
                        double pos = stem_target_pos(role);
                        double gain = (role == STEM_GUITAR_ROLE
                            ? (double)g_guitar_cur : (double)g_band_cur)
                            * (double)g_fade_in_env * (double)g_volume_cur * (double)g_slow_gain;
                        if (role == STEM_GUITAR_ROLE && g_guitar_fade_left > 0 && g_guitar_fade_len > 0) {
                            // Resync crossfade (see g_guitar_fade_from).
                            double w = 1.0 - (double)g_guitar_fade_left / (double)g_guitar_fade_len;
                            double a0 = stem_at_f(g_stems[role], g_frames, g_guitar_fade_from, 0, gain);
                            double b0 = stem_at_f(g_stems[role], g_frames, pos, 0, gain);
                            double a1 = stem_at_f(g_stems[role], g_frames, g_guitar_fade_from, 1, gain);
                            double b1 = stem_at_f(g_stems[role], g_frames, pos, 1, gain);
                            l += a0 * (1.0 - w) + b0 * w;
                            r += a1 * (1.0 - w) + b1 * w;
                        } else {
                            l += stem_at_f(g_stems[role], g_frames, pos, 0, gain);
                            r += stem_at_f(g_stems[role], g_frames, pos, 1, gain);
                        }
                    }
                }
                // Chart clock always advances at the tempo ratio
                // (source frames per output sample at the device rate).
                g_pos += (double)g_speed_cur * g_rate_scale;
                if (stretch) {
                    // Guitar chart position stays tempo-locked; the
                    // slice engine's read position carries the bend.
                    g_guitar_pos += (double)g_speed_cur * g_rate_scale;
                } else {
                    // Both stems advance by the practice speed; the
                    // guitar stem additionally bends (whammy).
                    g_guitar_pos += (double)g_speed_cur * (double)g_pitch_cur * g_rate_scale;
                    if (g_guitar_fade_left > 0) {
                        g_guitar_fade_from += (double)g_speed_cur * (double)g_pitch_cur * g_rate_scale;
                        g_guitar_fade_left--;
                    }
                    if (g_pitch_cur > 0.9995f && g_pitch_cur < 1.0005f) {
                        double drift = g_pos - g_guitar_pos;
                        if ((drift > 3528.0 || drift < -3528.0) && g_guitar_fade_left <= 0) {
                            // >80 ms of bend drift: snap to the band
                            // position under a 25 ms crossfade (the
                            // gentle ease below would take seconds
                            // at its capped rate and leave the
                            // guitar audibly early meanwhile).
                            g_guitar_fade_from = g_guitar_pos;
                            g_guitar_fade_len = (int)(0.025 * (double)g_out_sr);
                            if (g_guitar_fade_len < 16) g_guitar_fade_len = 16;
                            g_guitar_fade_left = g_guitar_fade_len;
                            g_guitar_pos = g_pos;
                        } else {
                            // Ease small remainders back (capped
                            // +-2% rate offset; see audio_math.h --
                            // the old 0.25 cap was a 25% pitch sag).
                            g_guitar_pos += gh_whammy_correction(
                                drift, (double)g_speed_cur, g_rate_scale);
                        }
                    }
                }
                if (g_guitar_pos < 0.0) g_guitar_pos = 0.0;
            } else if (!g_loop) {
                g_playing = 0;
            } else {
                g_pos = g_loop_start;
                g_guitar_pos = g_loop_start;
                slice_reset_all();
            }
        }
        // SFX voices mix alongside the stems (also while the song is
        // stopped, e.g. menu sounds), through the fx + master gains.
        // Loop voices honour their loop window (encore_outro loop_ms)
        // and crossfade LOOPS_XFADE samples across the boundary so
        // looped crowd/metamusic streams do not click at the wrap;
        // fading loops ramp the envelope in/out (fade_rate = 1 s).
        for (int v = 0; v < SFX_MAX_VOICES; v++) {
            SfxVoice *voice = &g_sfx_voices[v];
            if (!voice->active) continue;
            const SfxFile *f = &g_sfx_files[voice->file_idx];
            if (!f->pcm || f->frames == 0) { voice->active = 0; continue; }
            double lend = voice->loop && voice->loop_end > voice->loop_start &&
                          voice->loop_end <= (double)f->frames
                          ? voice->loop_end : (double)f->frames;
            double lstart = voice->loop ? voice->loop_start : 0.0;
            if (voice->pos >= lend) {
                if (voice->loop) {
                    // The crossfade zone above ends by blending into
                    // lstart+LOOPS_XFADE, so wrap there (loop period
                    // stays lend-lstart) for a continuous join.
                    double jumped = (lend - lstart > LOOPS_XFADE * 2.0) ? LOOPS_XFADE : 0.0;
                    voice->pos = lstart + jumped + (voice->pos - lend);
                } else {
                    voice->active = 0;
                    continue;
                }
            }
            if (voice->fade_out) {
                voice->env -= voice->env_step;
                if (voice->env <= 0.0f) { voice->active = 0; continue; }
            } else if (voice->env < 1.0f) {
                voice->env += voice->env_step;
                if (voice->env > 1.0f) voice->env = 1.0f;
            }
            uint64_t p = (uint64_t)voice->pos;
            if (p >= f->frames) { voice->active = 0; continue; }
            // gain_cur ramps toward the target gain per sample so a
            // loop gain update (crowd Good<->Peak on the same file)
            // lands click-free instead of stepping.
            voice->gain_cur += (voice->gain - voice->gain_cur) * 0.002f;
            double g = (double)(voice->gain_cur * voice->env * g_sfx_cur * g_volume_cur);
            // Seamless-loop crossfade zone: blend toward the sample
            // LOOPS_XFADE ahead in loop time as the boundary nears.
            double xf_w = 0.0;
            uint64_t alt = 0;
            if (voice->loop && lend - lstart > LOOPS_XFADE * 2.0 &&
                voice->pos > lend - LOOPS_XFADE) {
                xf_w = (voice->pos - (lend - LOOPS_XFADE)) / LOOPS_XFADE;
                double alt_pos = lstart + (voice->pos - (lend - LOOPS_XFADE));
                alt = (uint64_t)alt_pos;
                if (alt >= f->frames) { xf_w = 0.0; alt = 0; }
            }
            // Constant-power pan normalized to unity at centre, so
            // centred voices are bit-identical to unpanned playback and
            // off-centre pans (sfx_pan_centi) place mono samples by the
            // same -1..1 law the bank layers use.
            float pan = voice->pan;
            if (pan < -1.0f) pan = -1.0f;
            if (pan > 1.0f) pan = 1.0f;
            float ang = (pan + 1.0f) * 0.78539816f;
            double gl = (double)cosf(ang) * 1.41421356;
            double gr = (double)sinf(ang) * 1.41421356;
            for (int ch = 0; ch < 2; ch++) {
                double s = f->pcm[p * 2 + ch] * g;
                if (xf_w > 0.0) {
                    double sa = f->pcm[alt * 2 + ch] * g;
                    s = s * (1.0 - xf_w) + sa * xf_w;
                }
                s *= (ch == 0 ? gl : gr);
                if (ch == 0) l += s; else r += s;
            }
            voice->pos += g_rate_scale;
        }
        if (g_mono) {
            double m = (l + r) * 0.5;
            l = m;
            r = m;
        }
        // Soft limiter (audio_math.h): the stem sum + SFX regularly
        // exceed full scale on loud songs; bend peaks smoothly
        // instead of hard-clipping them.
        int32_t il = gh_soft_clip16(l), ir = gh_soft_clip16(r);
        out[i * 2] = (int16_t)il;
        out[i * 2 + 1] = (int16_t)ir;
    }
}

static void open_audio(void) {
    if (g_audio_dev) return;
    SDL_AudioSpec want, have;
    SDL_zero(want);
    want.freq = AUDIO_SR;
    want.format = AUDIO_S16SYS;
    want.channels = 2;
    want.samples = 512;
    want.callback = audio_callback;
    // Allow a frequency change instead of failing outright on
    // hardware that only offers e.g. 48000 Hz (the old exact-spec
    // open silently produced no audio there). Format/channels stay
    // exact; the callback scales every advance by g_rate_scale.
    g_audio_dev = SDL_OpenAudioDevice(NULL, 0, &want, &have, SDL_AUDIO_ALLOW_FREQUENCY_CHANGE);
    if (!g_audio_dev) {
        g_audio_dev = SDL_OpenAudioDevice(NULL, 0, &want, &have, 0);
    }
    if (g_audio_dev) {
        g_out_sr = have.freq > 0 ? have.freq : AUDIO_SR;
        g_rate_scale = (double)AUDIO_SR / (double)g_out_sr;
        g_gain_alpha = gh_gain_alpha(g_out_sr, 12.0);
        g_speed_alpha = 1.0f - (float)pow(1.0 - (double)SPEED_ALPHA, (double)g_out_sr / (double)AUDIO_SR);
        g_slow_decay = (float)exp(-1.0 / (0.6 * (double)g_out_sr));
        SDL_PauseAudioDevice(g_audio_dev, 0);
    }
}

// The largest 16:9 window that leaves some desktop around it.
static void window_size(int *w, int *h) {
    SDL_Rect area;
    *w = SCR_W; *h = SCR_H;
    if (SDL_GetDisplayUsableBounds(0, &area) != 0) return;
    int wide = area.w * 9 / 10, tall = area.h * 9 / 10 * SCR_W / SCR_H;
    int fit = wide < tall ? wide : tall;
    if (fit > SCR_W) { *w = fit; *h = fit * SCR_H / SCR_W; }
}

uint32_t gh_host_init(void) {
    SDL_SetMainReady();
    if (SDL_Init(SDL_INIT_VIDEO | SDL_INIT_AUDIO | SDL_INIT_EVENTS | SDL_INIT_GAMECONTROLLER | SDL_INIT_JOYSTICK) != 0) {
        fprintf(stderr, "SDL_Init failed: %s\n", SDL_GetError());
        return 0;
    }
    int win_w, win_h;
    window_size(&win_w, &win_h);
    SDL_SetHint(SDL_HINT_RENDER_SCALE_QUALITY, "linear"); // smooth, as in the browser
    g_win = SDL_CreateWindow("Guitar Hero II", SDL_WINDOWPOS_CENTERED, SDL_WINDOWPOS_CENTERED,
                             win_w, win_h, SDL_WINDOW_RESIZABLE | SDL_WINDOW_ALLOW_HIGHDPI);
    if (!g_win) { fprintf(stderr, "SDL_CreateWindow failed: %s\n", SDL_GetError()); return 0; }
    g_ren = SDL_CreateRenderer(g_win, -1, SDL_RENDERER_ACCELERATED | SDL_RENDERER_PRESENTVSYNC);
    if (!g_ren) g_ren = SDL_CreateRenderer(g_win, -1, SDL_RENDERER_SOFTWARE);
    if (!g_ren) { fprintf(stderr, "SDL_CreateRenderer failed: %s\n", SDL_GetError()); return 0; }
    SDL_RenderSetLogicalSize(g_ren, SCR_W, SCR_H);
    g_tex = SDL_CreateTexture(g_ren, SDL_PIXELFORMAT_RGBA32, SDL_TEXTUREACCESS_STREAMING, SCR_W, SCR_H);
    if (!g_tex) { fprintf(stderr, "SDL_CreateTexture failed: %s\n", SDL_GetError()); return 0; }
    init_keymap();
    open_audio();
    g_inited = 1;
    return 1;
}

// Typed-character queue for Blood name-entry screens (profile names,
// high-score initials): SDL_TEXTINPUT bytes, BACKSPACE -> 8, RETURN -> 10.
// main.c drains it via gh_host_text_next() and forwards to gh_text_input
// only while Blood reports an active text mode. Scripted typing for
// smoke tests: GH2_TEXT="frame:chars;frame:chars" (frame = poll count,
// chars may contain commas; ';' separates events).
static uint8_t g_textq[256];
static int g_textq_head = 0, g_textq_tail = 0;
static uint32_t g_poll_frame = 0;

static void textq_push(int code) {
    int next = (g_textq_head + 1) % 256;
    if (next == g_textq_tail) return;
    g_textq[g_textq_head] = (uint8_t)code;
    g_textq_head = next;
}

int32_t gh_host_text_next(void) {
    if (g_textq_head == g_textq_tail) return -1;
    int v = g_textq[g_textq_tail];
    g_textq_tail = (g_textq_tail + 1) % 256;
    return v;
}

typedef struct { uint32_t frame; char text[32]; } TextEv;
static TextEv g_textscript[64];
static int g_textscript_n = -1;

static void parse_textscript(void) {
    g_textscript_n = 0;
    const char *env = getenv("GH2_TEXT");
    if (!env || !*env) return;
    char *copy = strdup(env);
    char *save = NULL;
    for (char *tok = strtok_r(copy, ";", &save); tok && g_textscript_n < 64; tok = strtok_r(NULL, ";", &save)) {
        char *colon = strchr(tok, ':');
        if (!colon) continue;
        *colon = 0;
        g_textscript[g_textscript_n].frame = (uint32_t)atoi(tok);
        snprintf(g_textscript[g_textscript_n].text, sizeof(g_textscript[g_textscript_n].text), "%s", colon + 1);
        g_textscript_n++;
    }
    free(copy);
}

uint32_t gh_host_poll(void) {
    if (!g_inited) return 0;
    SDL_Event ev;
    while (SDL_PollEvent(&ev)) {
        if (ev.type == SDL_QUIT) return 0;
        if (ev.type == SDL_TEXTINPUT) {
            for (const unsigned char *p = (const unsigned char *)ev.text.text; *p; p++) {
                if (*p >= 32 && *p <= 126) textq_push(*p);
            }
        }
        if (ev.type == SDL_KEYDOWN) {
            if (ev.key.keysym.scancode == SDL_SCANCODE_BACKSPACE) textq_push(8);
            else if (ev.key.keysym.scancode == SDL_SCANCODE_RETURN || ev.key.keysym.scancode == SDL_SCANCODE_KP_ENTER) textq_push(10);
        }
        if (ev.type == SDL_KEYDOWN && ev.key.repeat) {
            switch (ev.key.keysym.scancode) {
                case SDL_SCANCODE_UP: g_repeat_edges |= 1u << 16; break;
                case SDL_SCANCODE_DOWN: g_repeat_edges |= 1u << 17; break;
                case SDL_SCANCODE_LEFT: g_repeat_edges |= 1u << 18; break;
                case SDL_SCANCODE_RIGHT: g_repeat_edges |= 1u << 19; break;
                default: break;
            }
        }
    }
    if (g_textscript_n < 0) parse_textscript();
    for (int i = 0; i < g_textscript_n; i++) {
        if (g_textscript[i].frame == g_poll_frame) {
            // Escapes for smoke scripts: \n = ENTER-commit (10), \b = backspace (8).
            for (const char *p = g_textscript[i].text; *p; p++) {
                if (*p == '\\' && p[1] == 'n') { textq_push(10); p++; }
                else if (*p == '\\' && p[1] == 'b') { textq_push(8); p++; }
                else textq_push((unsigned char)*p);
            }
        }
    }
    g_poll_frame++;
    return 1;
}


typedef struct { uint32_t frame; uint32_t mask; } ScriptEv;
static ScriptEv g_script[1024];
static int g_script_n = -1;
static uint32_t g_script_frame = 0;

static uint32_t key_mask(const char *name) {
    if (!strcmp(name, "RETURN") || !strcmp(name, "ENTER")) return (1u << 14) | (1u << 5);
    if (!strcmp(name, "ESC")) return 1u << 15;
    if (!strcmp(name, "UP")) return 1u << 16;
    if (!strcmp(name, "DOWN")) return 1u << 17;
    if (!strcmp(name, "LEFT")) return 1u << 18;
    if (!strcmp(name, "RIGHT")) return 1u << 19;
    if (!strcmp(name, "TAB")) return 1u << 20;
    if (!strcmp(name, "R")) return 1u << 21;
    if (!strcmp(name, "X")) return 1u << 22;
    if (!strcmp(name, "Q")) return 1u << 23;
    if (!strcmp(name, "P")) return 1u << 24;
    if (!strcmp(name, "BACKSPACE")) return 1u << 25;
    if (!strcmp(name, "CLICK")) return 1u << 26;
    if (!strcmp(name, "T")) return 1u << 28;
    if (!strcmp(name, "WHAMMY") || !strcmp(name, "W")) return 1u << 27;
    if (!strcmp(name, "A")) return 1u | (1u << 8);
    if (!strcmp(name, "S")) return (1u << 1) | (1u << 9);
    if (!strcmp(name, "D")) return (1u << 2) | (1u << 10);
    if (!strcmp(name, "F")) return (1u << 3) | (1u << 11);
    if (!strcmp(name, "G")) return (1u << 4) | (1u << 12);
    if (!strcmp(name, "SPACE") || !strcmp(name, "J")) return (1u << 5) | (1u << 13);
    return 0u;
}

// Player-2 scripted input (multiplayer smoke tests): GH2_SCRIPT_P2
// uses the same "frame:KEY+KEY" format and key names as GH2_SCRIPT
// (A S D F G SPACE X W ...) but produces a P2-layout mask (same bits,
// separate mask) consumed by gh_host_input_p2 below.
static ScriptEv g_script_p2[1024];
static int g_script_p2_n = -1;

static void parse_script_p2(void) {
    g_script_p2_n = 0;
    const char *env = getenv("GH2_SCRIPT_P2");
    if (!env || !*env) return;
    char *copy = strdup(env);
    char *save = NULL;
    for (char *tok = strtok_r(copy, ",", &save); tok && g_script_p2_n < 1024; tok = strtok_r(NULL, ",", &save)) {
        char *colon = strchr(tok, ':');
        if (!colon) continue;
        *colon = 0;
        uint32_t frame = (uint32_t)atoi(tok);
        char *keys = colon + 1;
        uint32_t mask = 0;
        char *ks = NULL;
        for (char *k = strtok_r(keys, "+", &ks); k; k = strtok_r(NULL, "+", &ks)) {
            mask |= key_mask(k);
        }
        if (mask) { g_script_p2[g_script_p2_n].frame = frame; g_script_p2[g_script_p2_n].mask = mask; g_script_p2_n++; }
    }
    free(copy);
}

static void parse_script(void) {
    g_script_n = 0;
    const char *env = getenv("GH2_SCRIPT");
    if (!env || !*env) return;
    char *copy = strdup(env);
    char *save = NULL;
    for (char *tok = strtok_r(copy, ",", &save); tok && g_script_n < 1024; tok = strtok_r(NULL, ",", &save)) {
        char *colon = strchr(tok, ':');
        if (!colon) continue;
        *colon = 0;
        uint32_t frame = (uint32_t)atoi(tok);
        char *keys = colon + 1;
        uint32_t mask = 0;
        char *ks = NULL;
        for (char *k = strtok_r(keys, "+", &ks); k; k = strtok_r(NULL, "+", &ks)) {
            mask |= key_mask(k);
        }
        if (mask) { g_script[g_script_n].frame = frame; g_script[g_script_n].mask = mask; g_script_n++; }
    }
    free(copy);
}

uint32_t gh_host_input(void) {
    if (!g_inited) return 0;
    SDL_PumpEvents();
    const Uint8 *k = SDL_GetKeyboardState(NULL);
    uint32_t out = 0;
    uint32_t held = 0;
    if (k[g_sc_a]) held |= 1u;
    if (k[g_sc_s]) held |= 1u << 1;
    if (k[g_sc_d]) held |= 1u << 2;
    if (k[g_sc_f]) held |= 1u << 3;
    if (k[g_sc_g]) held |= 1u << 4;
    // J is player 2's blue fret in the keyboard 2-player layout
    // (gh_host_input_p2 reads g_sc_j), so P1 strum is Space only here.
    // The GH2_SCRIPT "J" token still injects a P1 strum edge for tests.
    if (k[SDL_SCANCODE_SPACE]) held |= 1u << 5;
    out |= held;
    // Whammy deflection (held ArrowDown; the nav edge stays bit 17 below).
    if (k[SDL_SCANCODE_DOWN]) out |= 1u << 27;
    uint32_t newbits = held & ~(g_prev_keys & 31u);
    out |= (newbits & 31u) << 8;
    if ((held & 32u) && !(g_prev_keys & 32u)) out |= 1u << 13;
    uint32_t keys[13] = {
        SDL_SCANCODE_RETURN, SDL_SCANCODE_ESCAPE, SDL_SCANCODE_UP, SDL_SCANCODE_DOWN,
        SDL_SCANCODE_LEFT, SDL_SCANCODE_RIGHT, SDL_SCANCODE_TAB, SDL_SCANCODE_R,
        SDL_SCANCODE_X, SDL_SCANCODE_Q, SDL_SCANCODE_BACKSPACE, SDL_SCANCODE_P,
        SDL_SCANCODE_T
    };
    uint32_t kb[13] = {
        1u << 14, 1u << 15, 1u << 16, 1u << 17, 1u << 18, 1u << 19,
        1u << 20, 1u << 21, 1u << 22, 1u << 23, 1u << 25, 1u << 24,
        1u << 28
    };
    static uint32_t prev_edges = 0;
    uint32_t edges = 0;
    for (int i = 0; i < 13; i++) {
        uint32_t bit = k[keys[i]] ? 1u : 0u;
        if (bit && !((prev_edges >> i) & 1u)) edges |= kb[i];
        prev_edges = (prev_edges & ~(1u << i)) | (bit << i);
    }
    out |= edges;
    int mx = 0, my = 0;
    int mb = SDL_GetMouseState(&mx, &my);
    // The picture keeps its shape, so a window of another shape has bars.
    float lx = 0.0f, ly = 0.0f;
    SDL_RenderWindowToLogical(g_ren, mx, my, &lx, &ly);
    g_mouse_x = (int)lx;
    g_mouse_y = (int)ly;
    int down = (mb & SDL_BUTTON(SDL_BUTTON_LEFT)) ? 1 : 0;
    if (down && !g_prev_mouse) out |= 1u << 26;
    g_prev_mouse = down;
    out |= g_repeat_edges;
    g_repeat_edges = 0;
    out |= pad_mask(0);
    if (g_script_n < 0) parse_script();
    for (int i = 0; i < g_script_n; i++) {
        if (g_script[i].frame == g_script_frame) out |= g_script[i].mask;
    }
    g_script_frame++;
    g_prev_keys = held;
    return out;
}

// Player-2 keyboard input (local multiplayer): SECOND mask with the
// same bit layout as P1 (frets held 0..4, strum held 5, fret edges
// 8..12, strum edge 13, star power 22, whammy held 27), delivered to
// the game via gh_tick_multi / gh_set_p2_input. Frets U I O J K (or
// numpad 1..5, or top-row Digit1..5), strum / (Slash), numpad 0 or
// Digit6, star power . (Period) or numpad Enter, whammy , (Comma) or
// numpad decimal; pad BACK emits the ESC pause edge. Scripted events
// come from GH2_SCRIPT_P2 (same frame counter as GH2_SCRIPT; the host
// loop calls this BEFORE gh_host_input so script frames line up, and
// this function never advances the shared frame counter).
uint32_t gh_host_input_p2(void) {
    if (!g_inited) return 0;
    SDL_PumpEvents();
    const Uint8 *k = SDL_GetKeyboardState(NULL);
    uint32_t held = 0;
    if (k[SDL_SCANCODE_U] || k[SDL_SCANCODE_KP_1] || k[SDL_SCANCODE_1]) held |= 1u;
    if (k[SDL_SCANCODE_I] || k[SDL_SCANCODE_KP_2] || k[SDL_SCANCODE_2]) held |= 1u << 1;
    if (k[SDL_SCANCODE_O] || k[SDL_SCANCODE_KP_3] || k[SDL_SCANCODE_3]) held |= 1u << 2;
    if (k[g_sc_j] || k[SDL_SCANCODE_KP_4] || k[SDL_SCANCODE_4]) held |= 1u << 3;
    if (k[SDL_SCANCODE_K] || k[SDL_SCANCODE_KP_5] || k[SDL_SCANCODE_5]) held |= 1u << 4;
    if (k[SDL_SCANCODE_SLASH] || k[SDL_SCANCODE_KP_0] || k[SDL_SCANCODE_6]) held |= 1u << 5;
    uint32_t out = held;
    if (k[SDL_SCANCODE_COMMA] || k[SDL_SCANCODE_KP_PERIOD]) out |= 1u << 27;
    static uint32_t prev_held = 0;
    uint32_t newbits = held & ~(prev_held & 63u);
    out |= (newbits & 31u) << 8;
    if ((held & 32u) && !(prev_held & 32u)) out |= 1u << 13;
    prev_held = held;
    // Star-power edge: . (Period) or numpad Enter, bit 22 (P1 X layout).
    static int prev_sp = 0;
    int sp = (k[SDL_SCANCODE_PERIOD] || k[SDL_SCANCODE_KP_ENTER]) ? 1 : 0;
    if (sp && !prev_sp) out |= 1u << 22;
    prev_sp = sp;
    out |= pad_mask(1);
    if (g_script_p2_n < 0) parse_script_p2();
    for (int i = 0; i < g_script_p2_n; i++) {
        if (g_script_p2[i].frame == g_script_frame) out |= g_script_p2[i].mask;
    }
    return out;
}

int32_t gh_host_mouse_x(void) { return g_mouse_x; }
int32_t gh_host_mouse_y(void) { return g_mouse_y; }
uint32_t gh_host_now_ms(void) { return SDL_GetTicks(); }

// Presenting waits for the screen, except for a hidden window or a driver
// without vsync. Hold those to roughly the screen's rate.
void gh_host_pace(void) {
    static double last = 0.0;
    SDL_DisplayMode mode;
    int at = SDL_GetWindowDisplayIndex(g_win);
    double hz = SDL_GetCurrentDisplayMode(at < 0 ? 0 : at, &mode) == 0 && mode.refresh_rate > 0 ? mode.refresh_rate : 60.0;
    double left = last + 800.0 / hz - gh_host_now_exact();
    if (left >= 1.0 && left < 100.0) SDL_Delay((Uint32)left);
    last = gh_host_now_exact();
}

void gh_host_present(const uint32_t *fb, size_t pixels) {
    if (!g_inited || pixels < SCR_W * SCR_H) return;
    SDL_UpdateTexture(g_tex, NULL, fb, SCR_W * 4);
    SDL_RenderClear(g_ren);
    SDL_RenderCopy(g_ren, g_tex, NULL, NULL);
    SDL_RenderPresent(g_ren);
}

uint32_t gh_host_shot_frame(void) {
    const char *s = getenv("GH2_SHOT_FRAME");
    if (!s) return 0;
    return (uint32_t)atoi(s);
}

void gh_host_save_shot(const uint32_t *fb, size_t pixels) {
    const char *path = getenv("GH2_SHOT");
    if (!path || pixels < SCR_W * SCR_H) return;
    FILE *f = fopen(path, "wb");
    if (!f) { perror(path); return; }
    int row_stride = (SCR_W * 3 + 3) & ~3;
    int img_size = row_stride * SCR_H;
    uint8_t header[54] = {0};
    header[0] = 'B'; header[1] = 'M';
    uint32_t fsize = 54 + img_size;
    memcpy(header + 2, &fsize, 4);
    uint32_t off = 54; memcpy(header + 10, &off, 4);
    uint32_t hsize = 40; memcpy(header + 14, &hsize, 4);
    int32_t w = SCR_W, h = SCR_H; memcpy(header + 18, &w, 4); memcpy(header + 22, &h, 4);
    uint16_t planes = 1; memcpy(header + 26, &planes, 2);
    uint16_t bpp = 24; memcpy(header + 28, &bpp, 2);
    uint32_t isize = img_size; memcpy(header + 34, &isize, 4);
    fwrite(header, 1, 54, f);
    uint8_t *row = (uint8_t *)malloc(row_stride);
    for (int y = SCR_H - 1; y >= 0; y--) {
        memset(row, 0, row_stride);
        for (int x = 0; x < SCR_W; x++) {
            uint32_t px = fb[y * SCR_W + x];
            row[x * 3 + 0] = (uint8_t)((px >> 16) & 255);
            row[x * 3 + 1] = (uint8_t)((px >> 8) & 255);
            row[x * 3 + 2] = (uint8_t)(px & 255);
        }
        fwrite(row, 1, row_stride, f);
    }
    free(row);
    fclose(f);
}

void gh_host_shutdown(void) {
    for (int slot = 0; slot < 2; slot++) {
        if (g_pads[slot]) { SDL_GameControllerClose(g_pads[slot]); g_pads[slot] = NULL; }
    }
    if (g_audio_dev) { SDL_PauseAudioDevice(g_audio_dev, 1); SDL_CloseAudioDevice(g_audio_dev); g_audio_dev = 0; }
    load_stop();
    if (g_tex) SDL_DestroyTexture(g_tex);
    if (g_ren) SDL_DestroyRenderer(g_ren);
    if (g_win) SDL_DestroyWindow(g_win);
    for (int r = 0; r < STEM_COUNT; r++) { free(g_stems[r]); g_stems[r] = NULL; free(g_fade.buf[r]); g_fade.buf[r] = NULL; }
    g_frames = 0; g_fade.active = 0;
    memset(g_sfx_voices, 0, sizeof(g_sfx_voices));
    for (int i = 0; i < g_sfx_files_n; i++) { free(g_sfx_files[i].pcm); g_sfx_files[i].pcm = NULL; }
    g_sfx_files_n = 0;
    SDL_Quit();
    g_inited = 0;
}

// ---- song loading ----
// Songs are decoded on their own thread: a whole song takes a few tenths of a
// second, and the game must keep drawing. The newest request wins; a decode
// nobody wants any more stops at once.
typedef struct {
    int16_t *buf[STEM_COUNT]; // drums (or the band mix), guitar, bass, rhythm; NULL = absent
    int count[STEM_COUNT];
    int frames;               // the longest; every stem is padded to it. 0 = failed
} StemSet;

static struct {
    SDL_Thread *thread;
    SDL_mutex *lock;
    SDL_cond *wake;
    SDL_atomic_t serial;      // of the newest request
    int quit, key;            // key: of the newest request
    char layers[STEM_COUNT][1024], mix[STEM_COUNT][1024];
    int done;                 // `set` answers the newest request
    StemSet set;
} g_load;

typedef struct { const char *path; int serial; int16_t *pcm; int count; } StemJob;

static int decode_stem(void *arg) {
    StemJob *job = (StemJob *)arg;
    int err = 0;
    stb_vorbis *v = stb_vorbis_open_filename(job->path, &err, NULL);
    if (!v) return 0;
    int total = (int)stb_vorbis_stream_length_in_samples(v), at = 0;
    if (total > 0 && stb_vorbis_get_info(v).sample_rate == AUDIO_SR) job->pcm = (int16_t *)malloc((size_t)total * 4);
    while (job->pcm && at < total && SDL_AtomicGet(&g_load.serial) == job->serial) {
        int left = total - at;
        int n = stb_vorbis_get_samples_short_interleaved(v, 2, job->pcm + at * 2, (left < 8192 ? left : 8192) * 2);
        if (n <= 0) break;
        at += n;
    }
    stb_vorbis_close(v);
    job->count = at;
    return 0;
}

static void free_stems(StemSet *set) {
    for (int r = 0; r < STEM_COUNT; r++) free(set->buf[r]);
    memset(set, 0, sizeof(*set));
}

// The role-0 stem must decode or the set fails; the others may be absent.
static StemSet decode_stems(char paths[STEM_COUNT][1024], int serial) {
    StemSet set;
    StemJob job[STEM_COUNT];
    SDL_Thread *th[STEM_COUNT] = { NULL };
    memset(&set, 0, sizeof(set));
    memset(job, 0, sizeof(job));
    for (int r = STEM_COUNT - 1; r >= 0; r--) {
        if (!paths[r][0]) continue;
        job[r].path = paths[r];
        job[r].serial = serial;
        if (r > 0) th[r] = SDL_CreateThread(decode_stem, "stem", &job[r]);
        if (!th[r]) decode_stem(&job[r]);
    }
    for (int r = 0; r < STEM_COUNT; r++) {
        if (th[r]) SDL_WaitThread(th[r], NULL);
        set.buf[r] = job[r].pcm;
        set.count[r] = job[r].count;
        if (job[r].count > set.frames) set.frames = job[r].count;
    }
    if (set.count[0] <= 0 || SDL_AtomicGet(&g_load.serial) != serial) { free_stems(&set); return set; }
    for (int r = 0; r < STEM_COUNT; r++) {
        if (!set.buf[r] || set.count[r] == set.frames) continue;
        int16_t *longer = (int16_t *)realloc(set.buf[r], (size_t)set.frames * 4);
        if (!longer) { free_stems(&set); return set; }
        memset(longer + (size_t)set.count[r] * 2, 0, (size_t)(set.frames - set.count[r]) * 4);
        set.buf[r] = longer;
    }
    return set;
}

static int load_thread(void *arg) {
    (void)arg;
    int seen = 0;
    SDL_LockMutex(g_load.lock);
    for (;;) {
        while (!g_load.quit && SDL_AtomicGet(&g_load.serial) == seen) SDL_CondWait(g_load.wake, g_load.lock);
        if (g_load.quit) break;
        seen = SDL_AtomicGet(&g_load.serial);
        char layers[STEM_COUNT][1024], mix[STEM_COUNT][1024];
        memcpy(layers, g_load.layers, sizeof(layers));
        memcpy(mix, g_load.mix, sizeof(mix));
        SDL_UnlockMutex(g_load.lock);
        StemSet set = decode_stems(layers, seen);
        if (set.frames <= 0) set = decode_stems(mix, seen);
        SDL_LockMutex(g_load.lock);
        if (SDL_AtomicGet(&g_load.serial) == seen) { g_load.set = set; g_load.done = 1; }
        else free_stems(&set);
    }
    SDL_UnlockMutex(g_load.lock);
    return 0;
}

static void load_stop(void) {
    if (g_load.thread) {
        SDL_LockMutex(g_load.lock);
        g_load.quit = 1;
        SDL_AtomicAdd(&g_load.serial, 1);
        SDL_CondSignal(g_load.wake);
        SDL_UnlockMutex(g_load.lock);
        SDL_WaitThread(g_load.thread, NULL);
    }
    free_stems(&g_load.set);
    if (g_load.wake) SDL_DestroyCond(g_load.wake);
    if (g_load.lock) SDL_DestroyMutex(g_load.lock);
    memset(&g_load, 0, sizeof(g_load));
}

static int32_t install_stems(StemSet *set, int fade_ms);

// Load the song `key`: `layers` (drums, guitar, bass, rhythm) if its first file
// exists, else `mix` (band, guitar). Call every frame until the answer is not
// -1: 0 = failed, else the length in ms, and the song is ready to play. What
// was playing goes on until then. With fade_ms > 0 a playing preview then fades
// out over the new one (sound.dtb song_select fade_rate).
int32_t gh_audio_load(int key, const char *const layers[4], const char *const mix[4], int fade_ms) {
    if (!g_audio_dev) open_audio();
    if (!g_load.thread) {
        g_load.lock = SDL_CreateMutex();
        g_load.wake = SDL_CreateCond();
        g_load.key = -1;
        g_load.thread = SDL_CreateThread(load_thread, "songs", NULL);
        if (!g_load.thread) return 0;
    }
    StemSet set;
    memset(&set, 0, sizeof(set));
    SDL_LockMutex(g_load.lock);
    int done = g_load.done && g_load.key == key;
    if (done) {
        set = g_load.set;
        memset(&g_load.set, 0, sizeof(g_load.set));
        g_load.done = 0;
        g_load.key = -1;
    } else if (g_load.key != key) {
        free_stems(&g_load.set);
        g_load.done = 0;
        g_load.key = key;
        for (int r = 0; r < STEM_COUNT; r++) {
            snprintf(g_load.layers[r], sizeof(g_load.layers[r]), "%s", layers[r] ? layers[r] : "");
            snprintf(g_load.mix[r], sizeof(g_load.mix[r]), "%s", mix[r] ? mix[r] : "");
        }
        SDL_AtomicAdd(&g_load.serial, 1);
        SDL_CondSignal(g_load.wake);
    }
    SDL_UnlockMutex(g_load.lock);
    if (!done) return -1;
    if (set.frames <= 0) { gh_audio_stop(); return 0; }
    return install_stems(&set, fade_ms);
}

static int32_t install_stems(StemSet *set, int fade_ms) {
    int frames = set->frames;
    int16_t **bufs = set->buf;
    if (g_audio_dev) SDL_LockAudioDevice(g_audio_dev);
    int16_t *old[STEM_COUNT];
    for (int r = 0; r < STEM_COUNT; r++) { old[r] = g_stems[r]; g_stems[r] = bufs[r]; }
    int crossfade = fade_ms > 0 && g_playing && g_loop && g_frames > 0;
    if (crossfade) {
        // Retire any previous fade slot, then move the outgoing set.
        for (int r = 0; r < STEM_COUNT; r++) { free(g_fade.buf[r]); g_fade.buf[r] = old[r]; }
        g_fade.frames = g_frames;
        g_fade.pos = g_pos;
        g_fade.loop = g_loop;
        g_fade.loop_start = g_loop_start;
        g_fade.loop_end = g_loop_end;
        g_fade.band_gain = g_band_cur;
        g_fade.guitar_gain = g_guitar_cur;
        g_fade.env = 1.0f;
        g_fade.env_step = 1.0f / ((float)fade_ms * (float)g_out_sr / 1000.0f);
        g_fade.active = 1;
        g_fade_in_env = 0.0f;
        g_fade_in_step = g_fade.env_step;
    } else {
        for (int r = 0; r < STEM_COUNT; r++) { free(old[r]); free(g_fade.buf[r]); g_fade.buf[r] = NULL; }
        g_fade.active = 0;
        g_fade_in_env = 1.0f;
        g_fade_in_step = 0.0f;
    }
    g_frames = (uint64_t)frames;
    g_pos = 0.0; g_wait = 0.0; g_guitar_pos = 0.0; g_playing = 0; g_loop = 0; g_clock_set = 0;
    g_slow_stop = 0; g_slow_gain = 1.0f;
    slice_reset_all();
    g_pitch_cur = 1.0f;
    g_speed = 1.0f; g_speed_cur = 1.0f;
    // Start the new song at the current targets, not the previous song's
    // (possibly ducked) smoothed gains.
    g_band_cur = g_band_gain; g_guitar_cur = g_guitar_gain; g_volume_cur = g_volume;
    if (g_audio_dev) SDL_UnlockAudioDevice(g_audio_dev);
    return (int32_t)((uint64_t)frames * 1000u / AUDIO_SR);
}

void gh_audio_play(float offset_ms) {
    if (!g_audio_dev) open_audio();
    if (g_audio_dev) SDL_LockAudioDevice(g_audio_dev);
    // A negative offset is a wait before the music.
    g_clock_set = 0;
    g_wait = offset_ms < 0.0f ? -(double)offset_ms * (double)AUDIO_SR / 1000.0 : 0.0;
    g_pos = (double)offset_ms * (double)AUDIO_SR / 1000.0;
    if (g_pos < 0.0) g_pos = 0.0;
    if (g_pos >= (double)g_frames) g_pos = 0.0;
    g_guitar_pos = g_pos;
    slice_reset_all();
    g_pitch_cur = 1.0f;
    g_speed_cur = g_speed;
    g_slow_stop = 0; g_slow_gain = 1.0f;
    g_loop = 0;
    g_playing = 1;
    if (g_audio_dev) SDL_UnlockAudioDevice(g_audio_dev);
}

// Start (or re-seek) a looped section at `offset_ms` inside [start,end):
// practice pause-resume and section-restart seeks land on Blood's
// practice clock (gh_stat 98) instead of always restarting the section.
// The speed ratio snaps to its target here (playback restarts at the
// seek point); mid-playback speed changes ramp via SPEED_ALPHA instead.
void gh_audio_play_loop_at(float start_ms, float end_ms, float offset_ms) {
    if (!g_audio_dev) open_audio();
    if (g_audio_dev) SDL_LockAudioDevice(g_audio_dev);
    g_loop_start = (double)start_ms * (double)AUDIO_SR / 1000.0;
    g_loop_end = (double)end_ms * (double)AUDIO_SR / 1000.0;
    if (g_loop_start < 0.0) g_loop_start = 0.0;
    if (g_loop_end > (double)g_frames) g_loop_end = (double)g_frames;
    if (g_loop_end <= g_loop_start) { g_loop_start = 0.0; g_loop_end = (double)g_frames; }
    double off = (double)offset_ms * (double)AUDIO_SR / 1000.0;
    if (off < g_loop_start || off >= g_loop_end) off = g_loop_start;
    g_clock_set = 0;
    g_wait = 0.0;
    g_pos = off;
    g_guitar_pos = off;
    slice_reset_all();
    g_pitch_cur = 1.0f;
    g_speed_cur = g_speed;
    g_slow_stop = 0; g_slow_gain = 1.0f;
    g_loop = 1;
    g_playing = 1;
    if (g_audio_dev) SDL_UnlockAudioDevice(g_audio_dev);
}

void gh_audio_play_loop(float start_ms, float end_ms) {
    gh_audio_play_loop_at(start_ms, end_ms, start_ms);
}

void gh_audio_stop(void) {
    if (g_audio_dev) SDL_LockAudioDevice(g_audio_dev);
    g_clock_set = 0;
    g_playing = 0;
    g_loop = 0;
    g_slow_stop = 0; g_slow_gain = 1.0f;
    // A stop (pause/results/suppression) also silences a preview
    // crossfade tail instead of letting it play out under the stop.
    g_fade.active = 0;
    g_fade_in_env = 1.0f;
    g_fade_in_step = 0.0f;
    if (g_audio_dev) SDL_UnlockAudioDevice(g_audio_dev);
}

// Lose slow-music: decay the stem varispeed toward a halt over
// ~2 s (game.dtb slow_music / LOSE_MUSIC_SLOW_SEC) instead of the
// hard stop at the results transition. No-op when nothing plays.
void gh_audio_slow_stop(int on) {
    if (g_audio_dev) SDL_LockAudioDevice(g_audio_dev);
    if (on && g_playing) {
        g_slow_stop = 1;
        g_loop = 0;
    } else if (!on) {
        g_slow_stop = 0;
        g_slow_gain = 1.0f;
    }
    if (g_audio_dev) SDL_UnlockAudioDevice(g_audio_dev);
}

float gh_audio_pos_ms(void) {
    static double shown = 0.0, shown_at = 0.0; // what the game saw last, and when
    static int following = 0;
    if (g_audio_dev) SDL_LockAudioDevice(g_audio_dev);
    double now = gh_host_now_exact();
    double from = g_clock_from, to = g_clock_to, since = now - g_clock_at;
    // Report the last position even when stopped/finished: the game loop
    // uses it for pause capture and for end-of-song detection (a finished
    // song must still report ~its full length, not 0).
    double pos = song_position();
    double rate = (g_wait > 0.0 ? 1.0 : (double)g_speed_cur) * (double)AUDIO_SR / 1000.0; // source frames a ms
    int run = g_playing && g_clock_set && to > from;
    if (g_audio_dev) SDL_UnlockAudioDevice(g_audio_dev);
    if (run) {
        // Follow real time and lean towards where the position is due.
        double due = from + since * rate;
        if (due > to) due = to;
        double next = shown + (now - shown_at) * rate;
        double off = due - next;
        if (!following || off > 40.0 * rate || off < -40.0 * rate) next = due;
        else if ((next += off * 0.05) < shown) next = shown;
        pos = next;
    }
    following = run;
    shown = pos;
    shown_at = now;
    return (float)(pos * 1000.0 / (double)AUDIO_SR);
}

void gh_audio_set_gain(float g) { g_guitar_gain = g; }
void gh_audio_set_band_gain(float g) { g_band_gain = g; }
void gh_audio_set_volume(float v) { g_volume = v; }
void gh_audio_set_sfx_gain(float g) { g_sfx_gain = g; }

// Playback-rate ratio for the lead stem only (1.0 = unbent). Written
// once per frame from gh_whammy_pitch; the callback smooths toward it.
void gh_audio_set_whammy_pitch(float ratio) {
    if (ratio < 0.5f) ratio = 0.5f;
    if (ratio > 2.0f) ratio = 2.0f;
    g_pitch = ratio;
}

// Practice varispeed ratio for BOTH stems (1.0 = full speed). Written
// once per frame from gh_stat 95 (practice_speed/100 in a practice run,
// 1.0 otherwise); the callback ramps g_speed_cur toward it per sample.
void gh_audio_set_practice_speed(float ratio) {
    if (ratio < 0.25f) ratio = 0.25f;
    if (ratio > 1.5f) ratio = 1.5f;
    g_speed = ratio;
}

// Practice pitch correction (goal-practicepitch): mirrors the original
// sound.dtb pitch_correct tuning (FUN_00121378: slice_frames=3,
// attack/release 5 ms, linear_*=FALSE) consumed by FUN_001224f0
// (track pitch = 1/speed) + FUN_00121ce0 (stream re-slice every
// slice_frames ticks). Written once per frame from main.c (gh_stat
// 52-56 + 136; the linear flags arrive already converted to actual
// linear mode, i.e. stored-flag==0). When enabled and the practice
// tempo is not 1.0, the callback renders both stems through the
// slice engine below: source rate = tempo x (1/tempo) = 1.0 for the
// band (pitch preserved, tempo slowed by slice repeats/drops at each
// hop boundary, crossfaded over the attack/release envelope) and
// = whammy ratio for the guitar. Speed-ratio changes are smoothed
// with the same attack/release envelope (exponential one-pole with
// tau = attack/release ms, or constant-rate when linear). The chart
// clock g_pos always advances at the (smoothed) tempo, so song
// position/loop sync is identical to varispeed mode.
void gh_audio_set_practice_pitch_correct(int enabled, int slice_frames, float attack_ms, float release_ms, int linear_attack, int linear_release) {
    g_pitch_correct = enabled ? 1 : 0;
    if (slice_frames < 1) slice_frames = 1;
    if (slice_frames > 16) slice_frames = 16;
    // Hop between slice restarts: slice_frames ticks of the original
    // 60 Hz update cadence (735 samples), quartered for lower latency
    // (551 samples ~ 12.5 ms at the shipped slice_frames=3).
    int hop = slice_frames * (AUDIO_SR / 60) / 4;
    if (hop < 128) hop = 128;
    if (hop > 2048) hop = 2048;
    g_slice_hop = hop;
    if (attack_ms < 0.0f) attack_ms = 0.0f;
    if (attack_ms > 1000.0f) attack_ms = 1000.0f;
    if (release_ms < 0.0f) release_ms = 0.0f;
    if (release_ms > 1000.0f) release_ms = 1000.0f;
    g_env_attack_ms = attack_ms;
    g_env_release_ms = release_ms;
    g_env_linear_attack = linear_attack ? 1 : 0;
    g_env_linear_release = linear_release ? 1 : 0;
}

// Stereo option off: downmix L/R to mono in the callback (paired with
// the mono master gain in Blood, sound.dtb master_volume_mono -4 dB).
void gh_audio_set_mono(int mono) { g_mono = mono ? 1 : 0; }

// Decode an OGG into stereo 44100 Hz s16 (linear resample when needed).
static int load_sfx_pcm(const char *path, int16_t **out, uint64_t *out_frames) {
    int ch = 0, sr = 0;
    short *pcm = NULL;
    int n = stb_vorbis_decode_filename(path, &ch, &sr, &pcm);
    if (n <= 0 || !pcm || sr <= 0 || (ch != 1 && ch != 2)) { free(pcm); return 0; }
    uint64_t frames = (uint64_t)n;
    if (sr == AUDIO_SR) {
        int16_t *buf = (int16_t *)calloc((size_t)frames * 2, sizeof(int16_t));
        if (!buf) { free(pcm); return 0; }
        if (ch == 2) {
            memcpy(buf, pcm, (size_t)frames * 2 * sizeof(int16_t));
        } else {
            for (uint64_t i = 0; i < frames; i++) { buf[i * 2] = pcm[i]; buf[i * 2 + 1] = pcm[i]; }
        }
        free(pcm);
        *out = buf;
        *out_frames = frames;
        return 1;
    }
    uint64_t oframes = frames * (uint64_t)AUDIO_SR / (uint64_t)sr;
    if (oframes == 0) { free(pcm); return 0; }
    int16_t *buf = (int16_t *)calloc((size_t)oframes * 2, sizeof(int16_t));
    if (!buf) { free(pcm); return 0; }
    for (uint64_t i = 0; i < oframes; i++) {
        double src = (double)i * (double)sr / (double)AUDIO_SR;
        uint64_t p = (uint64_t)src;
        double fr = src - (double)p;
        if (p + 1 >= frames) p = frames - 1;
        uint64_t im1 = p > 0 ? p - 1 : 0;
        uint64_t ip2 = p + 2 < frames ? p + 2 : frames - 1;
        for (int c = 0; c < 2; c++) {
            int sc = (ch == 2) ? c : 0;
            double s0 = pcm[im1 * (uint64_t)ch + sc];
            double s1 = pcm[p * (uint64_t)ch + sc];
            double s2 = (p + 1 < frames) ? pcm[(p + 1) * (uint64_t)ch + sc] : s1;
            double s3 = pcm[ip2 * (uint64_t)ch + sc];
            double v = cubic_interp(s0, s1, s2, s3, fr);
            if (v > 32767.0) v = 32767.0;
            if (v < -32768.0) v = -32768.0;
            buf[i * 2 + c] = (int16_t)v;
        }
    }
    free(pcm);
    *out = buf;
    *out_frames = oframes;
    return 1;
}

static int sfx_find_file(const char *name) {
    for (int i = 0; i < g_sfx_files_n; i++) {
        if (!strcmp(g_sfx_files[i].name, name)) return i;
    }
    return -1;
}

// Play an SFX file (`path`) under cache key `name`. Missing/undecodable
// files are remembered and silent. Safe before gh_host_init/audio open?
// The cache needs no device; voices only sound once the callback runs.
// fade_ms > 0 ramps the voice envelope in (and out on stop) over that
// span (synth.dtb fade_rate 1.0 = 1000 ms for music/crowd loops);
// loop_start_ms/loop_end_ms bound the loop window (venue-dtb
// encore_outro loop_ms), 0/0 = whole file; pan is -1..1.
void gh_sfx_play_ex(const char *name, const char *path, float gain, int loop,
                    int fade_ms, uint32_t loop_start_ms, uint32_t loop_end_ms,
                    float pan) {
    if (!name || !path) return;
    int idx = sfx_find_file(name);
    if (idx >= 0 && g_sfx_files[idx].failed) return;
    if (idx < 0) {
        int16_t *pcm = NULL;
        uint64_t frames = 0;
        if (!load_sfx_pcm(path, &pcm, &frames)) {
            // Running from the repo root instead of port/: retry once
            // under the port/-prefixed spelling of the same path.
            char alt[1200];
            if (!strncmp(path, "web/data/sfx/", 13)) {
                snprintf(alt, sizeof(alt), "port/%s", path);
                load_sfx_pcm(alt, &pcm, &frames);
            }
        }
        if (g_audio_dev) SDL_LockAudioDevice(g_audio_dev);
        idx = sfx_find_file(name);
        if (idx < 0 && g_sfx_files_n < SFX_MAX_FILES) {
            idx = g_sfx_files_n++;
            snprintf(g_sfx_files[idx].name, sizeof(g_sfx_files[idx].name), "%s", name);
            g_sfx_files[idx].pcm = pcm;
            g_sfx_files[idx].frames = frames;
            g_sfx_files[idx].failed = (pcm == NULL);
        }
        if (idx >= 0 && !g_sfx_files[idx].failed && g_sfx_files[idx].pcm != pcm) {
            // Another entry won the race; drop the duplicate decode.
            free(pcm); pcm = NULL;
        }
        if (g_audio_dev) SDL_UnlockAudioDevice(g_audio_dev);
        if (idx < 0) { free(pcm); return; }
        if (g_sfx_files[idx].failed) {
            fprintf(stderr, "gh_sfx_play: missing/undecodable %s (silent)\n", path);
            return;
        }
        if (g_sfx_files[idx].pcm != pcm) { /* pre-existing entry; ours unused */ }
    }
    if (idx < 0 || g_sfx_files[idx].failed) return;
    if (g_audio_dev) SDL_LockAudioDevice(g_audio_dev);
    {
        int16_t *pcm = g_sfx_files[idx].pcm;
        uint64_t frames = g_sfx_files[idx].frames;
        double ls = (double)loop_start_ms * (double)AUDIO_SR / 1000.0;
        double le = (double)loop_end_ms * (double)AUDIO_SR / 1000.0;
        if (pcm && frames > 0) {
            if (ls >= (double)frames) ls = 0.0;
            if (le <= ls || le > (double)frames) le = 0.0;
        }
        float step = fade_ms > 0
            ? 1.0f / ((float)fade_ms * (float)g_out_sr / 1000.0f) : 0.0f;
        if (loop) {
            // Same-file loop already sounding (crowd Good<->Peak is
            // one file at two gains; a stop+start pair lands here
            // with the old voice fading out): retarget that voice
            // instead of ignoring the start (old gain stuck) or
            // starting a second copy of the file. The bed keeps its
            // playback position and only its gain ramps (gain_cur
            // smoothing in the callback), so crowd transitions no
            // longer restart the ambience file mid-crossfade.
            for (int v = 0; v < SFX_MAX_VOICES; v++) {
                SfxVoice *voice = &g_sfx_voices[v];
                if (voice->active && voice->loop && voice->file_idx == idx) {
                    voice->fade_out = 0;
                    voice->gain = gain;
                    voice->pan = pan;
                    voice->loop_start = ls;
                    voice->loop_end = le;
                    if (fade_ms > 0) {
                        voice->env_step = step;
                    }
                    // fade_ms == 0 on a revive: keep the existing
                    // envelope/step so a mid-fade voice ramps back at
                    // its old rate instead of jumping to full.
                    if (g_audio_dev) SDL_UnlockAudioDevice(g_audio_dev);
                    return;
                }
            }
        }
        // Voice allocation: first free slot, else steal -- oldest
        // one-shot first (a dropped miss/star cue is the worst
        // outcome), then the oldest fading loop, then the oldest
        // loop. Stealing cuts the victim instantly; it only happens
        // when all 16 voices are genuinely busy.
        int slot = -1;
        for (int v = 0; v < SFX_MAX_VOICES; v++) {
            if (!g_sfx_voices[v].active) { slot = v; break; }
        }
        if (slot < 0) {
            uint32_t best = 0xFFFFFFFFu;
            for (int pass = 0; pass < 3 && slot < 0; pass++) {
                for (int v = 0; v < SFX_MAX_VOICES; v++) {
                    SfxVoice *voice = &g_sfx_voices[v];
                    if (!voice->active) continue;
                    if (pass == 0 && voice->loop) continue;
                    if (pass == 1 && !(voice->fade_out && voice->loop)) continue;
                    if (voice->seq < best) { best = voice->seq; slot = v; }
                }
            }
        }
        if (slot >= 0) {
            SfxVoice *voice = &g_sfx_voices[slot];
            voice->file_idx = idx;
            voice->pos = ls;
            voice->gain = gain;
            voice->gain_cur = gain;
            voice->pan = pan;
            voice->loop = loop;
            voice->active = 1;
            voice->loop_start = ls;
            voice->loop_end = le;
            voice->fade_out = 0;
            voice->seq = ++g_sfx_seq;
            if (fade_ms > 0) {
                voice->env = 0.0f;
                voice->env_step = step;
            } else {
                voice->env = 1.0f;
                voice->env_step = 0.0f;
            }
        }
    }
    if (g_audio_dev) SDL_UnlockAudioDevice(g_audio_dev);
}

void gh_sfx_play(const char *name, const char *path, float gain, int loop) {
    gh_sfx_play_ex(name, path, gain, loop, 0, 0, 0, 0.0f);
}

void gh_sfx_stop(const char *name) {
    if (!name) return;
    int idx = sfx_find_file(name);
    if (idx < 0) return;
    if (g_audio_dev) SDL_LockAudioDevice(g_audio_dev);
    for (int v = 0; v < SFX_MAX_VOICES; v++) {
        if (g_sfx_voices[v].active && g_sfx_voices[v].loop && g_sfx_voices[v].file_idx == idx) {
            // Fading voices ramp out over their fade span (no click);
            // plain voices stop immediately as before.
            if (g_sfx_voices[v].env_step > 0.0f) {
                g_sfx_voices[v].fade_out = 1;
            } else {
                g_sfx_voices[v].active = 0;
            }
        }
    }
    if (g_audio_dev) SDL_UnlockAudioDevice(g_audio_dev);
}

// Stop every active tutorial backing loop (tutorial102/202/205 cache
// keys): SFX_TUTORIAL_BACKING_STOP from the lesson detail lifecycle.
void gh_sfx_stop_tutorial_backing(void) {
    if (g_audio_dev) SDL_LockAudioDevice(g_audio_dev);
    for (int v = 0; v < SFX_MAX_VOICES; v++) {
        SfxVoice *voice = &g_sfx_voices[v];
        if (!voice->active) continue;
        const char *n = g_sfx_files[voice->file_idx].name;
        if (!strcmp(n, "tutorial102") || !strcmp(n, "tutorial202") || !strcmp(n, "tutorial205") || !strcmp(n, "bkgd_hum")) {
            voice->active = 0;
        }
    }
    if (g_audio_dev) SDL_UnlockAudioDevice(g_audio_dev);
}

// Stop every active tutorial VO one-shot (`tutorial/...` cache keys):
// the lesson-detail back-out event (SFX_TUTORIAL_STOP) and the pre-play
// stop in training_activate both land here. Cached files stay loaded.
void gh_sfx_stop_tutorial(void) {
    if (g_audio_dev) SDL_LockAudioDevice(g_audio_dev);
    for (int v = 0; v < SFX_MAX_VOICES; v++) {
        SfxVoice *voice = &g_sfx_voices[v];
        if (!voice->active) continue;
        if (!strncmp(g_sfx_files[voice->file_idx].name, "tutorial/", 9)) {
            voice->active = 0;
        }
    }
    if (g_audio_dev) SDL_UnlockAudioDevice(g_audio_dev);
}
