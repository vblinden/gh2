// Deterministic headless gameplay capture + profiler (dev tool).
// Links the Blood core directly (no SDL/audio): fixed 16 2/3 ms clock, built-in
// autoplayer, PPM frame dumps at chosen song times.
//   gh2-capture -s SONG -d DIFF -o OUTDIR [-t ms,ms,...] [-r from:to:step]
//               [-m from:to]  (autoplayer skips notes in this window)
//               [-x ms,...]   (star power deploy) [-w] (whammy sustains)
//               [-l ms]       (end the song early)
//               [-i]          (play the intro; times count from its start)
//               [-g guitar:finish] (career song with this store guitar, 255 = stock)
//               [-c p1[:p2]]  (outfits: career stem, or char*2+outfit per player)
//               [-L 1|2|3]    (lefty flip: bit 0 player 1, bit 1 player 2)
//               [-p]          (print per-tick render cost)
//               [-M vs|fo|coop] (two players; -m is player 1's, -n player 2's
//               missed window, -x and -y their star power; in co-op -x is both)
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <sys/stat.h>

uint32_t gh_size(void);
void gh_init(void *g);
uint32_t gh_load_ui(void *g, const uint8_t *data, size_t len);
void gh_load_band(void *g, const uint8_t *data, size_t len);
void gh_debug_career_guitar(void *g, uint32_t guitar, uint32_t skin);
uint32_t gh_debug_start_song(void *g, const uint8_t *charts, size_t len, uint32_t song, uint32_t diff);
void gh_debug_outfits(void *g, uint32_t p1, uint32_t p2);
void gh_debug_lefty(void *g, uint32_t bits);
int32_t blood_last_trap_code(void);
const char *blood_last_trap_msg(void);
uint32_t gh_tick(void *g, const uint8_t *charts, size_t len, uint32_t time_ms, uint32_t dt_ms, uint32_t input, int32_t mx, int32_t my);
void gh_audio_ready(void *g, uint32_t len_ms);
void gh_debug_set_draw(void *g, uint32_t on);
uint32_t gh_stat(const void *g, uint32_t which);
uint32_t gh_audio_sfx_count(const void *g);
uint32_t gh_guitar_gain(const void *g);
uint32_t gh_debug_start_multi(void *g, const uint8_t *charts, size_t len, uint32_t song, uint32_t diff, uint32_t mode);
uint32_t gh_debug_autoplay(const void *g, uint32_t player, uint32_t time_ms);
uint32_t gh_tick_multi(void *g, const uint8_t *charts, size_t len, uint32_t time_ms, uint32_t dt_ms, uint32_t input, uint32_t input2, int32_t mx, int32_t my);
uint32_t gh_audio_sfx_drain(void *g, uint32_t n);

enum { W = 960, H = 540, MAXT = 4096 };

static uint8_t *slurp(const char *p, size_t *n) {
    FILE *f = fopen(p, "rb");
    if (!f) { perror(p); exit(2); }
    fseek(f, 0, SEEK_END); *n = (size_t)ftell(f); rewind(f);
    uint8_t *b = malloc(*n);
    if (!b || fread(b, 1, *n, f) != *n) { fprintf(stderr, "short read %s\n", p); exit(2); }
    fclose(f);
    return b;
}
static uint32_t rd(const uint8_t *p) { return p[0] | p[1] << 8 | p[2] << 16 | (uint32_t)p[3] << 24; }

static void dump(const uint32_t *fb, const char *dir, uint32_t song, uint32_t ms) {
    char path[1024];
    snprintf(path, sizeof path, "%s/s%02u_%06u.ppm", dir, song, ms);
    FILE *f = fopen(path, "wb");
    if (!f) { perror(path); exit(2); }
    static uint8_t row[W * H * 3];
    for (int i = 0; i < W * H; i++) {
        row[i * 3] = fb[i] & 255; row[i * 3 + 1] = fb[i] >> 8 & 255; row[i * 3 + 2] = fb[i] >> 16 & 255;
    }
    fprintf(f, "P6\n%d %d\n255\n", W, H);
    fwrite(row, 1, sizeof row, f);
    fclose(f);
    puts(path); // consumed by tools/capture.sh for PNG conversion
}

static int list(const char *s, uint32_t *out, int n) {
    while (*s && n < MAXT) {
        char *e;
        out[n++] = (uint32_t)strtoul(s, &e, 10);
        if (e == s) exit(2);
        s = *e == ',' ? e + 1 : e;
    }
    return n;
}
static int cmp(const void *a, const void *b) {
    uint32_t x = *(const uint32_t *)a, y = *(const uint32_t *)b;
    return x < y ? -1 : x > y;
}

int main(int argc, char **argv) {
    uint32_t song = 0, diff = 3, shots[MAXT], sps[64], miss0 = 1, miss1 = 0, len = 0, sps2[64], p2miss0 = 1, p2miss1 = 0, guitar = 255, skin = 255, wear1 = 0, wear2 = 0, lefty = 0;
    int ns = 0, nsp = 0, whammy = 0, prof = 0, intro = 0, multi = -1, nsp2 = 0, career = 0, wear = 0;
    const char *out = ".";
    for (int i = 1; i < argc; i++) {
        const char *a = argv[i], *v = i + 1 < argc ? argv[i + 1] : "";
        if (!strcmp(a, "-w")) { whammy = 1; continue; }
        if (!strcmp(a, "-p")) { prof = 1; continue; }
        if (!strcmp(a, "-i")) { intro = 1; continue; }
        i++;
        if (!strcmp(a, "-s")) song = (uint32_t)atoi(v);
        else if (!strcmp(a, "-d")) diff = (uint32_t)atoi(v);
        else if (!strcmp(a, "-o")) out = v;
        else if (!strcmp(a, "-l")) len = (uint32_t)atoi(v);
        else if (!strcmp(a, "-g")) { career = 1; sscanf(v, "%u:%u", &guitar, &skin); }
        else if (!strcmp(a, "-c")) { wear = 1; sscanf(v, "%u:%u", &wear1, &wear2); }
        else if (!strcmp(a, "-L")) lefty = (uint32_t)atoi(v);
        else if (!strcmp(a, "-t")) ns = list(v, shots, ns);
        else if (!strcmp(a, "-x")) { uint32_t t[MAXT]; nsp = list(v, t, 0); if (nsp > 64) nsp = 64; memcpy(sps, t, (size_t)nsp * 4); }
        else if (!strcmp(a, "-y")) { uint32_t t[MAXT]; nsp2 = list(v, t, 0); if (nsp2 > 64) nsp2 = 64; memcpy(sps2, t, (size_t)nsp2 * 4); }
        else if (!strcmp(a, "-M")) { multi = !strcmp(v, "vs") ? 0 : !strcmp(v, "fo") ? 1 : !strcmp(v, "coop") ? 2 : -1; if (multi < 0) return 2; }
        else if (!strcmp(a, "-n")) sscanf(v, "%u:%u", &p2miss0, &p2miss1);
        else if (!strcmp(a, "-m")) sscanf(v, "%u:%u", &miss0, &miss1);
        else if (!strcmp(a, "-r")) {
            uint32_t f = 0, t = 0, s = 0; sscanf(v, "%u:%u:%u", &f, &t, &s);
            if (!s) return 2;
            for (; f <= t && ns < MAXT; f += s) shots[ns++] = f;
        } else { fprintf(stderr, "unknown option %s\n", a); return 2; }
    }
    if (!ns) { fprintf(stderr, "no capture times (-t / -r)\n"); return 2; }
    qsort(shots, (size_t)ns, 4, cmp);
    mkdir(out, 0755);

    size_t ulen, clen, blen;
    uint8_t *ui = slurp("assets/ui.bin", &ulen), *ch = slurp("assets/charts.bin", &clen), *band = slurp("assets/band.bin", &blen);
    if (multi >= 0) { // the game finds the part charts right behind charts.bin
        size_t mlen;
        uint8_t *mc = slurp("assets/multi_charts.bin", &mlen);
        ch = realloc(ch, clen + mlen);
        if (!ch) return 2;
        memcpy(ch + clen, mc, mlen);
        clen += mlen;
        free(mc);
    }
    void *g = calloc(1, gh_size());
    gh_init(g);
    if (!gh_load_ui(g, ui, ulen)) { fprintf(stderr, "invalid ui.bin\n"); return 2; }
    if (!(multi >= 0 ? gh_debug_start_multi(g, ch, clen, song, diff, (uint32_t)multi) : gh_debug_start_song(g, ch, clen, song, diff))) { fprintf(stderr, "cannot start song %u\n", song); return 2; }
    gh_debug_lefty(g, lefty);
    if (wear) gh_debug_outfits(g, wear1, wear2);
    if (career) gh_debug_career_guitar(g, guitar, skin);
    const uint8_t *ent = ch + 16 + (song * 4 + diff) * 12;
    const uint8_t *notes = ch + 16 + rd(ch + 12) * 12 + rd(ent);
    uint32_t nn = rd(ent + 4), next = 0, held = 0, hold_end = 0;

    double cost = 0, worst = 0; uint32_t frames = 0;
    int si = 0, xi = 0, yi = 0;
    uint32_t lead = 0; // intro before the music; with -i times count from its start
    for (uint32_t f = 0; si < ns; f++) {
        uint32_t phase_t = f < 4 ? 0 : (uint32_t)((uint64_t)(f - 4) * 50 / 3);
        uint32_t dt = f <= 4 ? 16 : phase_t - (uint32_t)((uint64_t)(f - 5) * 50 / 3);
        int32_t song_t = (int32_t)(phase_t - lead);
        uint32_t in = 0;
        if (next < nn && (int32_t)rd(notes + next * 16) <= song_t && f >= 4) {
            uint32_t st = rd(notes + next * 16);
            held = 0; hold_end = st + 60;
            while (next < nn && rd(notes + next * 16) == st) {
                held |= 1u << notes[next * 16 + 8];
                uint32_t e = rd(notes + next * 16 + 4);
                if (e > hold_end) hold_end = e;
                next++;
            }
            if (st >= miss0 && st <= miss1) held = 0; else in |= 1u << 13 | 1u << 5;
        }
        if (song_t > (int32_t)hold_end) held = 0;
        in |= held;
        if (whammy && held && (phase_t / 150) % 2) in |= 1u << 27;
        if (xi < nsp && phase_t >= sps[xi]) { in |= 1u << 22; xi++; }
        uint32_t in2 = 0;
        if (multi >= 0) {
            uint32_t t = song_t > 0 ? (uint32_t)song_t : 0;
            in &= 1u << 22;
            if (multi == 2) in2 |= in;
            uint32_t a1 = song_t > 0 ? gh_debug_autoplay(g, 0, t) : 0, a2 = song_t > 0 ? gh_debug_autoplay(g, 1, t) : 0;
            uint32_t bend = whammy && (phase_t / 150) % 2 ? 1u << 27 : 0;
            if (t < miss0 || t > miss1) in |= a1 | (a1 ? bend : 0);
            if (t < p2miss0 || t > p2miss1) in2 |= a2 | (a2 ? bend : 0);
            if (yi < nsp2 && phase_t >= sps2[yi]) { in2 |= 1u << 22; yi++; }
        }
        // Unless profiling, render only the last 0.7 s before each capture.
        gh_debug_set_draw(g, prof || shots[si] < phase_t + 700);
        struct timespec a, b;
        clock_gettime(CLOCK_MONOTONIC, &a);
        gh_load_band(g, band, blen);
        uint32_t info = multi >= 0 ? gh_tick_multi(g, ch, clen, (uint32_t)song_t, dt, in, in2, -1, -1)
                                   : gh_tick(g, ch, clen, (uint32_t)song_t, dt, in, -1, -1);
        clock_gettime(CLOCK_MONOTONIC, &b);
        if (blood_last_trap_code()) { fprintf(stderr, "error: song %u trapped at %u ms: %s\n", song, phase_t, blood_last_trap_msg()); return 1; }
        double ms = (b.tv_sec - a.tv_sec) * 1e3 + (b.tv_nsec - a.tv_nsec) / 1e6;
        if (f > 10) { cost += ms; frames++; if (ms > worst) worst = ms; }
        if (f == 3) {
            gh_audio_ready(g, len ? len : rd(notes + (nn - 1) * 16 + 4) + 4000);
            if (intro) lead = gh_stat(g, 176);
            if (intro) fprintf(stderr, "intro %u ms\n", lead);
        }
        gh_audio_sfx_drain(g, gh_audio_sfx_count(g));
        while (si < ns && phase_t >= shots[si]) {
            dump(g, out, song, shots[si]);
            fprintf(stderr, "t=%u phase=%u score=%u combo=%u health=%u sp=%u timer=%u hit=%u miss=%u guitar=%u\n", shots[si], info & 255,
                    gh_stat(g, 0), gh_stat(g, 1), gh_stat(g, 2), gh_stat(g, 3), gh_stat(g, 9), gh_stat(g, 4), gh_stat(g, 5), gh_guitar_gain(g));
            si++;
        }
    }
    if (prof && frames) fprintf(stderr, "render avg %.2f ms, worst %.2f ms over %u frames\n", cost / frames, worst, frames);
    return 0;
}
