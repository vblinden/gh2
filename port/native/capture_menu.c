// Headless menu capture (dev tool): feeds key presses to the Blood core and
// writes PPM frames. Run from port/.
//   gh2-capture-menu -o OUTDIR STEP...
// STEPs run in order:
//   w:MS     wait MS milliseconds
//   k:NAME   press a key (enter esc up down left right tab p green red)
//   s:NAME   save the current frame as NAME.ppm
//   play:MS  autoplay the current song for MS milliseconds
//   fail     miss every note until the song ends in failure
//   panel:K:A  show post-song panel K (INTER_* kind) with argument A
//   click:X,Y  move the mouse to X,Y and click
//   keep:N     remember the whole game and host state in slot N (0..3)
//   back:N     return to slot N
//   is:S:V     check gh_stat(S) == V; failures are listed and exit status 1
//   # TEXT     name the checks that follow
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>

uint32_t gh_size(void);
void gh_init(void *g);
uint32_t gh_load_ui(void *g, const uint8_t *data, size_t len);
void gh_load_band(void *g, const uint8_t *data, size_t len);
uint32_t gh_tick(void *g, const uint8_t *charts, size_t len, uint32_t time_ms, uint32_t dt_ms, uint32_t input, int32_t mx, int32_t my);
void gh_audio_ready(void *g, uint32_t len_ms);
uint32_t gh_audio_sfx_count(const void *g);
uint32_t gh_audio_sfx_drain(void *g, uint32_t n);
uint32_t gh_stat(const void *g, uint32_t which);
uint32_t gh_debug_autoplay(const void *g, uint32_t player, uint32_t time_ms);
void gh_debug_panel(void *g, uint32_t kind, uint32_t arg);
int32_t blood_last_trap_code(void);
const char *blood_last_trap_msg(void);

enum { W = 960, H = 540, STEP = 16 };
static void *g;
static uint8_t *charts, *band;
static size_t clen, blen;
static const uint32_t *fb;
static uint32_t phase, clock_ms, song_ms, song_len = 40000;
static int audio_on, loading_ms;
static int32_t mouse_x = -1, mouse_y = -1;
static const char *out = ".";
static struct { void *game; uint32_t phase, clock_ms, song_ms; int audio_on, loading_ms; } kept[4];
static const char *what = "";
static int checks, failures;

static uint8_t *slurp(const char *p, size_t *n) {
    FILE *f = fopen(p, "rb");
    if (!f) { perror(p); exit(2); }
    fseek(f, 0, SEEK_END); *n = (size_t)ftell(f); rewind(f);
    uint8_t *b = malloc(*n);
    if (!b || fread(b, 1, *n, f) != *n) { fprintf(stderr, "short read %s\n", p); exit(2); }
    fclose(f);
    return b;
}

// The framebuffer starts the Game struct (see native/main.c).
static void tick(uint32_t input) {
    gh_load_band(g, band, blen);
    // During the intro the host counts up to zero from minus its length.
    uint32_t left = phase == 2 || phase == 5 ? gh_stat(g, 176) : 0;
    uint32_t now = left > STEP ? 0u - (left - STEP) : song_ms;
    uint32_t info = gh_tick(g, charts, clen, now, STEP, input, mouse_x, mouse_y);
    if (blood_last_trap_code()) { fprintf(stderr, "trap: %s\n", blood_last_trap_msg()); exit(1); }
    phase = info & 255;
    gh_audio_sfx_drain(g, gh_audio_sfx_count(g));
    clock_ms += STEP;
    if (phase == 2) {
        if (!audio_on) { gh_audio_ready(g, song_len); audio_on = 1; song_ms = 0; }
        else if (!left) song_ms += STEP;
    }
    // Phase 5 is the loading screen: report the audio ready after 2.5 s.
    if (phase == 5) { if ((loading_ms += STEP) == 2496) { gh_audio_ready(g, song_len); audio_on = 1; } }
    else loading_ms = 0;
    if (phase < 2) { audio_on = 0; song_ms = 0; }
}

static void dump(const char *name) {
    char path[1024];
    snprintf(path, sizeof path, "%s/%s.ppm", out, name);
    FILE *f = fopen(path, "wb");
    if (!f) { perror(path); exit(2); }
    fprintf(f, "P6\n%d %d\n255\n", W, H);
    for (int i = 0; i < W * H; i++) {
        uint8_t p[3] = { fb[i] & 255, fb[i] >> 8 & 255, fb[i] >> 16 & 255 };
        fwrite(p, 1, 3, f);
    }
    fclose(f);
    fprintf(stderr, "%s phase=%u screen=%u t=%u\n", name, phase, gh_stat(g, 174), clock_ms);
}

static uint32_t key(const char *n) {
    static const struct { const char *n; uint32_t bit; } K[] = {
        {"enter", 1u << 14}, {"esc", 1u << 15}, {"up", 1u << 16}, {"down", 1u << 17},
        {"left", 1u << 18}, {"right", 1u << 19}, {"tab", 1u << 20}, {"p", 1u << 24},
        {"green", 1u << 8 | 1u}, {"red", 1u << 9 | 2u},
    };
    for (size_t i = 0; i < sizeof K / sizeof *K; i++)
        if (!strcmp(n, K[i].n)) return K[i].bit;
    fprintf(stderr, "unknown key %s\n", n);
    exit(2);
}

int main(int argc, char **argv) {
    int first = 1;
    if (argc > 2 && !strcmp(argv[1], "-o")) { out = argv[2]; first = 3; }
    mkdir(out, 0755);
    size_t ulen;
    uint8_t *ui = slurp("assets/ui.bin", &ulen);
    charts = slurp("assets/charts.bin", &clen);
    band = slurp("assets/band.bin", &blen);
    g = calloc(1, gh_size());
    gh_init(g);
    if (!gh_load_ui(g, ui, ulen)) { fprintf(stderr, "invalid ui.bin\n"); return 2; }
    fb = g;
    tick(0);
    for (int i = first; i < argc; i++) {
        const char *a = argv[i];
        if (!strncmp(a, "w:", 2)) {
            for (int left = atoi(a + 2); left > 0; left -= STEP) tick(0);
        } else if (!strncmp(a, "k:", 2)) {
            tick(key(a + 2));
            tick(0);
        } else if (!strncmp(a, "s:", 2)) {
            tick(0);
            dump(a + 2);
        } else if (!strncmp(a, "play:", 5)) {
            for (int left = atoi(a + 5); left > 0; left -= STEP)
                tick(phase == 2 ? gh_debug_autoplay(g, 0, song_ms) : 0);
        } else if (!strncmp(a, "panel:", 6)) {
            unsigned k = 0, v = 0;
            sscanf(a + 6, "%u:%u", &k, &v);
            gh_debug_panel(g, k, v);
            tick(0);
        } else if (!strncmp(a, "click:", 6)) {
            sscanf(a + 6, "%d,%d", &mouse_x, &mouse_y);
            tick(1u << 26);
            tick(0);
        } else if (!strncmp(a, "keep:", 5)) {
            int n = atoi(a + 5) & 3;
            if (!kept[n].game && !(kept[n].game = malloc(gh_size()))) return 2;
            memcpy(kept[n].game, g, gh_size());
            kept[n].phase = phase; kept[n].clock_ms = clock_ms; kept[n].song_ms = song_ms;
            kept[n].audio_on = audio_on; kept[n].loading_ms = loading_ms;
        } else if (!strncmp(a, "back:", 5)) {
            int n = atoi(a + 5) & 3;
            memcpy(g, kept[n].game, gh_size());
            phase = kept[n].phase; clock_ms = kept[n].clock_ms; song_ms = kept[n].song_ms;
            audio_on = kept[n].audio_on; loading_ms = kept[n].loading_ms;
            mouse_x = mouse_y = -1;
        } else if (a[0] == '#') {
            what = a + 1;
        } else if (!strncmp(a, "is:", 3)) {
            unsigned st = 0, want = 0;
            sscanf(a + 3, "%u:%u", &st, &want);
            uint32_t got = gh_stat(g, st);
            checks++;
            if (got != want) { failures++; fprintf(stderr, "FAIL%s: stat %u = %u, want %u\n", what, st, got, want); }
        } else if (!strcmp(a, "fail")) {
            for (int left = 120000; left > 0 && phase != 4; left -= STEP)
                tick(phase == 2 && song_ms % 160 < 16 ? 1u << 13 | 1u << 5 : 0);
        } else {
            fprintf(stderr, "unknown step %s\n", a);
            return 2;
        }
    }
    if (checks) fprintf(stderr, "%d checks, %d failed\n", checks, failures);
    return failures != 0;
}
