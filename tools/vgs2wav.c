// VGS (Harmonix PS2 VAG/PS-ADPCM multistream) decoder to stereo band + guitar WAV stems.
// Usage: vgs2wav in.vgs out_band.wav out_guitar.wav --guitar 2,3 --vols -3,-3,-3.5,-3.5 --pans -1,1,-1,1 [--no-normalize]
// Channels are resampled to 44.1 kHz with Catmull-Rom cubic interpolation
// at each channel's song-dtb volume (equal-power pan law). By default
// both stems share one peak scale computed from the time-aligned
// band+guitar SUM peak (the hosts always play the sum; preserving
// band/guitar balance while keeping the sum in range);
// --no-normalize writes the raw mix instead, which build_audio.py
// --layers uses so separate per-group stems sum back to the full mix.
// --scale <f> multiplies the mixes by an explicit factor instead of
// the auto peak scale (build_audio.py --layers measures the raw
// two-stem peak at a safe 0.1x pass, then decodes every layer at the
// exact two-stem joint scale so <id>_guitar.ogg is byte-identical in
// both modes).
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <math.h>

static const int coef_pos[5] = {0, 60, 115, 98, 122};
static const int coef_neg[5] = {0, 0, -52, -55, -60};

static inline int16_t clamp16(int32_t v) {
    if (v < -32768) return -32768;
    if (v > 32767) return 32767;
    return (int16_t)v;
}

typedef struct {
    uint32_t rate, frames;
    int16_t *samples;
    size_t len, cap;
} Chan;

static void decode_block(const uint8_t *f, Chan *c) {
    int coef = (f[0] >> 4) & 0x0f;
    int shift = f[0] & 0x0f;
    if (coef > 4) coef = 4;
    if (shift > 12) shift = 9;
    int sf = 20 - shift;
    int32_t h1 = 0, h2 = 0;
    // PS-ADPCM frames are independent? No, history carries across frames per channel!
    // handled by caller state instead.
    (void)coef; (void)sf; (void)h1; (void)h2; (void)c;
}

static void decode_frame(const uint8_t *f, Chan *c, int32_t *hist1, int32_t *hist2) {
    int coef = (f[0] >> 4) & 0x0f;
    int shift = f[0] & 0x0f;
    if (coef > 4) coef = 4;
    if (shift > 12) shift = 9;
    int sf = 12 - shift;
    int32_t h1 = *hist1, h2 = *hist2;
    for (int i = 0; i < 28; i++) {
        uint8_t nib = f[2 + (i >> 1)];
        int32_t n = (i & 1) ? (nib >> 4) : (nib & 0x0f);
        if (n >= 8) n -= 16;
        int32_t sample = n << sf;
        sample += (coef_pos[coef] * h1 + coef_neg[coef] * h2) >> 6;
        if (c->len + 1 > c->cap) {
            c->cap = c->cap ? c->cap * 2 : 4096;
            c->samples = (int16_t *)realloc(c->samples, c->cap * sizeof(int16_t));
        }
        c->samples[c->len++] = clamp16(sample);
        h2 = h1;
        h1 = sample;
    }
    *hist1 = h1;
    *hist2 = h2;
}

static void write_wav(const char *path, const int16_t *interleaved, size_t frames) {
    FILE *fp = fopen(path, "wb");
    if (!fp) { perror(path); exit(1); }
    uint32_t data_bytes = (uint32_t)(frames * 4);
    uint32_t riff_size = 36 + data_bytes;
    uint32_t fmt_size = 16, sample_rate = 44100, byte_rate = 44100 * 4;
    uint16_t audio_format = 1, channels = 2, block_align = 4, bits = 16;
    fwrite("RIFF", 1, 4, fp); fwrite(&riff_size, 4, 1, fp); fwrite("WAVEfmt ", 1, 8, fp);
    fwrite(&fmt_size, 4, 1, fp); fwrite(&audio_format, 2, 1, fp); fwrite(&channels, 2, 1, fp);
    fwrite(&sample_rate, 4, 1, fp); fwrite(&byte_rate, 4, 1, fp);
    fwrite(&block_align, 2, 1, fp); fwrite(&bits, 2, 1, fp);
    fwrite("data", 1, 4, fp); fwrite(&data_bytes, 4, 1, fp);
    fwrite(interleaved, 4, frames, fp);
    fclose(fp);
}

int main(int argc, char **argv) {
    if (argc < 4) {
        fprintf(stderr, "usage: %s in.vgs out_band.wav out_guitar.wav [--guitar 2,3] [--vols ...] [--pans ...]\n", argv[0]);
        return 1;
    }
    const char *inpath = argv[1], *bandpath = argv[2], *gtrpath = argv[3];
    int no_normalize = 0;
    double ext_scale = 0.0;
    int is_guitar[8] = {0, 0, 1, 1, 0, 0, 0, 0};
    double vols[8] = {0, 0, 0, 0, 0, 0, 0, 0};
    double pans[8] = {0, 0, 0, 0, 0, 0, 0, 0};
    for (int ai = 4; ai < argc; ai++) {
        // Accept both "--vols a,b" and "--vols=a,b" (build_audio.py used
        // the '=' form, which previously never matched and silently left
        // every channel at 0 dB / centre pan).
        const char *key = argv[ai];
        const char *eq = strchr(key, '=');
        char namebuf[32];
        if (eq && (size_t)(eq - key) < sizeof(namebuf)) {
            memcpy(namebuf, key, (size_t)(eq - key));
            namebuf[eq - key] = 0;
            key = namebuf;
        }
        if (!strcmp(key, "--no-normalize")) { no_normalize = 1; continue; }
        const char *val = NULL;
        if (!strcmp(key, "--guitar") || !strcmp(key, "--vols") || !strcmp(key, "--pans") || !strcmp(key, "--scale")) {
            if (eq) val = eq + 1;
            else if (ai + 1 < argc) val = argv[++ai];
        }
        if (!val) continue;
        if (!strcmp(key, "--guitar")) {
            memset(is_guitar, 0, sizeof(is_guitar));
            char *s = (char *)val;
            while (*s) { int v = atoi(s); if (v >= 0 && v < 8) is_guitar[v] = 1; while (*s && *s != ',') s++; if (*s == ',') s++; }
        } else if (!strcmp(key, "--vols")) {
            char *s = (char *)val; int i = 0;
            while (*s && i < 8) { vols[i++] = atof(s); while (*s && *s != ',') s++; if (*s == ',') s++; }
        } else if (!strcmp(key, "--pans")) {
            char *s = (char *)val; int i = 0;
            while (*s && i < 8) { pans[i++] = atof(s); while (*s && *s != ',') s++; if (*s == ',') s++; }
        } else if (!strcmp(key, "--scale")) {
            ext_scale = atof(val);
        }
    }
    FILE *fp = fopen(inpath, "rb");
    if (!fp) { perror(inpath); return 1; }
    fseek(fp, 0, SEEK_END); long fsize = ftell(fp); fseek(fp, 0, SEEK_SET);
    uint8_t *data = (uint8_t *)malloc((size_t)fsize);
    if (fread(data, 1, (size_t)fsize, fp) != (size_t)fsize) { perror("read"); return 1; }
    fclose(fp);
    if (fsize < 0x80 || memcmp(data, "VgS!", 4)) { fprintf(stderr, "not a VGS file: %s\n", inpath); return 1; }

    Chan ch[8]; memset(ch, 0, sizeof(ch));
    int nch = 0;
    for (int i = 0; i < 8; i++) {
        uint32_t rate, frames;
        memcpy(&rate, data + 8 + i * 8, 4);
        memcpy(&frames, data + 8 + i * 8 + 4, 4);
        if (!rate) break;
        ch[i].rate = rate; ch[i].frames = frames;
        ch[i].cap = (size_t)frames * 28 + 28;
        ch[i].samples = (int16_t *)malloc(ch[i].cap * sizeof(int16_t));
        nch++;
    }
    int32_t h1[8] = {0}, h2[8] = {0};
    for (long off = 0x80; off + 16 <= fsize; off += 16) {
        int idx = data[off + 1] & 0x0f;
        if (idx >= nch) continue;
        decode_frame(data + off, &ch[idx], &h1[idx], &h2[idx]);
    }
    size_t out_frames = 0;
    for (int i = 0; i < nch; i++) {
        double dur = (double)ch[i].len / ch[i].rate;
        size_t f = (size_t)ceil(dur * 44100.0);
        if (f > out_frames) out_frames = f;
    }
    int16_t *band = (int16_t *)calloc(out_frames * 2, sizeof(int16_t));
    int16_t *gtr = (int16_t *)calloc(out_frames * 2, sizeof(int16_t));
    int32_t *mixb = (int32_t *)calloc(out_frames * 2, sizeof(int32_t));
    int32_t *mixg = (int32_t *)calloc(out_frames * 2, sizeof(int32_t));
    for (int i = 0; i < nch; i++) {
        double gain = pow(10.0, vols[i] / 20.0);
        if (!(gain > 0.0001)) gain = 0.0001;
        double pan = pans[i];
        if (pan < -1) pan = -1; if (pan > 1) pan = 1;
        double gl = gain * cos((pan + 1.0) * 0.25 * M_PI);
        double gr = gain * sin((pan + 1.0) * 0.25 * M_PI);
        int32_t *dst = is_guitar[i] ? mixg : mixb;
        double ratio = (double)ch[i].rate / 44100.0;
        size_t len = ch[i].len;
        for (size_t n = 0; n < out_frames; n++) {
            double pos = (double)n * ratio;
            size_t p = (size_t)pos;
            if (p + 1 >= len) {
                if (p >= len) break;
            }
            double frac = pos - (double)p;
            // Catmull-Rom cubic (neighbours clamp at the edges):
            // much less aliasing/HF loss than linear when upsampling
            // 32000/32250 Hz channels to 44100 Hz.
            double sm1 = ch[i].samples[p > 0 ? p - 1 : p];
            double s0 = ch[i].samples[p];
            double s1 = (p + 1 < len) ? ch[i].samples[p + 1] : s0;
            double s2 = (p + 2 < len) ? ch[i].samples[p + 2] : s1;
            double t2 = frac * frac, t3 = t2 * frac;
            double s = 0.5 * ((2.0 * s0) + (-sm1 + s1) * frac
                            + (2.0 * sm1 - 5.0 * s0 + 4.0 * s1 - s2) * t2
                            + (-sm1 + 3.0 * s0 - 3.0 * s1 + s2) * t3);
            dst[n * 2] += (int32_t)lrint(s * gl);
            dst[n * 2 + 1] += (int32_t)lrint(s * gr);
        }
    }
    // Peak of the TIME-ALIGNED SUM (band+guitar are always played
    // summed): the old max-of-stems rule let the sum reach ~1.34 FS
    // on loud songs (measured on the decoded OGGs), hard-clipping
    // in both hosts. The 28000 limit (vs the old 30000 per-stem)
    // also leaves ~1.4 dB for vorbis overshoot on decode (decoded
    // peaks measured up to 1.11x the WAV peak).
    int32_t peak = 0;
    for (size_t i = 0; i < out_frames * 2; i++) {
        int32_t s = mixb[i] + mixg[i];
        int32_t a = s < 0 ? -s : s;
        if (a > peak) peak = a;
    }
    double scale = ext_scale > 0.0 ? ext_scale
                 : (no_normalize || peak <= 28000) ? 1.0 : 28000.0 / (double)peak;
    for (size_t i = 0; i < out_frames * 2; i++) {
        band[i] = clamp16((int32_t)lrint(mixb[i] * scale));
        gtr[i] = clamp16((int32_t)lrint(mixg[i] * scale));
    }
    write_wav(bandpath, band, out_frames);
    write_wav(gtrpath, gtr, out_frames);
    fprintf(stderr, "%s: %d ch, %.2f s\n", inpath, nch, (double)out_frames / 44100.0);
    return 0;
}
