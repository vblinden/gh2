#define SDL_MAIN_HANDLED
#include <SDL.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "song_data.h"
#include "tutorial_vo_ids.h"
#include "stage_threads.h"

uint32_t gh_size(void);
void gh_init(void *g);
uint32_t gh_load_ui(void *g, const uint8_t *data, size_t len);
void gh_load_band(void *g, const uint8_t *data, size_t len);
uint32_t gh_tick(void *g, const uint8_t *charts, size_t charts_len, uint32_t time_ms, uint32_t dt_ms, uint32_t input, int32_t mx, int32_t my);
uint32_t gh_tick_multi(void *g, const uint8_t *charts, size_t charts_len, uint32_t time_ms, uint32_t dt_ms, uint32_t input, uint32_t input_p2, int32_t mx, int32_t my);
void gh_audio_ready(void *g, uint32_t len_ms);
uint32_t gh_guitar_gain(const void *g);
uint32_t gh_band_gain(const void *g);
uint32_t gh_audio_gain(const void *g);
uint32_t gh_save_size(void);
uint32_t gh_save_serialize(const void *g, uint8_t *out, size_t cap);
uint32_t gh_save_load(void *g, const uint8_t *data, size_t len);
uint32_t gh_save_ack(void *g, uint32_t result);
uint32_t gh_text_input(void *g, uint32_t code);
uint32_t gh_set_lockout_off(void *g, uint32_t on);
int32_t gh_host_text_next(void);
double gh_host_now_exact(void);
void gh_host_pace(void);
uint32_t gh_debug_start_song(void *g, const uint8_t *charts, size_t len, uint32_t song, uint32_t diff);

uint32_t gh_fx_gain(const void *g);
uint32_t gh_whammy_pitch(const void *g);
uint32_t gh_audio_sfx_count(const void *g);
uint32_t gh_audio_sfx_id(const void *g, uint32_t i);
uint32_t gh_audio_sfx_drain(void *g, uint32_t n);
uint32_t gh_stat(const void *g, uint32_t which);

uint32_t gh_host_init(void);
uint32_t gh_host_poll(void);
uint32_t gh_host_input(void);
uint32_t gh_host_input_p2(void);
int32_t gh_host_mouse_x(void);
int32_t gh_host_mouse_y(void);
uint32_t gh_host_now_ms(void);
void gh_host_present(const uint32_t *fb, size_t pixels);
uint32_t gh_host_shot_frame(void);
void gh_host_save_shot(const uint32_t *fb, size_t pixels);
void gh_host_shutdown(void);
int32_t gh_audio_load(int key, const char *const layers[4], const char *const mix[4], int fade_ms);
void gh_audio_play(float offset_ms);
void gh_audio_play_loop(float start_ms, float end_ms);
void gh_audio_play_loop_at(float start_ms, float end_ms, float offset_ms);
void gh_audio_stop(void);
void gh_audio_slow_stop(int on);
float gh_audio_pos_ms(void);
void gh_audio_set_gain(float g);
void gh_audio_set_band_gain(float g);
void gh_audio_set_volume(float v);
void gh_audio_set_sfx_gain(float g);
void gh_audio_set_whammy_pitch(float ratio);
void gh_audio_set_practice_speed(float ratio);
void gh_sfx_play(const char *name, const char *path, float gain, int loop);
void gh_sfx_play_ex(const char *name, const char *path, float gain, int loop,
                    int fade_ms, uint32_t loop_start_ms, uint32_t loop_end_ms,
                    float pan);
void gh_audio_set_practice_pitch_correct(int enabled, int slice_frames, float attack_ms, float release_ms, int linear_attack, int linear_release);
void gh_audio_set_mono(int mono);
void gh_sfx_stop(const char *name);
void gh_sfx_stop_tutorial(void);
void gh_sfx_stop_tutorial_backing(void);

static uint8_t *read_all(const char *path, size_t *out_len) {
    FILE *f = fopen(path, "rb");
    if (!f) return NULL;
    fseek(f, 0, SEEK_END);
    long sz = ftell(f);
    fseek(f, 0, SEEK_SET);
    if (sz <= 0) { fclose(f); return NULL; }
    uint8_t *buf = (uint8_t *)malloc((size_t)sz);
    if (!buf) { fclose(f); return NULL; }
    if (fread(buf, 1, (size_t)sz, f) != (size_t)sz) { free(buf); fclose(f); return NULL; }
    fclose(f);
    *out_len = (size_t)sz;
    return buf;
}

// Tutorial backing stems (gh_stat 143 slot; tools/build_tutorial_data.py
// decodes tutorialXXX_band/guitar.ogg like regular songs).
static const char *TUT_BACKINGS[9] = {"tutorial102", "tutorial103", "tutorial104",
                                      "tutorial105", "tutorial202", "tutorial203",
                                      "tutorial204", "tutorial205", "tutorial206"};

// Career save file (gh.career_state "GH2S" format): GH2_SAVE env override,
// default gh2_save.bin in the cwd (run from port/ like the assets).
static const char *save_path(void) {
    const char *p = getenv("GH2_SAVE");
    return (p && *p) ? p : "gh2_save.bin";
}

static void save_now(const void *g, uint8_t *buf, size_t cap) {
    if (!buf || !cap) return;
    uint32_t len = gh_save_serialize(g, buf, cap);
    if (!len || len > cap) return;
    FILE *f = fopen(save_path(), "wb");
    if (!f) return;
    fwrite(buf, 1, len, f);
    fclose(f);
}

// Load a song (or tutorial backing, key TUT_KEY + gh_stat 143 slot) without
// waiting: see gh_audio_load. A song with four-layer files (tools/build_audio.py
// --layers: <id>_drums/_guitar/_bass/_rhythm.ogg) uses those, else its two-stem
// mix (<id>_band/_guitar.ogg). The layers carry the disc channel vols/pans baked
// in, and the host applies the same bus gains/rates per role
// (gh.audio_events.stem_*). GH2_LAYERS=0 forces two-stem.
#define TUT_KEY 1000
static int32_t load_song(int key, int fade_ms) {
    static const char *const ROLES[4] = {"drums", "guitar", "bass", "rhythm"};
    int tut = key >= TUT_KEY;
    if (tut ? key >= TUT_KEY + 9 : key < 0 || key >= GH2_SONG_COUNT) return 0;
    const char *id = tut ? TUT_BACKINGS[key - TUT_KEY] : SONG_IDS[key];
    const char *dir = getenv("GH2_AUDIO_DIR") ? getenv("GH2_AUDIO_DIR") : "web/data/audio/";
    const char *off = getenv("GH2_LAYERS");
    char band[1024], path[4][1024];
    const char *layers[4] = {NULL}, *mix[4] = {NULL};
    snprintf(band, sizeof(band), "%s%s_band.ogg", dir, id);
    for (int i = 0; i < 4; i++) {
        snprintf(path[i], sizeof(path[i]), "%s%s_%s.ogg", dir, id, ROLES[i]);
        if (!tut && !(off && !strcmp(off, "0"))) layers[i] = path[i];
    }
    mix[0] = band;
    mix[1] = path[1];
    return gh_audio_load(key, layers, mix, fade_ms);
}

// ---- SFX events (audio-engine + real SFX integration) -------------------
// Mirror of gh.audio_events.sfx_name in port/src/audio_events.blood and
// SFX_EVENTS in port/web/main.js: id -> real file basename under the SFX
// dir (`<name>.ogg`, from tools/build_sfx_assets.py / sfx_meta.blood),
// per-event gain, loop flag. Stop IDs reference the base loop name and
// never load a file. Missing files stay silent (host.c caches the
// failure). Dynamic crowd IDs 100..131 (start) / 200..231 (stop) encode
// venue*4+state and resolve to `<venue>_crowd_<state>` generatively
// (same arrays as sfx_name in audio_events.blood). See
// docs/audio_sfx_integration.md.
// fade_ms: loop envelope ramp (synth.dtb fade_rate 1.0 = 1000 ms for
// music/crowd/panel loops; 0 = immediate, e.g. the star-power swell).
// pan: per-event stereo pan -1..1 from sfx_pan_centi (0 = centre).
typedef struct { uint32_t id; const char *name; float gain; int loop; int stop; int fade_ms; float pan; } SfxEvent;
// Gains mirror gh.audio_events.sfx_gain_milli (permille / 1000): menu cues
// softened off the old flat 0.9, miss/streak cues kept clear of the stems,
// star sparkle/loop follow the manifest layer volumes, crowd bed subtle.
static const SfxEvent SFX_EVENTS[] = {
    {1, "button_toggle1", 0.55f, 0, 0, 0, 0.0f},
    {2, "button_select1", 0.6f, 0, 0, 0, 0.0f},
    {3, "button_back1", 0.6f, 0, 0, 0, 0.0f},
    {4, "sp_gemhit_elec1", 0.45f, 0, 0, 0, 0.0f}, // measured: file RMS -21 dBFS, so 0.25 sat ~21 dB under the stems during star power; 0.45 keeps the sparkle audible (host-side boost over the 250 permille bank-layer value)
    {5, "miss_chink4", 0.85f, 0, 0, 0, 0.0f},
    {6, "miss_chink5", 0.8f, 0, 0, 0, 0.0f},
    {7, "sp_available", 0.65f, 0, 0, 0, 0.25f},
    {8, "sp_deployed", 0.6f, 0, 0, 0, 0.0f},
    {9, "sp_depleted", 0.75f, 0, 0, 0, 0.25f},
    {10, "button_back1", 0.6f, 0, 0, 0, 0.0f},
    {11, "button_select1", 0.6f, 0, 0, 0, 0.0f},
    {12, "song_lose1", 0.72f, 0, 0, 0, 0.0f},
    {13, "flush", 0.65f, 0, 0, 0, 0.0f},
    {14, "slider_crowd1", 0.45f, 0, 0, 0, 0.0f},
    {15, "track_exp", 0.6f, 0, 0, 0, 0.0f},
    {16, "button_error", 0.65f, 0, 0, 0, 0.0f},
    {17, "button_play1", 0.7f, 0, 0, 0, 0.0f},
    {18, "slider_band1", 0.65f, 0, 0, 0, 0.0f},
    {19, "slider_gtr1", 0.65f, 0, 0, 0, 0.0f},
    {20, "meta_crowdlp1", 0.24f, 1, 0, 1000, 0.0f},
    {21, "meta_crowdlp1", 0.0f, 0, 1, 0, 0.0f},
    {22, "sp_deploystart", 0.4f, 1, 0, 0, 0.0f},
    {23, "sp_deploystart", 0.0f, 0, 1, 0, 0.0f},
    {24, "slider_crowd1", 0.5f, 0, 0, 0, 0.0f},
    {25, "metaloop1_warpigs", 0.501f, 1, 0, 1000, 0.0f},
    {26, "metaloop1_warpigs", 0.0f, 0, 1, 0, 0.0f},
    {27, "streak_broken_2x", 0.4f, 0, 0, 0, 0.0f},
    {28, "streak_broken_3x", 0.5f, 0, 0, 0, 0.0f},
    {29, "streak_broken_4x", 0.65f, 0, 0, 0, 0.0f},
    {30, "tutorial/eng/v10001", 0.9f, 0, 0, 0, 0.0f},
    // g3-audioevents gameplay additions (Blood gains 790/250/800
    // permille in audio_events.blood; the gemhit sparkles carry the
    // same measured host boost as ID 4 above -- file RMS ~-21 dBFS
    // sits ~21 dB under full stems at 0.25, peaks are short ticks).
    {31, "sp_awarded1", 0.79f, 0, 0, 0, 0.0f},
    {32, "sp_awarded2", 0.79f, 0, 0, 0, 0.0f},
    {33, "sp_awarded3", 0.79f, 0, 0, 0, 0.0f},
    {34, "sp_awarded4", 0.79f, 0, 0, 0, 0.0f},
    {35, "sp_gemhit1", 0.45f, 0, 0, 0, 0.0f},
    {36, "sp_gemhit2", 0.45f, 0, 0, 0, 0.0f},
    {37, "sp_gemhit3", 0.45f, 0, 0, 0, 0.0f},
    {38, "sp_gemhit4", 0.45f, 0, 0, 0, 0.0f},
    {39, "meter_slide", 0.8f, 0, 0, 0, 0.0f},
    {40, "tutorial/eng/v10101", 0.9f, 0, 0, 0, 0.0f},
    {41, "tutorial/eng/v10201", 0.9f, 0, 0, 0, 0.0f},
    {42, "tutorial/eng/v10301", 0.9f, 0, 0, 0, 0.0f},
    {43, "tutorial/eng/v10401", 0.9f, 0, 0, 0, 0.0f},
    {44, "tutorial/eng/v10501", 0.9f, 0, 0, 0, 0.0f},
    {45, "tutorial/eng/v10601", 0.9f, 0, 0, 0, 0.0f},
    {46, "tutorial/eng/v20101", 0.9f, 0, 0, 0, 0.0f},
    {47, "tutorial/eng/v20103", 0.9f, 0, 0, 0, 0.0f},
    {48, "tutorial/eng/v20201", 0.9f, 0, 0, 0, 0.0f},
    {49, "tutorial/eng/v20301", 0.9f, 0, 0, 0, 0.0f},
    {50, "tutorial/eng/v30101", 0.9f, 0, 0, 0, 0.0f},
    {51, "tutorial/eng/v30201", 0.9f, 0, 0, 0, 0.0f},
    {52, "tutorial/eng/v30301", 0.9f, 0, 0, 0, 0.0f},
    {53, "tutorial/eng/v30401", 0.9f, 0, 0, 0, 0.0f},
    {55, "credits", 0.501f, 1, 0, 1000, 0.0f},
    {56, "credits", 0.0f, 0, 1, 0, 0.0f},
    {57, "bkgd_music", 0.5f, 1, 0, 1000, 0.0f},
    {58, "bkgd_music", 0.0f, 0, 1, 0, 0.0f},
    {59, "postshow_loop", 0.6f, 1, 0, 1000, 0.0f},
    {60, "postshow_loop", 0.0f, 0, 1, 0, 0.0f},
    {61, "wingame", 0.794f, 1, 0, 1000, 0.0f},
    {62, "wingame", 0.0f, 0, 1, 0, 0.0f},
    {63, "tuning_complete", 0.9f, 0, 0, 0, 0.0f},
    {64, "tutorial102", 0.35f, 1, 0, 1000, 0.0f},
    {65, "tutorial202", 0.35f, 1, 0, 1000, 0.0f},
    {66, "tutorial205", 0.35f, 1, 0, 1000, 0.0f},
    {68, "track_unfurl", 0.6f, 0, 0, 0, 0.0f},
    {69, "track_exp", 0.6f, 0, 0, 0, 0.0f},
    {76, "bkgd_hum", 0.126f, 1, 0, 1000, 0.0f},
    {77, "bkgd_hum", 0.0f, 0, 1, 0, 0.0f},
    {78, "s19901", 0.8f, 0, 0, 0, 0.0f},
    {79, "s19902", 0.8f, 0, 0, 0, 0.0f},
    {70, "meta_people1", 0.35f, 0, 0, 0, 0.0f},
    {71, "meta_people2", 0.35f, 0, 0, 0, 0.0f},
    {72, "meta_people3", 0.35f, 0, 0, 0, 0.0f},
    {73, "meta_people4", 0.35f, 0, 0, 0, 0.0f},
    {74, "meta_people5", 0.35f, 0, 0, 0, 0.0f},
    {75, "meta_people6", 0.35f, 0, 0, 0, 0.0f},
    {76, "bkgd_hum", 0.126f, 1, 0, 1000, 0.0f},
    {77, "bkgd_hum", 0.0f, 0, 1, 0, 0.0f},
};

// Dynamic crowd-loop ranges (mirror of audio_events CROWD_STATE_*).
// CROWD_GAIN[venue][state] mirrors crowd_loop_gain_milli: the venue dtb
// stream volume (docs/sfx_audio_manifest.md crowd table) plus the
// sound.dtb crowd_volume -2 dB, as a linear gain. A subtle bed under
// the stems (0.158..0.398) instead of the old flat per-state gains.
static const char *CROWD_VENUES[8] = {"battle", "small1", "small2", "big",
                                      "theatre", "fest", "arena", "stone"};
static const char *CROWD_STATES[4] = {"danger", "poor", "norm", "good"};
static const float CROWD_GAIN[8][4] = {
    {0.398f, 0.335f, 0.282f, 0.282f}, // battle   (-6, -7.5, -9, -9 dB)
    {0.282f, 0.282f, 0.211f, 0.282f}, // small1   (-9, -9, -11.5, -9)
    {0.237f, 0.299f, 0.200f, 0.299f}, // small2   (-10.5, -8.5, -12, -8.5)
    {0.237f, 0.237f, 0.158f, 0.237f}, // big      (-10.5, -10.5, -14, -10.5)
    {0.237f, 0.237f, 0.200f, 0.282f}, // theatre  (-10.5, -10.5, -12, -9)
    {0.200f, 0.200f, 0.200f, 0.282f}, // fest     (-12, -12, -12, -9)
    {0.200f, 0.200f, 0.200f, 0.200f}, // arena    (-12 x4)
    {0.237f, 0.237f, 0.158f, 0.237f}, // stone    (-10.5, -10.5, -14, -10.5)
};

static int crowd_name_for(uint32_t id, char *buf, size_t bn, int *is_stop) {
    uint32_t ix;
    if (id >= 100 && id < 132) { ix = id - 100; *is_stop = 0; }
    else if (id >= 200 && id < 232) { ix = id - 200; *is_stop = 1; }
    else return 0;
    snprintf(buf, bn, "%s_crowd_%s", CROWD_VENUES[ix / 4], CROWD_STATES[ix % 4]);
    return 1;
}

// Dynamic metamusic / encore / crowd-intro ranges (mirror of
// gh.audio_events): metaloop starts 300..308 / stops 400..408
// (synth.dtb order, -6 dB, 1 s fades), encore intro 500..507/600..607,
// crowd intro one-shots 700..707 (venue intro volume + crowd bus),
// encore outro 800..807/900..807 with the venue-dtb loop_ms windows.
static const char *METALOOP_NAMES[9] = {
    "metaloop1_warpigs", "metaloop2_psycho", "metaloop3_whowas",
    "metaloop_artillery", "metaloop_crowns", "metaloop_ftk",
    "metaloop_hoods", "metaloop_rawdog", "metaloop_voivod",
};
// Venue crowd-intro gains: intro vol (battle/small1/big/theatre/fest/
// arena -8, small2 0, stone -4.5 dB) + crowd_volume -2 dB, linear.
static const float CROWD_INTRO_GAIN[8] = {
    0.316f, 0.316f, 0.794f, 0.316f, 0.316f, 0.316f, 0.316f, 0.473f,
};
// Crowd Peak gains (venue-dtb Peak volume + crowd bus -2 dB, linear;
// mirrors gh.audio_events.crowd_peak_gain_milli): battle/small1 -6,
// small2/theatre -7, big/fest/stone -8, arena -10.5 dB Peak.
static const float CROWD_PEAK_GAIN[8] = {
    0.398f, 0.398f, 0.354f, 0.316f, 0.354f, 0.316f, 0.237f, 0.316f,
};
// Crowd reaction one-shots (venue-bank crowd_upto_*/dnto_* samples):
// IDs 132+venue*6+kind; gains mirror CROWD_REACTION_GAIN_MILLI
// (cue layer vol + crowd bus). Kinds: upto_poor, upto_norm,
// upto_good, dnto_danger, dnto_poor, dnto_norm.
static const char *CROWD_REACTION_PREFIX[8] = {
    "crowd_v1_", "crowd_v2_", "crowd_s2_", "crowd_v3_",
    "crowd_v4_", "crowd_v5_", "crowd_v6_", "crowd_v5_",
};
static const char *CROWD_REACTION_SUFFIX[6] = {
    "upto_poor1", "upto_norm1", "upto_good1",
    "dnto_danger1", "dnto_poor1", "dnto_norm1",
};
static const float CROWD_REACTION_GAIN[8][6] = {
    {0.318f, 0.318f, 0.318f, 0.280f, 0.278f, 0.238f},
    {0.278f, 0.278f, 0.397f, 0.318f, 0.278f, 0.278f},
    {0.278f, 0.278f, 0.397f, 0.318f, 0.278f, 0.278f},
    {0.238f, 0.318f, 0.357f, 0.318f, 0.278f, 0.238f},
    {0.318f, 0.278f, 0.437f, 0.318f, 0.318f, 0.199f},
    {0.278f, 0.278f, 0.357f, 0.238f, 0.238f, 0.238f},
    {0.318f, 0.318f, 0.397f, 0.238f, 0.238f, 0.238f},
    {0.278f, 0.278f, 0.357f, 0.238f, 0.238f, 0.238f},
};
// Crowd-win one-shots (g3-audioevents; venue-bank crowd_win cues):
// IDs 232+venue at 0.65 (blood GAIN_CROWD_WIN_MILLI).
static const char *CROWD_WIN_STEMS[8] = {
    "crowd_v1_win", "crowd_v2_win", "crowd_s2_win", "crowd_v3_win",
    "crowd_v4_win", "crowd_v5_win", "crowd_v6_win", "crowd_v5_win",
};
// Star-mode claps (g3-audioevents; sfx_macros CLAP_SEQUENCE -> claps):
// IDs 309+venue*6+variant, per-venue gains mirror clap_gain_milli
// (bank cue layer averages): battle/small1/small2/big/theatre/
// fest/arena/stone. Stems clap_v<N>_1..6 (small2 clap_s2_*, fest/
// stone share v5 recordings, matching the reaction prefixes).
static const char *CLAP_STEM_PREFIX[8] = {
    "clap_v1_", "clap_v2_", "clap_s2_", "clap_v3_",
    "clap_v4_", "clap_v5_", "clap_v6_", "clap_v5_",
};
static const float CLAP_GAIN[8] = {
    0.40f, 0.55f, 0.55f, 0.60f, 0.35f, 0.30f, 0.30f, 0.30f,
};
// Encore outro seamless loop windows (ms) from each venue dtb.
static const uint32_t ENCORE_OUTRO_LOOP_MS[8][2] = {
    {19469, 40054}, // battle
    {10123, 24613}, // small1
    {19342, 40007}, // small2
    {22105, 40867}, // big
    {16253, 35874}, // theatre
    {11470, 27167}, // fest
    {21362, 32324}, // arena
    {19969, 42201}, // stone
};

static int dyn_name_for(uint32_t id, char *buf, size_t bn, int *is_stop,
                        float *gain, int *loop, int *fade_ms,
                        uint32_t *ls_ms, uint32_t *le_ms) {
    *is_stop = 0; *gain = 0.0f; *loop = 0; *fade_ms = 0; *ls_ms = 0; *le_ms = 0;
    if (id >= 300 && id < 309) {
        snprintf(buf, bn, "%s", METALOOP_NAMES[id - 300]);
        *gain = 0.501f; *loop = 1; *fade_ms = 1000;
        return 1;
    }
    if (id >= 400 && id < 409) {
        snprintf(buf, bn, "%s", METALOOP_NAMES[id - 400]);
        *is_stop = 1;
        return 1;
    }
    if (id >= 500 && id < 508) {
        snprintf(buf, bn, "%s_encore_intro", CROWD_VENUES[id - 500]);
        *gain = 0.794f; *loop = 1; *fade_ms = 1000;
        return 1;
    }
    if (id >= 600 && id < 608) {
        snprintf(buf, bn, "%s_encore_intro", CROWD_VENUES[id - 600]);
        *is_stop = 1;
        return 1;
    }
    if (id >= 700 && id < 708) {
        snprintf(buf, bn, "%s_crowd_intro", CROWD_VENUES[id - 700]);
        *gain = CROWD_INTRO_GAIN[id - 700];
        return 1;
    }
    if (id >= 800 && id < 808) {
        snprintf(buf, bn, "%s_encore_outro", CROWD_VENUES[id - 800]);
        *gain = 0.794f; *loop = 1; *fade_ms = 1000;
        *ls_ms = ENCORE_OUTRO_LOOP_MS[id - 800][0];
        *le_ms = ENCORE_OUTRO_LOOP_MS[id - 800][1];
        return 1;
    }
    if (id >= 900 && id < 908) {
        snprintf(buf, bn, "%s_encore_outro", CROWD_VENUES[id - 900]);
        *is_stop = 1;
        return 1;
    }
    // Crowd Peak loops: the `good` file at the venue Peak volume.
    // Pan: the disc pan tokens all clamp to the identity hard-L/R
    // channel pair (see gh.audio_events.crowd_pan_centi), i.e. a
    // centred host voice on the stereo recording.
    if (id >= 240 && id < 248) {
        snprintf(buf, bn, "%s_crowd_good", CROWD_VENUES[id - 240]);
        *gain = CROWD_PEAK_GAIN[id - 240]; *loop = 1; *fade_ms = 1000;
        return 1;
    }
    if (id >= 248 && id < 256) {
        snprintf(buf, bn, "%s_crowd_good", CROWD_VENUES[id - 248]);
        *is_stop = 1;
        return 1;
    }
    return 0;
}

static void sfx_path(const char *name, char *buf, size_t bn) {
    const char *dir = "web/data/sfx/";
    char custom[1024];
    if (getenv("GH2_SFX_DIR")) {
        const char *d = getenv("GH2_SFX_DIR");
        size_t dl = strlen(d);
        if (dl > 0 && d[dl - 1] == '/') snprintf(custom, sizeof(custom), "%s", d);
        else snprintf(custom, sizeof(custom), "%s/", d);
        dir = custom;
    }
    snprintf(buf, bn, "%s%s.ogg", dir, name);
}

static void drain_sfx(void *g) {
    uint32_t n = gh_audio_sfx_count(g);
    if (n == 0) return;
    for (uint32_t i = 0; i < n; i++) {
        uint32_t id = gh_audio_sfx_id(g, i);
        if (id == 54) { // SFX_TUTORIAL_STOP: stop all tutorial VO one-shots
            gh_sfx_stop_tutorial();
            continue;
        }
        if (id == 67) { // SFX_TUTORIAL_BACKING_STOP: stop backing loops
            gh_sfx_stop_tutorial_backing();
            continue;
        }
        char cname[128];
        int cstop = 0;
        if (crowd_name_for(id, cname, sizeof(cname), &cstop)) {
            if (cstop) {
                gh_sfx_stop(cname);
            } else {
                char path[1024];
                float gain = CROWD_GAIN[(id - 100) / 4][(id - 100) % 4];
                sfx_path(cname, path, sizeof(path));
                gh_sfx_play_ex(cname, path, gain, 1, 1000, 0, 0, 0.0f);
            }
            continue;
        }
        {
            char dname[128];
            int dstop = 0, dloop = 0, dfade = 0;
            float dgain = 0.0f;
            uint32_t dls = 0, dle = 0;
            if (dyn_name_for(id, dname, sizeof(dname), &dstop, &dgain, &dloop,
                             &dfade, &dls, &dle)) {
                if (dstop) {
                    gh_sfx_stop(dname);
                } else {
                    char path[1024];
                    sfx_path(dname, path, sizeof(path));
                    gh_sfx_play_ex(dname, path, dgain, dloop, dfade, dls, dle, 0.0f);
                }
                continue;
            }
        }
        // Crowd reaction one-shots (132+venue*6+kind): venue-bank
        // crowd_upto_*/dnto_* samples at their cue gains.
        if (id >= 132 && id < 180) {
            uint32_t ix = id - 132;
            char rname[128];
            snprintf(rname, sizeof(rname), "%s%s",
                     CROWD_REACTION_PREFIX[ix / 6], CROWD_REACTION_SUFFIX[ix % 6]);
            char path[1024];
            sfx_path(rname, path, sizeof(path));
            gh_sfx_play(rname, path, CROWD_REACTION_GAIN[ix / 6][ix % 6], 0);
            continue;
        }
        // Crowd-win one-shots (232+venue, g3-audioevents).
        if (id >= 232 && id < 240) {
            char wname[128];
            snprintf(wname, sizeof(wname), "%s", CROWD_WIN_STEMS[id - 232]);
            char path[1024];
            sfx_path(wname, path, sizeof(path));
            gh_sfx_play(wname, path, 0.65f, 0);
            continue;
        }
        // Star-mode claps (309+venue*6+variant, g3-audioevents): one
        // short centred voice per beat at the per-venue clap gain.
        if (id >= 309 && id < 357) {
            uint32_t ix = id - 309;
            char cname2[128];
            snprintf(cname2, sizeof(cname2), "%s%u",
                     CLAP_STEM_PREFIX[ix / 6], (unsigned)(ix % 6 + 1));
            char path[1024];
            sfx_path(cname2, path, sizeof(path));
            gh_sfx_play(cname2, path, CLAP_GAIN[ix / 6], 0);
            continue;
        }
        // Big-note venue variants (260+venue*5+variant):
        // blewbignote_v<venue+1>_<variant+1> samples at 0.6.
        if (id >= 260 && id < 300) {
            uint32_t ix = id - 260;
            char bname[128];
            snprintf(bname, sizeof(bname), "blewbignote_v%u_%u",
                     (unsigned)(ix / 5 + 1), (unsigned)(ix % 5 + 1));
            char path[1024];
            sfx_path(bname, path, sizeof(path));
            gh_sfx_play(bname, path, 0.6f, 0);
            continue;
        }
        if (id >= 1000 && id < 1000u + sizeof(TUT_VO_IDS) / sizeof(TUT_VO_IDS[0])) {
            // Dynamic tutorial VO stream (sfx_meta.TUTORIAL_FILE order).
            char name[128];
            snprintf(name, sizeof(name), "tutorial/eng/%s", TUT_VO_IDS[id - 1000]);
            char path[1024];
            sfx_path(name, path, sizeof(path));
            gh_sfx_play(name, path, 0.9f, 0);
            continue;
        }
        for (size_t k = 0; k < sizeof(SFX_EVENTS) / sizeof(SFX_EVENTS[0]); k++) {
            if (SFX_EVENTS[k].id != id) continue;
            if (SFX_EVENTS[k].stop) {
                gh_sfx_stop(SFX_EVENTS[k].name);
            } else {
                char path[1024];
                sfx_path(SFX_EVENTS[k].name, path, sizeof(path));
                gh_sfx_play_ex(SFX_EVENTS[k].name, path, SFX_EVENTS[k].gain,
                               SFX_EVENTS[k].loop, SFX_EVENTS[k].fade_ms, 0, 0,
                               SFX_EVENTS[k].pan);
            }
            break;
        }
    }
    gh_audio_sfx_drain(g, n);
}

// Practice varispeed ratio from Blood (gh_stat 95 = practice_speed
// percent, clamped 50..100 to match gh.ui_practice.clamp_speed). Applied
// to both stems while a practice run is live (phases 2/3, plus the
// phase-5 load frame so playback starts already slowed); 1.0 otherwise
// (menus/preview/results always run at full speed even if gh.mode still
// reads MODE_PRACTICE after quitting a run).
static float practice_speed_ratio(void *g) {
    uint32_t s = gh_stat(g, 95);
    if (s < 50) s = 50;
    if (s > 100) s = 100;
    return (float)s / 100.0f;
}

static float practice_rate_for(void *g, uint8_t phase) {
    if (gh_stat(g, 46) != 2) return 1.0f;
    if (phase == 2 || phase == 3 || phase == 5) return practice_speed_ratio(g);
    return 1.0f;
}

// Start the looping song-select preview for `song`, which is loaded.
static void start_preview(int song) {
    float p0 = (float)SONG_PREVIEW_START[song];
    float p1 = (float)SONG_PREVIEW_END[song];
    if (p1 <= p0) p1 = p0 + 12000.0f;
    // Preview always runs at full speed (and snaps there on start).
    gh_audio_set_practice_speed(1.0f);
    gh_audio_play_loop(p0, p1);
}

// GH2_PERF=1: print the frame times every 300 frames and, in play, how far the
// song clock's steps stray from them (uneven steps make the notes judder).
static void perf_frame(int playing, uint32_t time_ms) {
    static int on = -1, n = 0;
    static float gaps[300];
    static double last = 0.0, stray = 0.0;
    static uint32_t last_ms = 0;
    if (on < 0) on = getenv("GH2_PERF") ? 1 : 0;
    if (!on) return;
    double now = gh_host_now_exact();
    float gap = (float)(now - last);
    double step = (double)(int32_t)(time_ms - last_ms);
    last = now;
    last_ms = time_ms;
    gaps[n++] = gap;
    if (playing) stray += step > gap ? step - gap : gap - step;
    if (n < 300) return;
    float sum = 0.0f, worst = 0.0f;
    int late = 0;
    for (int i = 0; i < n; i++) { sum += gaps[i]; if (gaps[i] > worst) worst = gaps[i]; }
    for (int i = 0; i < n; i++) if (gaps[i] > sum / n * 1.5f) late++;
    fprintf(stderr, "perf: %.1f fps, worst frame %.1f ms, %d late of %d, note clock off by %.1f ms a frame\n",
            1000.0f * n / sum, worst, late, n, stray / n);
    n = 0; stray = 0.0;
}

int main(int argc, char **argv) {
    (void)argc; (void)argv;
    const char *ui_path = "assets/ui.bin";
    const char *ch_path = "assets/charts.bin";
    const char *band_path = "assets/band.bin";
    FILE *tf = fopen(ui_path, "rb");
    if (!tf) { ui_path = "port/assets/ui.bin"; ch_path = "port/assets/charts.bin"; band_path = "port/assets/band.bin"; }
    else fclose(tf);
    size_t ui_len = 0, ch_len = 0, band_len = 0;
    uint8_t *ui = read_all(ui_path, &ui_len);
    uint8_t *charts = read_all(ch_path, &ch_len);
    uint8_t *band = read_all(band_path, &band_len);
    if (!ui || !charts || !band) {
        fprintf(stderr, "missing assets (%s, %s, %s)\n", ui_path, ch_path, band_path);
        return 2;
    }
    // Multiplayer part charts (tools/build_multi_data.py): appended
    // after charts.bin in one buffer; game.blood locates the GHMU
    // blob right after the GHCH section.  Optional: without it the
    // game falls back to the legacy same-chart P2 behaviour.
    {
        char mpath[1024];
        snprintf(mpath, sizeof(mpath), "%s", ch_path);
        char *bn = strstr(mpath, "charts.bin");
        if (bn) memcpy(bn, "multi_charts.bin", strlen("multi_charts.bin"));
        size_t m_len = 0;
        uint8_t *multi = read_all(mpath, &m_len);
        if (multi) {
            uint8_t *both = (uint8_t *)malloc(ch_len + m_len);
            if (both) {
                memcpy(both, charts, ch_len);
                memcpy(both + ch_len, multi, m_len);
                free(charts);
                charts = both;
                ch_len += m_len;
                fprintf(stderr, "multiplayer charts: %s (%zu bytes appended)\n", mpath, m_len);
            }
            free(multi);
        }
    }
    if (!gh_host_init()) {
        fprintf(stderr, "failed to initialize SDL window/audio\n");
        return 2;
    }
    void *g = calloc(1, gh_size());
    if (!g) return 2;
    gh_init(g);
    {
        size_t save_len = 0;
        uint8_t *save_data = read_all(save_path(), &save_len);
        if (save_data) {
            gh_save_load(g, save_data, save_len);
            free(save_data);
        }
    }
    // Playtest opt-out seed: GH2_UNLOCK_ALL=1 disables the career hard
    // lockout for this session (in-game toggle: Options > Data Settings).
    if (getenv("GH2_UNLOCK_ALL")) gh_set_lockout_off(g, 1);
    if (!gh_load_ui(g, ui, ui_len)) {
        fprintf(stderr, "invalid ui.bin\n");
        gh_host_shutdown();
        return 2;
    }
    if (!gh_host_shot_frame() || getenv("GH2_STAGE_THREADS")) stage_threads_start(gh_size(), ui, ui_len, band, band_len);
    uint32_t save_cap = gh_save_size();
    uint8_t *save_buf = save_cap ? (uint8_t *)malloc(save_cap) : NULL;
    int audio_song = -1;
    uint32_t audio_len = 0;
    int audio_ok = 0;
    int preview_song = -1;
    int previewing = 0;
    int load_signalled = 0;
    uint32_t preview_retry_at = 0;
    uint32_t paused_ms = 0;
    uint32_t slow_until_ms = 0; // lose slow-music window (see phase 4 below)
    uint32_t last_practice_loops = 0;
    uint32_t last_practice_clock = 0;
    int tut_was_hold = 0; // tutorial virtual-clock hold edge (stems stopped)
    uint32_t last = gh_host_now_ms();
    // GH2_SONG=n [GH2_DIFF=0..3]: straight into a song, as ?song= on the web.
    if (getenv("GH2_SONG")) {
        const char *diff = getenv("GH2_DIFF");
        gh_debug_start_song(g, charts, ch_len, (uint32_t)atoi(getenv("GH2_SONG")), diff ? (uint32_t)atoi(diff) : 3u);
    }
    uint32_t frame = 0;
    uint32_t shot_at = gh_host_shot_frame();
    int running = 1;
    while (running) {
        if (!gh_host_poll()) break;
        // P2 first: its scripted events share gh_host_input's frame
        // counter, which gh_host_input advances at the end of its call.
        uint32_t input_p2 = gh_host_input_p2();
        uint32_t input = gh_host_input();
        int32_t mx = gh_host_mouse_x(), my = gh_host_mouse_y();
        uint32_t now = gh_host_now_ms();
        uint32_t dt = now >= last ? now - last : 16;
        last = now;
        if (dt > 100) dt = 100;
        uint8_t phase_before = 0;
        // read phase byte: struct layout offset unknown from C; use previous return value frame
        // we keep phase from the previous tick in a local; initial phase 0
        static uint32_t prev_info = 0;
        (void)phase_before;
        uint8_t pb = (uint8_t)(prev_info & 255u);
        uint32_t time_ms = 0;
        // Phase 5 too: the first tick after loading must already be negative, as
        // a clock at 0 skips the intro.
        if (pb == 2 || (pb == 5 && load_signalled)) {
            time_ms = audio_ok ? (uint32_t)(int32_t)gh_audio_pos_ms() : 0; // negative in the intro
        } else if (pb == 3) {
            time_ms = paused_ms;
        }
        // Typed characters for name-entry screens (only forwarded while
        // Blood reports an active text mode, gh_stat 141, so gameplay
        // keys never leak stale characters into the next entry).
        {
            int32_t tc;
            while ((tc = gh_host_text_next()) >= 0) {
                if (gh_stat(g, 160)) gh_text_input(g, (uint32_t)tc);
            }
        }
        gh_load_band(g, band, band_len);
        stage_supply(g);
        uint32_t info = gh_tick_multi(g, charts, ch_len, time_ms, dt, input, input_p2, mx, my);
        stage_request(g);
        // Blood->host save channel (gh_stat 136 kind / 137 sequence):
        // act once per raised sequence, then ack (1 ok / 2 failed).
        {
            static uint32_t last_save_seq = 0;
            uint32_t seq = gh_stat(g, 156);
            if (seq != last_save_seq) {
                last_save_seq = seq;
                uint32_t kind = gh_stat(g, 155);
                if (kind == 1) {
                    save_now(g, save_buf, save_cap);
                    gh_save_ack(g, 1);
                } else if (kind == 2) {
                    size_t sl = 0;
                    uint8_t *sd = read_all(save_path(), &sl);
                    uint32_t ok = sd ? gh_save_load(g, sd, sl) : 0;
                    if (sd) free(sd);
                    gh_save_ack(g, ok ? 1 : 2);
                }
            }
        }
        // Legacy phase-transition autosave, now honoring the in-game
        // autosave toggle (gh_stat 139): with autosave OFF only an
        // explicit Options > Data Settings SAVE persists progress.
        if ((info & 255u) != pb && ((info & 255u) == 1 || (info & 255u) == 4)) {
            if (!gh_stat(g, 158)) save_now(g, save_buf, save_cap);
        }
        static int dbg = -1;
        if (dbg < 0) dbg = getenv("GH2_DEBUG") ? 1 : 0;
        if (dbg && (input || (info & 255u) != pb ||
                    ((info & 255u) == 2u && gh_stat(g, 46) == 2 && gh_stat(g, 100) != last_practice_loops)))
            fprintf(stderr, "frame=%u input=%08x info=%08x prev=%u time=%u pract_speed=%u pract_clock=%u pract_loops=%u tut_active=%u tut_flat=%u tut_phase=%u tut_count=%u tut_target=%u tut_done=%u tut_step=%u menu_screen=%u tut_detail=%u\n",
                    frame, input, info, pb, time_ms, gh_stat(g, 95), gh_stat(g, 98), gh_stat(g, 100),
                    gh_stat(g, 162), gh_stat(g, 163), gh_stat(g, 164), gh_stat(g, 165), gh_stat(g, 166), gh_stat(g, 170), gh_stat(g, 172), gh_stat(g, 174), gh_stat(g, 175));
        uint8_t phase = (uint8_t)(info & 255u);
        uint32_t cur_song = (info >> 8) & 255u;
        uint32_t sel_song = (info >> 20) & 255u;
        // Practice varispeed target for this frame (set before any
        // play/play_loop below so restarts snap to the right tempo;
        // mid-playback changes ramp smoothly in the audio callback).
        gh_audio_set_practice_speed(practice_rate_for(g, phase));
        // Practice pitch correction (goal-practicepitch): enabled only
        // inside a practice run (phases 2/3/5 like the tempo above);
        // tuning from gh_stat 52-56. Blood's stored linear flags are
        // (DTB value == 0) per FUN_00121378, so actual linear mode is
        // flag==0 (shipped DTB linear_*=FALSE -> exponential).
        {
            int pc_on = (gh_stat(g, 46) == 2 && gh_stat(g, 149) != 0 &&
                         (phase == 2 || phase == 3 || phase == 5)) ? 1 : 0;
            gh_audio_set_practice_pitch_correct(
                pc_on,
                (int)gh_stat(g, 52),
                (float)gh_stat(g, 53),
                (float)gh_stat(g, 54),
                gh_stat(g, 55) == 0 ? 1 : 0,
                gh_stat(g, 56) == 0 ? 1 : 0);
            // Stereo option (gh_stat 152): off -> mono downmix + the
            // mono master gain Blood already applies via gh_audio_gain.
            gh_audio_set_mono(gh_stat(g, 152) == 0 ? 1 : 0);
        }
        if (phase == 5) {
            slow_until_ms = 0; // a fresh load supersedes any fail slowdown tail
            // Signal readiness (and start playback) only once per loading
            // entry: gh_audio_ready moves the game to phase 2, but guarding
            // here prevents a restart of the song from the top if the
            // loading phase ever spans more than one frame.
            if (!load_signalled) {
                // cur_song is a virtual chart index (64..72) in a tutorial.
                int load_key = gh_stat(g, 162) == 1 ? TUT_KEY + (int)gh_stat(g, 169) : (int)cur_song;
                int32_t dur = (int32_t)audio_len;
                if (pb != 5 || frame == 0) gh_audio_stop(); // the preview
                if (audio_song != load_key) {
                    audio_song = -1;
                    dur = load_song(load_key, 0);
                }
                if (dur >= 0) {
                    audio_ok = dur > 0;
                    audio_len = audio_ok ? (uint32_t)dur : 4000u;
                    if (audio_ok) audio_song = load_key;
                    // Picks the intro, whose length the music waits for.
                    gh_audio_ready(g, audio_len);
                    if (audio_ok) {
                        // Practice (Blood mode 2): varispeed both stems at
                        // practice_speed/100 (target set above) and loop the
                        // section audio; Blood judges on the same
                        // speed-scaled virtual clock and the loop counter /
                        // clock-jump check below resyncs audio at each
                        // chart loop boundary.
                        if (gh_stat(g, 46) == 2 && gh_stat(g, 97) > gh_stat(g, 96))
                            gh_audio_play_loop((float)gh_stat(g, 96), (float)gh_stat(g, 97));
                        else
                            gh_audio_play(-(float)gh_stat(g, 176));
                    }
                    last_practice_loops = 0;
                    last_practice_clock = gh_stat(g, 96);
                    tut_was_hold = 0;
                    load_signalled = 1;
                }
            }
            paused_ms = 0;
            previewing = 0;
        } else if (phase == 1) {
            load_signalled = 0;
            // Metamusic owns meta screens and the credits stream owns
            // the credits panel: suppress the song-select preview while
            // Blood says so (gh_stat 137). The preview resumes on the
            // select screens.
            if (gh_stat(g, 137) != 0) {
                if (previewing) { gh_audio_stop(); previewing = 0; }
                preview_song = -1;
            } else if ((!previewing || preview_song != (int)sel_song) && frame >= preview_retry_at) {
                // The old preview plays on until the new one is loaded, and
                // fades out over it (sound.dtb song_select fade_rate, 1 s).
                int song = (int)sel_song;
                int32_t dur = audio_song == song ? (int32_t)audio_len : load_song(song, 1000);
                if (dur > 0) {
                    audio_song = song;
                    audio_len = (uint32_t)dur;
                    audio_ok = 1;
                    start_preview(song);
                    preview_song = song;
                }
                if (dur >= 0) previewing = dur > 0;
                if (dur == 0) { audio_song = -1; preview_retry_at = frame + 120u; }
            }
        } else {
            load_signalled = 0;
            previewing = 0;
            if (phase == 2 && gh_stat(g, 162) == 1) {
                // Tutorial virtual clock (gh_stat 141/142): Blood holds
                // the lesson timeline during intro VO / trainer / end
                // panels. Stop stems while held; on release (or resume
                // from pause) restart at the Blood clock; resync on
                // >400ms drift. Mirrors the web host.
                uint32_t tut_hold = gh_stat(g, 168);
                uint32_t tut_clock = gh_stat(g, 167);
                if (tut_hold) {
                    if (audio_ok) gh_audio_stop();
                    tut_was_hold = 1;
                } else if (tut_was_hold || pb == 3) {
                    tut_was_hold = 0;
                    if (audio_ok) gh_audio_play((float)tut_clock);
                } else if (audio_ok) {
                    float pos = gh_audio_pos_ms();
                    float drift = pos > (float)tut_clock ? pos - (float)tut_clock : (float)tut_clock - pos;
                    if (drift > 400.0f) gh_audio_play((float)tut_clock);
                }
            } else if (phase == 3 && pb == 2) {
                paused_ms = (uint32_t)(int32_t)gh_audio_pos_ms();
                gh_audio_stop();
            } else if (phase == 2 && pb == 3) {
                if (gh_stat(g, 46) == 2 && gh_stat(g, 97) > gh_stat(g, 96)) {
                    // Resume mid-section on Blood's practice clock (the
                    // speed target was just updated above, so a speed
                    // changed in the pause menu applies from the resume
                    // point), not back at the section start.
                    gh_audio_play_loop_at((float)gh_stat(g, 96), (float)gh_stat(g, 97),
                                          (float)gh_stat(g, 98));
                    last_practice_clock = gh_stat(g, 98);
                    last_practice_loops = gh_stat(g, 100);
                } else {
                    gh_audio_play((float)(int32_t)paused_ms);
                }
            } else if (phase == 2 && gh_stat(g, 46) == 2) {
                // Resync the range audio when Blood restarts it (loops++
                // from the end panel; R: the practice clock jumps
                // backwards with loops unchanged). The seek also
                // cancels any drift from mid-range speed changes.
                uint32_t loops = gh_stat(g, 100);
                uint32_t clock_ms = gh_stat(g, 98);
                int seek = loops != last_practice_loops ||
                           (last_practice_clock > 0 && clock_ms + 50u < last_practice_clock);
                if (seek) {
                    last_practice_loops = loops;
                    if (gh_stat(g, 97) > gh_stat(g, 96))
                        gh_audio_play_loop_at((float)gh_stat(g, 96), (float)gh_stat(g, 97),
                                              (float)clock_ms);
                }
                last_practice_clock = clock_ms;
            } else if (phase == 4 || phase == 0) {
                // Results transition: a queued song-fail cue (SFX
                // 12, not yet drained this frame) means the music
                // slows to a halt over ~2 s (game_lost ->
                // slow_music) instead of hard-stopping; a win or
                // quit stops at once. The slowdown runs in the
                // audio callback; suppress the per-frame stop
                // while it plays out.
                if (slow_until_ms) {
                    if (gh_host_now_ms() >= slow_until_ms) {
                        slow_until_ms = 0;
                        gh_audio_stop();
                    }
                } else if (phase == 4 && pb != 4) {
                    int failed = 0;
                    uint32_t nq = gh_audio_sfx_count(g);
                    for (uint32_t qi = 0; qi < nq; qi++) {
                        if (gh_audio_sfx_id(g, qi) == 12u) failed = 1;
                    }
                    if (failed) {
                        gh_audio_slow_stop(1);
                        slow_until_ms = gh_host_now_ms() + 2500;
                    } else {
                        gh_audio_stop();
                    }
                } else {
                    gh_audio_stop();
                }
            }
        }
        gh_audio_set_gain((float)gh_guitar_gain(g) / 100.0f);
        gh_audio_set_band_gain((float)gh_band_gain(g) / 10000.0f);
        gh_audio_set_volume((float)gh_audio_gain(g) / 10000.0f);
        gh_audio_set_sfx_gain((float)gh_fx_gain(g) / 10000.0f);
        // Whammy bend: milli-ratio -> float. gh_whammy_pitch is 1000
        // (neutral) outside held sustains, so this is safe every frame,
        // including song-select preview.
        gh_audio_set_whammy_pitch((float)gh_whammy_pitch(g) / 1000.0f);
        drain_sfx(g);
        if (!shot_at) gh_host_pace();
        gh_host_present((const uint32_t *)g, 960 * 540);
        perf_frame((info & 255u) == 2u, time_ms);
        prev_info = info;
        frame += 1;
        if (shot_at > 0 && frame == shot_at) {
            gh_host_save_shot((const uint32_t *)g, 960 * 540);
            running = 0;
        }
    }
    if (!gh_stat(g, 158)) save_now(g, save_buf, save_cap); // autosave toggle honored on exit too
    free(save_buf);
    stage_threads_stop();
    gh_host_shutdown();
    free(ui); free(charts); free(band); free(g);
    return 0;
}
