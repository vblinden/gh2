#!/usr/bin/env python3
"""Decode all song VGS files to band/guitar OGG stems.

Each song's VGS holds 4-6 mono channels (songs.dtb `song.tracks`/`vols`/`pans`):
the lead guitar channels (`guitar`, usually [2,3], core 1) form the guitar
stem and every other channel (drums/rhythm/bass/vocals, core -1) forms the
band stem. That two-stem split is what both hosts play (band at the Options
band ladder gain, guitar under the performer unplayed/star-power gate);
bass/rhythm are not separate stems in single-player.

`--layers` additionally decodes the named per-group stems
(`<id>_drums.ogg` = the unnamed channels as mixed on disc,
`<id>_guitar.ogg`, `<id>_bass.ogg`, `<id>_rhythm.ogg` where the song
has them), then applies one joint peak scale
across all layers (the two-stem sum-peak rule, JOINT_PEAK_LIMIT),
so the group stems sum back to the full mix without int16 clipping. Both hosts prefer
the layer files when present (drums/bass/rhythm on the band bus, the
guitar layer under the performer/whammy gate) and fall back to the
two-stem mix per song when they are absent.

Usage: build_audio.py [limit] [--force] [--layers]
"""
import json, os, subprocess, sys, tempfile, wave
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORT = os.path.join(ROOT, 'port')
OUT = os.path.join(PORT, 'web/data/audio')
os.makedirs(OUT, exist_ok=True)
META_PATH = os.path.join(PORT, 'data/songs.json')
if not os.path.exists(META_PATH):
    sys.exit(f'missing {META_PATH}: run tools/build_data.py (or tools/build_assets.sh) first')
meta = json.load(open(META_PATH))['songs']
VGS = os.path.join(ROOT, 'tools/vgs2wav')
FORCE = '--force' in sys.argv[1:]
LAYERS = '--layers' in sys.argv[1:]


def encode_ogg(wav, ogg):
    r = subprocess.run(['ffmpeg', '-y', '-hide_banner', '-loglevel', 'error', '-i', wav,
                        '-c:a', 'libvorbis', '-q:a', '4', '-ar', '44100', '-ac', '2', ogg],
                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    if r.returncode != 0:
        r = subprocess.run(['oggenc', '-Q', '-q', '4', '-o', ogg, wav],
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    if r.returncode != 0:
        raise RuntimeError(f'vorbis encode failed: {r.stderr}')


def named_tracks(expanded):
    """song id -> {track name: [channels]} from songs.dtb `song.tracks`."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from dtb import parse as dtb_parse
    def flat(node, out=None):
        out = [] if out is None else out
        t, v = node
        if t == 'parent':
            for c in v:
                flat(c, out)
        else:
            out.append((t, v))
        return out
    def find(node, key):
        t, v = node
        if t != 'parent':
            return None
        if v and v[0] == ('str', key):
            return node
        for c in v:
            r = find(c, key)
            if r is not None:
                return r
        return None
    out = {}
    items = dtb_parse(open(os.path.join(expanded, 'config/gen/songs.dtb'), 'rb').read())
    for it in items:
        f = flat(it)
        if not f or f[0][0] != 'str':
            continue
        sid = f[0][1]
        song = find(it, 'song')
        if song is None:
            continue
        toks = flat(song)
        groups = {}
        i = 0
        while i < len(toks):
            if toks[i] == ('str', 'tracks'):
                j = i + 1
                cur = None
                while j < len(toks) and toks[j] != ('str', 'pans'):
                    t, v = toks[j]
                    if t == 'str':
                        cur = v
                        groups.setdefault(cur, [])
                    elif t == 'int' and cur is not None:
                        groups[cur].append(v)
                    j += 1
                break
            i += 1
        if groups:
            out[sid] = groups
    return out


def find_expanded():
    cands = []
    if os.environ.get('GH2_EXPANDED'):
        cands.append(os.environ['GH2_EXPANDED'])
    cands.append(os.path.join(ROOT, 'expanded'))
    d = ROOT
    for _ in range(5):
        d = os.path.dirname(d)
        cands.append(os.path.join(d, 'expanded'))
    for c in cands:
        if c and os.path.isfile(os.path.join(c, 'config/gen/songs.dtb')):
            return os.path.abspath(c)
    sys.exit(f'cannot find expanded/ (PS2 disc tree) for --layers '
             f'(looked in: {", ".join(cands)}); pass GH2_EXPANDED')


def ensure_vgs2wav():
    if os.path.exists(VGS) and os.access(VGS, os.X_OK):
        return VGS
    src = VGS + '.c'
    r = subprocess.run(['clang', '-O3', '-o', VGS, src, '-lm'],
                       capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f'failed to compile tools/vgs2wav.c: {r.stderr.strip()}')
    return VGS


TRACKS = {}  # populated in layers mode by main()


JOINT_PEAK_LIMIT = 28000


def joint_scale(peak):
    """Two-stem vgs2wav scale rule: 1.0 unless the mix peak exceeds
    JOINT_PEAK_LIMIT, then JOINT_PEAK_LIMIT/peak (shared by layers).
    `peak` is the time-aligned band+guitar SUM peak (see
    wav_sum_peak): the hosts always play the sum, and the old
    max-of-stems peaks let the sum reach ~1.34 FS on loud songs.
    The 28000 limit also leaves headroom for vorbis decode
    overshoot (decoded peaks up to ~1.11x the WAV peak)."""
    if peak <= JOINT_PEAK_LIMIT:
        return 1.0
    return JOINT_PEAK_LIMIT / float(peak)


def wav_sum_peak(path_a, path_b):
    """Peak |a+b| across two time-aligned 16-bit WAVs (0 if none)."""
    import array
    arrs = []
    for p in (path_a, path_b):
        with wave.open(p, 'rb') as w:
            ch = w.getnchannels()
            raw = w.readframes(w.getnframes())
        a = array.array('h')
        a.frombytes(raw[:len(raw) // 2 * 2])
        if ch == 1:
            a = array.array('h', (v for pair in ((v, v) for v in a) for v in pair))
        arrs.append(a)
    n = min(len(arrs[0]), len(arrs[1]))
    peak = 0
    for i in range(n):
        s = arrs[0][i] + arrs[1][i]
        if s > peak:
            peak = s
        elif -s > peak:
            peak = -s
    return peak


def run_song_layers(s):
    sid = s['id']
    groups = dict(TRACKS.get(sid, {}))
    named = set()
    for chans in groups.values():
        named.update(chans)
    nch = len(s['vols'])
    drums = [c for c in range(nch) if c not in named]
    if drums:
        groups['drums'] = drums
    if not groups.get('guitar'):
        groups['guitar'] = list(s['guitar_channels'])
    outs = {}
    for name, chans in sorted(groups.items()):
        if chans:
            outs[name] = os.path.join(OUT, f'{sid}_{name}.ogg')
    if not outs:
        return sid + ' layers: no groups'
    if not FORCE and all(os.path.exists(p) and os.path.getsize(p) > 1000
                         for p in outs.values()):
        return sid + ' layers cached'
    src = os.path.join(ROOT, s['audio_src'])
    tmpdir = os.path.join(ROOT, 'tmp')
    os.makedirs(tmpdir, exist_ok=True)
    vols = ','.join(str(x) for x in s['vols'])
    pans = ','.join(str(x) for x in s['pans'])
    with tempfile.TemporaryDirectory(dir=tmpdir) as td:
        bw = os.path.join(td, 'b.wav')
        gw = os.path.join(td, 'g.wav')
        # Pass 1: measure the raw two-stem peak at a safe 0.1x scale
        # (no int16 clipping), so every layer can be decoded at the
        # exact joint scale the two-stem files use. That makes the
        # shared <id>_guitar.ogg identical in both modes (the layer
        # guitar channels are the two-stem guitar channels).
        probe = '0.1'
        gtr_chans = ','.join(str(x) for x in s['guitar_channels'])
        r = subprocess.run([VGS, src, bw, gw, '--guitar', gtr_chans,
                            '--vols', vols, '--pans', pans, '--scale', probe],
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        if r.returncode != 0:
            raise RuntimeError(f'{sid}: vgs2wav probe failed: {r.stderr}')
        raw_peak = wav_sum_peak(bw, gw) / float(probe)
        scale = joint_scale(raw_peak)
        wavs = {}
        for name in sorted(outs):
            chans = groups[name]
            guitar = ','.join(str(x) for x in chans)
            r = subprocess.run([VGS, src, bw, gw, '--guitar', guitar,
                                '--vols', vols, '--pans', pans, '--scale', repr(scale)],
                               stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
            if r.returncode != 0:
                raise RuntimeError(f'{sid}/{name}: vgs2wav failed: {r.stderr}')
            dst = os.path.join(td, name + '.wav')
            os.replace(gw, dst)
            wavs[name] = dst
        for name, ogg in sorted(outs.items()):
            encode_ogg(wavs[name], ogg)
    return sid + ' layers ok (' + ','.join(sorted(outs)) + ')'

def run_song(s):
    sid = s['id']
    band = os.path.join(OUT, sid + '_band.ogg')
    gtr = os.path.join(OUT, sid + '_guitar.ogg')
    if not FORCE and os.path.exists(band) and os.path.exists(gtr) and os.path.getsize(band) > 1000 and os.path.getsize(gtr) > 1000:
        return sid + ' cached'
    src = os.path.join(ROOT, s['audio_src'])
    # TemporaryDirectory needs its parent to exist (fresh clones/worktrees
    # have no <root>/tmp yet).
    tmpdir = os.path.join(ROOT, 'tmp')
    os.makedirs(tmpdir, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=tmpdir) as td:
        bw = os.path.join(td, 'b.wav'); gw = os.path.join(td, 'g.wav')
        guitar = ','.join(str(x) for x in s['guitar_channels'])
        vols = ','.join(str(x) for x in s['vols'])
        pans = ','.join(str(x) for x in s['pans'])
        # Separate argv tokens ("--vols", "-3,-3"): vgs2wav also accepts the
        # "--vols=-3,-3" form, but passing it as one token previously meant
        # the volumes/pans were silently ignored (all channels 0 dB/centre).
        r = subprocess.run([VGS, src, bw, gw, '--guitar', guitar, '--vols', vols, '--pans', pans],
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        if r.returncode != 0:
            raise RuntimeError(f'{sid}: vgs2wav failed: {r.stderr}')
        for wav, ogg in ((bw, band), (gw, gtr)):
            r = subprocess.run(['ffmpeg', '-y', '-hide_banner', '-loglevel', 'error', '-i', wav,
                                '-c:a', 'libvorbis', '-q:a', '4', '-ar', '44100', '-ac', '2', ogg],
                               stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
            if r.returncode != 0:
                # Homebrew ffmpeg may be built without libvorbis; oggenc
                # (vorbis-tools) encodes the same WAV with libvorbis.
                r = subprocess.run(['oggenc', '-Q', '-q', '4', '-o', ogg, wav],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
            if r.returncode != 0:
                raise RuntimeError(f'{sid}: vorbis encode failed: {r.stderr}')
    return sid + ' ok'

def main():
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    limit = int(args[0]) if args else 0
    songs = meta[:limit] if limit else meta
    if LAYERS:
        ensure_vgs2wav()
        TRACKS.update(named_tracks(find_expanded()))
        print(f'layers: named tracks for {len(TRACKS)} songs', flush=True)
        with ThreadPoolExecutor(max_workers=4) as ex:
            for res in ex.map(run_song_layers, songs):
                print(res, flush=True)
        return
    with ThreadPoolExecutor(max_workers=4) as ex:
        for res in ex.map(run_song, songs):
            print(res, flush=True)

if __name__ == '__main__':
    main()
